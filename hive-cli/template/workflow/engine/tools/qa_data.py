"""qa-inc 的备料：测试要的数据、账号、文件这个环境里没有时，自己补上、核过，再开测。给项目看的说明在同目录的 qa-data.md。

备料会话只写得了轮目录里的 data/desk/kit/，碰库、碰窗口都经 ./qa-data 交给这里代跑：
  data.json   每一格要什么起点、靠哪几样、从哪进去看得见（写法见 references/data-prep.md）
  make        ./make <编号…>：把这几样起点放进受测环境，跑几遍都一样
  check       ./check <编号…>：从存的地方读回来，一样印一行 {"id": …, "ok": true, "seen": "…"}
  files/      要传的样本
会话说「好了」不算数：脚本跑没跑通、文件打不打得开、窗口里有没有那几个字，都在这里判。
"""
import collections
import contextlib
import csv
import ctypes
import email
import email.policy
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

import qa_card_review as review

DEFAULT = {"run": "", "ports": [], "writes": [], "switches": [], "when": "always", "max_min": 60, "folder": ""}
FILL = ("数据", "账号", "权限")  # 能自己补的缺口。「服务」要项目点名许开的测试开关，「版本」补不了
FIXES = 3  # 一格核出毛病以后最多修几轮
SETS = 3  # 测试开关最多几种组合：一种另起一场，环境多重建一回
AGAIN = 12  # 测的人说缺东西的，当场最多补几格
SPARE = 6  # 每轮备几个空账号（备1…）：口令由脚本随机生成，会话碰不到
SOURCES = ("现成", "种子", "夹具", "造的")
KINDS = {"数据": "DATA_BLOCKED", "环境": "ENV_BLOCKED", "依赖": "DEPENDENCY_BLOCKED", "规则": "RULE_PENDING"}
STATES = {"READY": "可以测", "DATA_BLOCKED": "缺数据", "ENV_BLOCKED": "环境不支持", "DEPENDENCY_BLOCKED": "前面那一步没有", "RULE_PENDING": "规则没定", "没核": "没核过，照旧测", "没过审": "卡没过审"}
SHORT = ("缺数据", "缺账号", "缺权限", "前置没成")  # 测的人盖这几类 partial / blocked 的，当场补一次再走
HAND = ("look", "text", "click", "dblclick", "rclick", "hover", "drag", "type", "press", "upload", "answer", "switch-user", "set-lang", "shot")
KEEP = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ")  # 脚本只认得这几个环境变量，起 qa-inc 的终端里别的都不带：里面常有别的库的地址
SECRET = re.compile(r"(?i)secret|token|passw|passphrase|pwd|credential|api_?key|private_?key|(?:^|_)(?:pass|key)$")
KEYS = re.compile(r"\b(?:sk-|ABSK|AKIA|eyJ|gh[pousr]_|github_pat_|xox[abp]-)[\w./+=-]{12,}")  # 密钥自己的样子：脚本把整行表印出来时，前面没有名字可认
PATIENT = {"BASH_DEFAULT_TIMEOUT_MS": "1560000", "BASH_MAX_TIMEOUT_MS": "1560000", "CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR": "1"}  # 一条 ./qa-data 最多等 25 分钟，别叫会话先撒手；它 cd 出去看一眼副本，下一条命令还在桌子这里
WRITER = """这个项目开着备料：卡审完、开测以前，有人照每一格写的条件把缺的数据、账号、权限补进受测环境，核过再测。所以：
- 缺这三样的格照样写全：要什么条件的数据（对象、状态、归谁、谁看得见）写在格里，行尾照旧标 [缺: 数据|账号|权限 <缺什么>]。补上了就测，补不上才留作缺口。
- 整个模块因为缺这些走不到的，也照画，逐格标，不写成整张 SKIP。
- 拿不准环境里有没有的，不标 [缺]，把条件写清楚：备料的人会去核。"""
HERE = Path(__file__).resolve().parent
RESERVED = r"(?:[\w-]+\.)*(?:example\.(?:com|org|net)|example|invalid|test|localhost)"  # 保留给测试用的域名，寄不到真人
MAILS = re.compile(r"(?<![\w.+-])[\w.+-]+@((?:[\w-]+\.)+[A-Za-z]{2,}|localhost)\b", re.A)
BANNED = (("改 git", r"\bgit\s+(?:-\S+\s+\S+\s+)?(?:push|commit|checkout|switch|reset|stash|restore|apply|merge|rebase|clean)\b"), ("连 GitHub", r"(?<![\w./-])gh\s+\w"),
          ("连别的机器", r"(?<![\w./-])(?:ssh|scp|sftp|rsync)\s"), ("把带口令的连接地址写死", r"[a-z][a-z0-9+.-]*://[^\s/:@\"'{}$]+:[^\s/@\"'{}$]+@"))
plainly = lambda v, how: how.format(v) if re.fullmatch(r"[\w.-]+", v) else ""  # 开关的值是一个词的才说：路径、地址说给人听没用
face = lambda r: json.dumps([r["starts"], r["switch"]], ensure_ascii=False, sort_keys=True)
flat = lambda s: re.sub(r"\s+", "", str(s)).casefold()
VALUE = re.compile(r"|[\w.-]{1,60}|\$APP_TMP(/[\w.-]+)*|\$QA_KIT(/[\w.-]+)+|https?://(127\.0\.0\.1|localhost):(\d+|\$PORT)(/[\w./-]*)?")  # 测试开关许写的值：连不到别的机器，也不指到别的目录
CHURN = re.compile(r"(\$TMPDIR|(/private)?/(tmp|var/folders))/\S+")  # 临时目录里的路径，一条命令一个样
HERE_AT = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]):(\d{2,5})\b")
MUTED = "测试开关 {} 没开成：{}拿到的不是这一场给的值，多半是项目自己的配置里也写着它，后载入的盖掉了。从那里去掉，或者写成 NAME=\"${{NAME:-平常的值}}\"（要开成空值的，去掉冒号）"
UNWIRED = "测试开关不用：受测应用不是 [app] start / [blackbox] desktop_start 起的，开关的值给不到它"
ODD = re.compile(r"坏|损|打不开|无法|读不|认不出|识别不|截断|不完整|伪装|加密|口令|密码|空文件|空的|字节|不支持|格式|后缀|扩展名|异常|超大|过大|拒")  # 卡上说了这些，才轮得到故意弄坏的文件


def settings(bb):
    """有 [blackbox.data] 这一节才备料 → 补全默认值的那一节，没有返回 None。"""
    return {**DEFAULT, **bb["data"]} if isinstance(bb.get("data"), dict) and bb["data"] else None


def problems(bb):
    """只查配置。"""
    where, got = "[blackbox.data]", bb.get("data")
    if not got:
        return
    if not isinstance(got, dict) or set(got) - set(DEFAULT):
        yield f"{where} 只认 {' · '.join(DEFAULT)}"
        return
    conf = {**DEFAULT, **got}
    strs = lambda v: isinstance(v, list) and all(isinstance(x, str) and x for x in v)
    if not isinstance(conf["run"], str) or '"$@"' not in conf["run"]:
        yield f"""{where} run 要写一条以 exec "$@" 收尾的命令：先载入受测副本自己的配置，再核对连的是副本自己的库，不是就退出"""
    if not isinstance(conf["ports"], list) or any(type(p) is not int or not 0 < p < 65536 for p in conf["ports"]):
        yield f"{where} ports 要写端口号的列表"
    if not strs(conf["writes"]) or any(Path(x).is_absolute() or ".." in Path(x).parts or not Path(x).parts for x in conf["writes"]):
        yield f"{where} writes 要写受测副本里的相对目录，不能是整个副本"
    if not strs(conf["switches"]) or any(not re.fullmatch(r"[A-Za-z_]\w*", x) for x in conf["switches"]):
        yield f"{where} switches 要写环境变量名的列表"
    if conf["when"] not in ("always", "gap"):
        yield f"{where} when 只认 always · gap"
    if type(conf["max_min"]) not in (int, float) or not 10 <= conf["max_min"] <= 240:
        yield f"{where} max_min 要写 10～240 的分钟数"
    if not isinstance(conf["folder"], str):
        yield f"{where} folder 要写一个目录"


def unfit(bb, setup, vendor, packed=False):
    """配置没写错，可这一台、这一种起法备不了料 → 为什么。packed：测的是装好的 app。"""
    away = [k for k in ("url", "cdp") if bb.get(k) and not re.match(r"\w+://(127\.0\.0\.1|localhost|\[::1\])[:/]", str(bb[k]) + "/")]
    return ("装好的 app 连的是它自己的服务，不往里放东西" if packed else "没有 [setup] command 和 cleanup，环境没法重建" if not (setup.get("command") and setup.get("cleanup")) else
            f"{away[0]} 指着别的机器" if away else f"备料会话只支持 claude 和 codex，现在是 {vendor}（跟制图同一家，在 [blackbox] carto_ai 换，空着照 [ai] primary）" if vendor not in ("claude", "codex") else
            "" if shutil.which("sandbox-exec") else "关脚本用的沙箱（sandbox-exec）只有 macOS 有")


# ---- 文件：用跟造它的脚本不相干的读法打开 ----

PDFKIT = """ObjC.import('Quartz');
function run(a) { const d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0])); if (d.isNil()) return '{}';
  const s = d.string; return JSON.stringify({pages: Number(d.pageCount), locked: !!d.isLocked, text: s.isNil() ? '' : ObjC.unwrap(s).slice(0, 200000)}); }"""


def _tool(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=30, stdin=subprocess.DEVNULL) if shutil.which(cmd[0]) else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _pdf(p, raw):
    """macOS 用系统自带的 PDF 引擎，别的机器有 pdfinfo 就用它，都没有才照文件结构核（那时读不出正文）。"""
    if (r := _tool("osascript", "-l", "JavaScript", "-e", PDFKIT, str(p))) and r.returncode == 0:
        got = json.loads(r.stdout or "{}")
        if not got or got["locked"]:
            raise ValueError("要口令才打得开" if got else "PDF 引擎打不开")
        return {"pages": got["pages"], "text": got["text"]}
    if r := _tool("pdfinfo", str(p)):
        if r.returncode or not (n := re.search(r"(?m)^Pages:\s*(\d+)", r.stdout)):
            raise ValueError((r.stderr.strip().splitlines() or ["pdfinfo 打不开"])[-1][:120])
        t = _tool("pdftotext", str(p), "-")
        return {"pages": int(n[1]), "text": t.stdout if t and not t.returncode else None}
    if b"%PDF-" not in raw[:1024] or not (m := re.search(rb"startxref\s+(\d+)\s+%%EOF", raw[-2048:])) or not re.match(rb"\s*(xref|\d+\s+\d+\s+obj)", raw[int(m[1]):int(m[1]) + 40]):
        raise ValueError("不是完整的 PDF（文件头、结尾或交叉引用表不对）")
    if re.search(rb"/Encrypt\b", raw):
        raise ValueError("加了密")
    body = raw
    for s in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        if b"/ObjStm" in raw[max(0, s.start() - 400):s.start()]:
            try:
                body += zlib.decompress(s[1])
            except zlib.error:
                raise ValueError("压缩的对象解不开") from None
    if not (n := len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", body))):
        raise ValueError("一页都没有")
    return {"pages": n, "text": None}


def _office(p, raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names, main = z.namelist(), {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}[p.suffix.lower()]
        if bad := z.testzip():
            raise ValueError(f"压缩包里的 {bad} 坏了")
        if main not in names or "[Content_Types].xml" not in names:
            raise ValueError(f"不是真的 {p.suffix[1:]}（缺 {main} 或 [Content_Types].xml）")
        roots = {n: ET.fromstring(z.read(n)) for n in names if n.endswith((".xml", ".rels"))}
    text = "\n".join("".join(root.itertext()) for n, root in roots.items() if re.match(r"word/|xl/(sharedStrings|worksheets/)|ppt/slides/", n))
    return {"text": text, **({"pages": sum(bool(re.match(r"ppt/slides/slide\d+\.xml$", n)) for n in names)} if main.startswith("ppt") else {})}


def _image(p, raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        at = 8
        while at + 8 <= len(raw):  # 逐块核校验和，到结尾那一块为止
            n, kind = struct.unpack(">I4s", raw[at:at + 8])
            if raw[at + 8 + n:at + 12 + n] != struct.pack(">I", zlib.crc32(raw[at + 4:at + 8 + n])):
                break
            if kind == b"IEND":
                return {}
            at += 12 + n
        raise ValueError("PNG 没写完或校验和不对")
    if raw[:2] == b"\xff\xd8" and b"\xff\xd9" not in raw[-1024:]:  # 后半截没了的 JPEG，看图的多半照开
        raise ValueError("JPEG 没写完")
    if (r := _tool("sips", "-g", "pixelWidth", str(p))) is not None:
        if not re.search(r"pixelWidth: \d+", r.stdout):
            raise ValueError("图打不开")
        return {}
    if raw[:2] == b"\xff\xd8" and b"\xff\xd9" in raw[-64:] or raw[:6] in (b"GIF87a", b"GIF89a") or raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" or raw[:4] in (b"II*\0", b"MM\0*") or raw[4:8] == b"ftyp":
        return {}
    raise ValueError("不是图")


def _mail(p, raw):
    m = email.message_from_bytes(raw, policy=email.policy.default)
    if m.defects or not (m["from"] and m["subject"] and m["date"]):
        raise ValueError(f"邮件结构有毛病（{type(m.defects[0]).__name__}）" if m.defects else "邮件缺发件人、主题或日期")
    inside = {}
    for n, x in enumerate(m.iter_attachments()):
        whole = x.get_content_type() == "message/rfc822"  # 转发时附上的整封信
        inside[x.get_filename() or f"附件{n}" + ".eml" * whole] = x.get_content().as_bytes() if whole else x.get_payload(decode=True) or b""
    body = m.get_body(("plain", "html"))
    return {"text": "\n".join(filter(None, [str(m["from"]), str(m["to"] or ""), str(m["subject"]), body and body.get_content(), *_inside(inside)]))}


def _zip(p, raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {"text": "\n".join(_inside({i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}))}


def _word(p, raw):
    """老的 .doc、.rtf、.odt：系统自带的 textutil 读得出字才算。"""
    if (r := _tool("textutil", "-convert", "txt", "-stdout", str(p))) is None:
        return {"known": False}
    if r.returncode or not r.stdout.strip():
        raise ValueError("打不开，或者里面一个字都没有")
    return {"text": r.stdout}


def _sound(p, raw):
    if (r := _tool("afinfo", str(p))) is None:
        return {"known": False}
    if r.returncode or not (n := re.search(r"estimated duration: ([\d.]+)", r.stdout)) or not float(n[1]):
        raise ValueError("音频打不开，或者一秒都没有")
    return {"seconds": round(float(n[1]), 1)}


def _inside(files):
    """邮件里夹的、压缩包里装的也逐份打开。"""
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, raw) in enumerate(files.items()):
            (f := Path(tmp) / f"{i}{Path(name).suffix}").write_bytes(raw)
            try:
                out += [name, look(f).get("text") or ""]
            except Exception as e:  # 弄坏的文件抛什么的都有（zlib.error 这类）
                raise ValueError(f"里面的 {name}：{e}") from None
    return out


def _text(p, raw):
    for enc in ("utf-8-sig",) if raw.startswith(b"\xef\xbb\xbf") else ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = ""
    if not text.strip():
        raise ValueError("空的，或者认不出编码")
    kind = p.suffix.lower()
    if kind == ".json":
        json.loads(text)
    elif kind in (".xml", ".svg"):
        ET.fromstring(raw)
    elif kind == ".csv":
        head = text.strip().splitlines()[0]
        sep = max(";,\t|", key=head.count)
        if sep in head and len({len(r) for r in csv.reader(io.StringIO(text), delimiter=sep) if r}) > 1:
            raise ValueError("各行的列数不一样")
    return {"text": text}


READERS = {".pdf": _pdf, ".eml": _mail, ".zip": _zip, **dict.fromkeys((".docx", ".xlsx", ".pptx"), _office), **dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff", ".heic"), _image),
           **dict.fromkeys((".rtf", ".doc", ".odt"), _word), **dict.fromkeys((".m4a", ".mp3", ".wav", ".aac", ".aiff", ".caf", ".flac"), _sound),
           **dict.fromkeys((".txt", ".md", ".csv", ".json", ".xml", ".svg", ".html", ".ics", ".vcf"), _text)}


def look(p):
    """打开一份文件 → {size, sha256, known, pages?, text?, seconds?}。打不开就抛（弄坏的文件抛什么的都有，叫的人自己接）。认不得的格式只记大小，known 为假。"""
    raw = p.read_bytes()
    read = READERS.get(p.suffix.lower())
    return {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "known": bool(read), **(read(p, raw) if read else {})}


PLAIN = {"broken": "", "pages": 0, "contains": []}  # 没声明是什么样的：打得开、不是空的就行
WRY = {".txt", ".md", ".csv", ".json", ".xml", ".svg", ".html", ".ics", ".vcf", ".eml"}  # 项目自带的这几种长得怪（列数不齐、没有日期、空的），多半是特意留的：说一声，不拦


def file_faults(p, spec=PLAIN):
    """声明的跟打开看到的对不对得上 → ([哪儿不对], 一句话说它是什么样)。声明了故意坏的反过来：打得开才不对。"""
    if not p.is_file():
        return ["files/ 里没有这份文件"], ""
    size = f"{p.stat().st_size / 1024:.1f} KB"
    try:
        got = look(p)
    except Exception as e:
        return ([], f"故意弄坏的（{spec['broken']}），{size}") if spec["broken"] else ([f"打不开：{str(e)[:120]}"], "")
    if spec["broken"]:
        return (["声明是故意弄坏的，可是打得开"], "") if got["known"] else ([], f"故意弄坏的（{spec['broken']}），{size}，这种格式没法核")
    out = [f"实际 {got.get('pages')} 页，声明 {spec['pages']} 页"] if spec["pages"] and got.get("pages") != spec["pages"] else []
    out += [] if got["size"] else ["空文件"]
    if spec["contains"] and got.get("text") is None:
        out.append(f"{p.suffix or '没有后缀的'} 里的字这里读不出来，contains 核不了：换一种格式，或者去掉 contains、在 what 里写清")
    out += [f"里面没有「{w}」" for w in spec["contains"] if got.get("text") is not None and flat(w) not in flat(got["text"])]
    return out, "，".join([size, *([f"{got['pages']} 页"] if got.get("pages") else []), *([f"{got['seconds']:g} 秒"] if got.get("seconds") else []), *([] if got["known"] else ["这种格式只看了大小，没打开"])])


# ---- 会话交的 data.json ----

EMPTY = {"accounts": [], "files": {}, "items": {}, "switches": {}, "services": [], "cells": {}, "suspects": [], "ideas": []}


def _s(v, n=300):
    return " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _list(v):
    return v if isinstance(v, list) else []


def read(kit, cells, aliases=(), logins=(), samples=(), switches=()):
    """→ (清单, {格号（"" = 整份）: [毛病]})。每一格都要有交代：备好了的说清靠哪几样、从哪进去看；备不了的说清为什么、要人补什么。
    cells {格号: 卡上的原文}；aliases 这一轮能用的空账号；logins 已经有的登录名，不许占；samples 项目自带的样本名，不许重；switches 项目点名许开的测试开关。"""
    bad = collections.defaultdict(list)
    try:
        raw = json.loads((kit / "data.json").read_text())
        assert isinstance(raw, dict)
    except (OSError, ValueError, AssertionError) as e:
        return {**EMPTY, "cells": {}}, {"": [f"kit/data.json {'没有' if isinstance(e, OSError) else '不是一份 JSON 对象' + (f'（{e}）' if str(e) else '')}"]}
    dicts = lambda key: [x for x in _list(raw.get(key)) if isinstance(x, dict)]
    accounts = [{"alias": _s(x.get("alias"), 20), "user": _s(x.get("user"), 80), "role": _s(x.get("role"), 160)} for x in dicts("accounts")]
    for i, x in enumerate(accounts):
        if x["alias"] not in aliases or not x["user"] or x["user"] in logins or any(x["alias"] == y["alias"] or x["user"] == y["user"] for y in accounts[:i]):
            bad[""].append(f"accounts 里「{x['alias']}」：别名只许用 {'、'.join(aliases)}，一个用一次；user 要写新的登录名，不能占已经有的")
    files, items, on, out = {}, {}, {}, {}
    for x in dicts("files"):
        name = x.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[^/\\\0\n]{1,200}", name) or name.startswith(".") or name in files or name in samples:
            bad[""].append(f"files 里「{_s(name, 60)}」：写 files/ 下的一个文件名，不带目录，不跟别的、也不跟项目自带的样本重名")
            continue
        files[name] = {"name": name, "what": _s(x.get("what")), "pages": x["pages"] if type(x.get("pages")) is int else 0, "contains": [t for w in _list(x.get("contains")) if (t := _s(w, 120))], "broken": _s(x.get("broken"), 120)}
    for x in dicts("items"):
        key = x.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}", key) or key in items or x.get("source") not in SOURCES or not _s(x.get("what")):
            bad[""].append(f"items 里「{_s(key, 60)}」：id 用字母、数字、横线，不重复；source 只认 {' · '.join(SOURCES)}；what 写清是什么")
            continue
        items[key] = {"id": key, "what": _s(x.get("what")), "source": x["source"], "how": _s(x.get("how"))}
    for x in dicts("switches"):
        name = _s(x.get("name"), 60)
        if name not in switches or name in on or not _s(x.get("gives")):
            bad[""].append(f"switches 里「{name}」：只许开 {'、'.join(switches) or '（项目一个都没点名）'}，一个写一条；gives 写清开了以后什么是真的、什么是假的")
            continue
        on[name] = _s(x.get("gives"))
    for x in dicts("cells"):
        key = _s(x.get("cell"), 20)
        if key not in cells or key in out:
            bad[""].append(f"cells 里「{key}」：" + ("写了两回" if key in out else "这一轮没有这一格"))
            continue
        starts = [{k: _s(s.get(k)) for k in ("account", "entry", "find", "state", "instead")} for s in _list(x.get("starts"))[:4] if isinstance(s, dict)]
        row = {"cell": key, "ready": x.get("ready") is True, "need": _s(x.get("need")), "items": [_s(i, 60) for i in _list(x.get("items"))], "files": [f for f in _list(x.get("files")) if isinstance(f, str)],
               "starts": starts, "switch": x.get("switch") or {}, "kind": _s(x.get("kind")) if _s(x.get("kind")) in KINDS else "", "why": _s(x.get("why")), "supply": _s(x.get("supply"))}
        out[key] = row
        if lost := [i for i in row["items"] if i not in items] + [f for f in row["files"] if f not in files and f not in samples]:
            bad[key].append(f"引用了没登记的 {'、'.join(lost)}")
        if not row["need"]:
            bad[key].append("need 没写这一格要什么起点（不要数据的写「不要」）")
        if not row["ready"] and not (row["kind"] and row["why"] and row["supply"]):
            bad[key].append(f"没备好的要写 kind（{' · '.join(KINDS)}）、why、supply（要谁补什么）")
        if row["ready"] and (not starts or any(not s["account"] or not s["entry"] or not s["find"] or not s["state"] for s in starts)):
            bad[key].append("备好的格要写 starts，每条 account、entry、find、state 都要有：谁登录、从哪进去、屏幕上认哪几个字、现在是什么状态")
        if row["ready"] and not x.get("switch") and any(m[1] == "服务" for m in re.finditer(review.GAP, cells[key])):
            bad[key].append("这一格标着缺服务，光有数据测不了：switch 写上靠哪个测试开关顶；没有许开的，写 ready 为 false、环境")
        if len(_list(x.get("starts"))) > 4:
            bad[key].append("starts 最多 4 条")
        if lost := sorted({s["account"] for s in starts} & set(aliases) - {a["alias"] for a in accounts}):
            bad[key].append(f"starts 用了空账号 {'、'.join(lost)}，accounts 里没登记它的登录名和角色")
        if not isinstance(row["switch"], dict) or any(n not in on or not isinstance(v, str) or not VALUE.fullmatch(v) or ".." in v for n, v in row["switch"].items()):
            row["switch"] = {}
            bad[key].append(f"switch 写成 {{开关名: 值}}，不要开关的写 {{}}：开关先在 switches 里登记（许开的：{'、'.join(switches) or '项目一个都没点名'}）；值只许空着、一个普通的词、$APP_TMP 或 $QA_KIT 下的路径、本机地址")
        if any(s["instead"] for s in starts) and re.search(review.EXACT, cells[key]):
            bad[key].append("这一格标了 [精确数据]，不许换成别的数据（instead 去掉）")
        for f in row["files"]:
            if f in files and files[f]["broken"] and not ODD.search(cells[key]):
                bad[key].append(f"{f} 是故意弄坏的，可这一格没说要异常文件")
    for key in cells:
        if key not in out:
            bad[key].append("data.json 的 cells 里没有这一格")
    if len(sets := {json.dumps(r["switch"], sort_keys=True) for r in out.values() if r["ready"] and r["switch"]}) > SETS:
        bad[""].append(f"测试开关有 {len(sets)} 种开法，一种要另起停一回环境，最多 {SETS} 种：能一起开的写成一模一样，排不上的写 ready 为 false")
    if items and not all(os.access(kit / f, os.X_OK) for f in ("make", "check")):
        bad[""].append("items 里登记了东西：kit/ 里要有 make 和 check 两个脚本，第一行写明用什么跑（#!/bin/sh 这类）")
    services = [{"name": n, "how": x["how"], "covers": _s(x.get("covers"))} for x in dicts("services") if (n := _s(x.get("name"), 60)) and x.get("how") in ("真的", "模拟", "没接")]
    return {"accounts": accounts, "files": files, "items": items, "switches": on, "services": services, "cells": out,
            **{k: [t for x in _list(raw.get(k))[:20] if (t := _s(x))] for k in ("suspects", "ideas")}}, dict(bad)


def names(text):
    """账号那份文件里像登录名的词。中文紧挨着的（「律师用a@b.de登录」）、句末带点的也摘得出来。"""
    return [w.strip(".-") for rx in (r"[\w.@+-]+", r"[A-Za-z0-9_.@+-]+") for w in re.findall(rx, text)]


def forbidden(kit, main, words=(), logins=()):
    """脚本和样本里不许有的 → [毛病]。软链（顺着它会读到、写到外面去）· 主检出的路径（那边是人在用的库和代码）· 动 git、连别的机器、写死的连接地址 · 寄得到真人的邮箱（现有账号的登录名不算）· 空账号的口令。"""
    out, home = [], re.compile(re.escape(str(main)) + r"(?![\w.-])")
    if links := [f for f in (kit, *sorted(kit.rglob("*"))) if f.is_symlink()]:
        return [f"{'、'.join(f.name for f in links[:5])} 是软链：kit/ 里只放真的文件"]
    for f in sorted(kit.rglob("*")):
        if not f.is_file() or f.name == "data.json" or "__pycache__" in f.parts:
            continue
        rel = f.relative_to(kit)
        if rel.parts[0] == "files":
            try:
                text = look(f).get("text") or ""
            except Exception:  # 故意弄坏的读不出字
                text = ""
        else:
            text = f.read_bytes().decode(errors="replace")
            out += [f"{rel} 里要{what}" for what, rx in BANNED if re.search(rx, text)]
            out += [f"{rel} 里写着主检出的路径 {main}：只许动这份副本"] if home.search(text) else []
            out += [f"{rel} 里写死了空账号的口令：从 $QA_PASSWORDS 读"] if any(s in text for s in words) else []
        if real := sorted({m[0] for m in MAILS.finditer(text) if m[0] not in logins and not re.fullmatch(RESERVED, m[1], re.I)}):
            out.append(f"{rel} 里有可能寄得到真人的邮箱 {'、'.join(real[:3])}：换成 example.com 或 .invalid 结尾的")
    return out


# ---- 关脚本的笼子 ----

LOOSE = "这台机器的沙箱关不住脚本（只许连点了名的端口、只许写点了名的目录，实测没拦住）"


SEALED = (".ssh", ".aws", ".gnupg", ".netrc", ".config/gh", ".claude", ".claude.json", ".codex", "Library/Keychains", "Library/Cookies", "Library/Mail", "Library/Messages", "Library/Application Support/Google")  # 家目录里放钥匙和私人东西的，脚本读不了
SCRAP = r'''(regex #"/sh-thd-[0-9]+$") (regex #"^/private/var/folders/[^/]+/[^/]+/T/(TemporaryItems/NSIRD_|\.?[0-9A-F]+-[0-9A-F]+-[0-9A-F]+-|[^/]+\.X(/|$))")'''.replace("X", "[0-9A-Za-z]" * 10)  # /bin/sh 的 <<EOF、系统自带的 textutil、sips 和 mktemp 自己的临时文件，换不了地方。沙箱的正则不认 {10}，照字数写开
CALM = """(deny signal)(allow signal (target same-sandbox))(deny lsopen)(deny appleevent-send)(deny user-preference-write)(deny job-creation)(deny mach-lookup (global-name "com.apple.pasteboard.1")
(global-name "com.apple.coreservices.appleevents") (global-name "com.apple.windowserver.active") (global-name "com.apple.coreservices.launchservicesd"))"""


def fence(ports, writes, fixed=(), loose=()):
    """只连得到本机点了名的几个端口，只写得了点了名的几个目录，动不了自己以外的进程、应用、剪贴板。本机别的端口也不许：代理和别的库都在回环上听着。它写得了的目录里的本地套接字连得上：进程池、tsx 都靠它跟自己的子进程说话。
    fixed 的目录自己删不掉、挪不走，软链只建得在 loose 和系统的临时目录里：把自己的目录换成一条指到外面的链接，它自己写不出去，后面引擎退回上一版、应用存东西、项目的 cleanup 却会顺着走到外面去。
    writes 给真路径，一场里只算一回：每跑一条现算，脚本把自己的目录换成软链就写到外面去了。"""
    under = lambda ps, kind="subpath": " ".join(f"({kind} {json.dumps(str(p), ensure_ascii=False)})" for p in ps)
    return ["sandbox-exec", "-p", "(version 1)(allow default)(deny network-outbound)" + "".join(f'(allow network-outbound (remote ip "localhost:{p}"))' for p in ports)
            + f"(allow network-outbound {under(writes)})(deny file-write*)(allow file-write* {under([*writes, '/dev'])} {SCRAP})(deny file-write-create (vnode-type SYMLINK))"
            + (f"(allow file-write-create (require-all (vnode-type SYMLINK) (require-any {under(loose)} {SCRAP})))" if loose else "") + (f"(deny file-write-unlink {under(fixed, 'literal')})" if fixed else "")
            + f"(deny file-read* {under(os.path.realpath(Path.home() / x) for x in SEALED)}){CALM}"]


def inmates(kit):
    """关在写 kit 的那个笼子里、还活着的进程。直接问系统「它写不写得了 kit、写不写得了上面那一层」：另起了会话的、系统自带的程序（ps 读不到它们的环境变量）都认得出，别的轮、别的程序的沙箱认不成这一个。"""
    out = _tool("ps", "-axo", "pid=")
    try:
        ask, quiet = (lib := ctypes.CDLL(None)).sandbox_check, ctypes.c_int.in_dll(lib, "SANDBOX_CHECK_NO_REPORT").value
    except (AttributeError, ValueError):
        return []
    ask.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]  # 路径是可变参数：只声明前三个，苹果芯片上才传得对
    can = lambda pid, p: ask(pid, b"file-write-data", 1 | quiet, ctypes.c_char_p(os.fsencode(p))) == 0
    return [pid for pid in map(int, out.stdout.split() if out else []) if ask(pid, None, quiet) and can(pid, kit) and not can(pid, kit.parent)]


def evict(kit):
    """脚本一结束，它甩到后台的一起收掉：留着的会接着往重建过的库里写。"""
    for _ in range(5):
        for pid in (left := inmates(kit)):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        if not left:
            break
        time.sleep(0.05)


def holds(tmp):
    """笼子在这台机器上真关得住才用它：点了名的端口和目录通，没点名的都不通，动不了外面的进程，换不掉自己的目录，甩到后台的也找得到。"""
    (inside := Path(os.path.realpath(tmp)) / "in").mkdir(parents=True, exist_ok=True)
    with socket.create_server(("127.0.0.1", 0)) as a, socket.create_server(("127.0.0.1", 0)) as b:
        go = lambda *cmd: (r := _tool(*fence([a.getsockname()[1]], [inside], [inside]), *cmd)) and r.returncode == 0
        knock = lambda so: go("/usr/bin/nc", "-z", "-w", "2", "127.0.0.1", str(so.getsockname()[1]))
        stay = go("/bin/sh", "-c", "/bin/sleep 9 >/dev/null 2>&1 &") and inmates(inside)
        evict(inside)
        return bool(stay and knock(a) and not knock(b) and go("/usr/bin/touch", str(inside / "x")) and not go("/usr/bin/touch", str(tmp / "x")) and not (tmp / "x").exists() and not go("/bin/kill", "-0", str(os.getpid()))
                    and not go("/bin/ln", "-s", "/", str(inside / "l")) and not go("/bin/rm", "-rf", str(inside)))


def listening(port):
    with contextlib.suppress(OSError), socket.create_connection(("localhost", port), 2):
        return True
    return False


def ears(tmp):
    """带着这一场的临时目录起出来的进程：应用自己 → [(听没听着端口, 命令行和环境)…]。看不到环境的（系统自带的程序、容器里的）不在里面。"""
    out = subprocess.run(["ps", "-axwwE", "-o", "pid=,command="], capture_output=True, env={**os.environ, "LC_ALL": "en_US.UTF-8"}).stdout.decode(errors="replace")
    mine = {pid: f" {rest} " for pid, _, rest in (l.strip().partition(" ") for l in out.splitlines()) if f"APP_TMP={tmp}" in rest}
    got = _tool("lsof", "-nP", "-a", "-iTCP", "-sTCP:LISTEN", "-t", "-p", ",".join(mine)) if mine else None
    return [(p in got.stdout.split() if got else False, x) for p, x in mine.items()]


def astray(rows, name, value):
    """这个开关没到应用手里：哪个进程拿着的是别的值，或者听着端口的几个谁都没有。提到它的地方有一处对得上就算拿到了：npm 会把 package.json 里那条命令的原文也放进环境。"""
    return any(f" {name}=" in x and f" {name}={value} " not in x for _, x in rows) or any(on for on, _ in rows) and not any(on and f" {name}=" in x for on, x in rows)


def lock(vendor, desk, copy):
    """备料会话的权限：文件只写得了 kit/，命令只跑得了 ./qa-data，受测副本只读。claude 给命令行参数，codex 给配置。"""
    if vendor == "codex":
        return {"sandbox_mode": "workspace-write", "sandbox_workspace_write.exclude_slash_tmp": True, "sandbox_workspace_write.exclude_tmpdir_env_var": True}
    return ["--restricted", "--tools", "Read,Glob,Grep,Write,Edit,Bash", "--permission-mode", "dontAsk", "--allowedTools", f"Edit(/{desk}/kit/**)", "Bash(./qa-data:*)", f"Bash({desk}/qa-data:*)",
            "--disallowedTools", "Bash(docker:*)", "--add-dir", str(copy)]


CLIENT = '''#!/usr/bin/env python3
"""./qa-data：备料的人的手。每条命令交给外面的脚本代跑，等它回。"""
import json, os, sys, time
at = os.path.join(os.path.dirname(os.path.abspath(__file__)), "req", f"{time.time_ns()}-{os.getpid()}")
with open(at + ".tmp", "w") as f:
    json.dump(sys.argv[1:], f)
os.rename(at + ".tmp", at + ".json")
end = time.time() + 1500
while not os.path.exists(at + ".out"):
    if time.time() > end:
        sys.exit("✗ 25 分钟没回：照实写进 data.json，收工")
    time.sleep(0.1)
with open(at + ".out") as f:
    got = json.load(f)
print(got["said"])
sys.exit(got["code"])
'''
USAGE = """./qa-data run <kit 里的脚本> [参数…]   在受测环境里跑它（工作目录是受测副本，连得到副本自己的库）
./qa-data try [格号…]                核一遍：清单写没写全，make 连跑两遍，check 读回来，文件打得开吗。不写格号 = 全部
./qa-data hand <动作> [参数…]         真窗口里的手：look · text [词] · click <编号> · type <编号> <字> · type <编号> --secret <账号别名> · press <键> · switch-user <角色> · shot …
./qa-data seen <账号> <格号…>         现在这一屏上就看得见这几格的起点：脚本当场核 find 那几个字，截一张图
./qa-data status                     还剩多少时间，哪几格还没核过"""


# ---- 一轮的备料 ----

LABELS = re.compile(r"[ \t]*\[(?:缺|归属模块|关联PR|来自|依据|用例|问题|依赖服务|前置|弱前置|精确数据|规则待定)[^\]\n]*\]")


def stamps(p):
    return sorted((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in (p, *p.rglob("*")) if f.is_file())


def links(at, names):
    """抄整个目录时不带的：软链（顺着它会把别处的东西抄进来）、编译缓存。"""
    return [n for n in names if n == "__pycache__" or os.path.islink(os.path.join(at, n))]


def unlink(path, top):
    """top 以下一直到 path，哪一层是软链就摘掉哪一层的链接，不碰它指的地方 → 摘了哪些。"""
    return [p for p in (*[x for x in path.parents if x.is_relative_to(top)][::-1], path) if p.is_symlink() and not p.unlink()]


def plain(text):
    """卡上一格的原文，去掉给脚本认的标签和格号，压成一行。"""
    return " ".join(re.sub(review.CELL, "", LABELS.sub("", text), count=1).replace("↩", "").split())


def eased(text, keys):
    """补上了起点的格：缺口标签拿掉；[前置: …] 改成 [弱前置: …]，那一格没走成也照自己的起点走。"""
    out, key = [], ""
    for line in text.splitlines(keepends=True):
        key = m.group(1) if (m := re.match(review.CELL, line)) else "" if line.lstrip()[:1] == "#" else key
        out.append(re.sub(r"\[前置(?=[:：])", "[弱前置", re.sub(r"[ \t]*" + review.GAP, "", line)) if key in keys else line)
    return "".join(out)


class Stage:
    """tools 由 qa-inc 给：say 说话 · hush 遮口令 · group 起一组进程（退了、断了都收得掉）· ai 起一场会话。
    一轮里最多用三回：正式测以前（起一遍应用专门备，备完环境重建）· 正式那场重放没核过的 · 测的人说缺数据的。后两回就在正式那个环境里补。"""

    def __init__(self, conf, rd, wt, main, keep, tools, people=(), logins=(), samples={}):
        self.conf, self.rd, self.wt, self.main, self.keep, self.t = conf, Path(os.path.realpath(rd)), Path(os.path.realpath(wt)), main, keep, tools
        self.base, self.desk, self.walls = self.rd / "data", self.rd / "data/desk", []
        self.kit, self.people, self.logins, self.samples = self.desk / "kit", list(people), list(logins), samples
        self.spare = {x: secrets.token_urlsafe(9) for x in [x for x in map("备{}".format, range(1, 99)) if x not in people][:SPARE]}
        self.plan, self.form, self.bad, self.proved = {**EMPTY, "cells": {}}, {}, {}, set()  # form 清单写得不对 · bad 放进去核出来不对 · proved 核过了
        self.seen, self.tries, self.worn, self.fixed = {}, collections.Counter(), collections.Counter(), set()  # seen {格号: {第几条起点: 截图}} · tries 核出毛病几回 · worn 其中修过它的几回
        self.faces, self.held = {}, set()  # faces 看过的那一刻，这一格的起点和开关写的是什么 · held 这一回会话不该动的、已经备好的格
        self.best, self.mark, self.tried, self.props, self.nays = {}, {}, {}, set(), {}  # best 退路那一版备好了的格，各靠哪几样 · mark 那一版的脚本 · tried 最后一次 try 时的脚本 · props 替身的料在 kit/ 的哪几个目录 · nays 会话最后一次 try 说不行的格
        self.all, self.full, self.scope, self.labels, self.refused, self.chain, self.far, self.cross, self.sha = {}, {}, [], {}, {}, {}, [], "", ""
        self.live, self.words, self.hand, self.shots = {}, [], None, None
        self.flip, self.on, self.lent, self.opened = {}, {}, {}, {}  # flip 这一场要开的测试开关 · on 应用带着起的那几个 · lent 脚本拿到的那几个 · opened {文件名: 什么样}
        self.now, self.todo, self.shown, self.made, self.late, self.told, self.doubts, self.spent, self.begun, self.off, self.after = [], [], [], [], [], [], [], 0.0, 0.0, "", ""
        self.lots = {}  # {开关名: 交出去的那份料，抄的时候原件是什么样}
        self.where, self.heard, self.dull, self.mute, self.apart = {}, {}, "", {}, []  # where {格号: 走它的那一场开着哪些开关} · heard {格号: 上回核出来的毛病} · dull 哪个开关给了也没用 · mute 因此没测的格 · apart 配置里指着本机、ports 没点名的
        self.laid, self.stale = set(), []  # laid 这个环境里放过的 · stale 刚重建的环境里、还没放就已经在了的
        self.after_round, self.dead = "", False  # after_round 重放的是哪一轮备好的 · dead 项目那条 run 进不去，脚本一条都跑不了
        self.trail, self.passed = {}, set()  # passed 头一遍走成了的：测的人刚在它们上面说缺东西，别再叫他回去接着走
        self.cut, self.amiss, self.cuts, self.mask = "", [], 0, str  # cut 备料断在哪 · amiss 最后一回会话交的清单整份哪儿不对 · cuts 同一批格连着断了几轮 · mask 进屋的话先过零源码门

    # -- 要备哪些格 --

    def load(self, book, far=(), sha=""):
        """照审完的账定范围。没过审的不备，可照样列进清单。"""
        self.all, self.full, self.refused, self.chain, self.far, self.sha = review.cells(book["cards"]), review.cells(book["cards"], True), dict(book["why"]), dict(book.get("chain", {})), list(far), sha
        self.pending = set(review.spots(book.get("items", {})))
        self.cross = next((n[:2] for n in book["cards"] if n.endswith("cross-flows.md")), "")
        self.leans = collections.defaultdict(list)  # {格号: 它直接接在哪几格后面}
        for x in self.all:
            for k, on in review.stranded({x}, book["cards"], self.cross, book.get("items", {})).items():
                on == x and self.leans[k].append(x)
        self.trail = {k: [*self.leans.get(k, []), *(x for m in re.findall(review.WEAK, body) for x in re.findall(review.NUMBER, m))] for k, body in self.all.items()}  # 连 [弱前置: …] 也算：走成了就接着它走的那几格
        self.labels = {k: [(m[1], " ".join(m[2].split()) or "没写缺什么") for m in re.finditer(review.GAP, body)] for k, body in self.all.items() if re.search(review.GAP, body)}
        self.scope = [k for k in review.order(self.all) if k in book["passed"] and k not in self.refused]
        kinds = {k: {kind for kind, _ in got} for k, got in self.labels.items()}
        can = {k for k, got in kinds.items() if got <= {*FILL, "服务"}}  # 缺服务的也去看一眼：项目没点名开关的，好歹说得出该点名哪一个
        self.now = [k for k in self.scope if (k in can if k in self.labels else self.conf["when"] == "always" or k in self.chain and self.chain[k] not in set(self.labels) - can)]
        return self.now if self.conf["when"] == "always" or any(k in can and (kinds[k] <= {*FILL} or self.conf["switches"]) for k in self.scope) else []

    def digest(self, keys):
        return review.digest([{k: self.full[k] for k in keys}, *(self.conf[x] for x in ("run", "ports", "writes", "switches")), self.sha])

    def last(self):
        """上回备好的 → (这一轮跟它合起来要备的格, 它的账, 它在哪, 是不是一字不差)。一条线留一套：先找一字不差的，再找自己这条线的，再拿最近的当起手。"""
        out = (self.now, {}, self.keep, False)
        for p in sorted(self.keep.parent.glob("*/plan.json"), key=lambda p: (p.parent == self.keep, p.stat().st_mtime)):
            with contextlib.suppress(OSError, ValueError, AttributeError):
                old = json.loads(p.read_text())
                both = review.order({*self.now, *(k for k in old.get("now", []) if k in self.all)})  # 上回测到一半才补的格也在那一套里
                same = old.get("digest") == self.digest(both)
                out = (both, old, p.parent, same) if same or not out[3] else out
        return out

    def lay(self, texts, again=False):
        """摆好备料会话的桌子（texts {文件名: 内容}）。上回备好的整套放进来当起手。→ 同一个提交、格跟上回一字不差，可以直接重放。again：人说环境补过了，重备。"""
        for d in ("req", "kit/files", "shots"):
            (self.desk / d).mkdir(parents=True, exist_ok=True)
        self.has = {k: plain(self.full[k]) for k in self.all}  # 连上面的标题一起比：卡头上换了账号的，也是换了话
        (self.base / "tmp").mkdir(exist_ok=True)
        (p := self.base / "passwords.json").touch(mode=0o600)
        p.write_text(json.dumps(self.spare, ensure_ascii=False))
        (self.desk / "qa-data").write_text(CLIENT)
        (self.desk / "qa-data").chmod(0o755)
        for name, text in texts.items():
            (self.desk / name).write_text(text)
        for name in ("env.json", "basis.md", "experience.md", "intel.md"):
            (self.rd / name).is_file() and shutil.copy(self.rd / name, self.desk)
        both, old, at, same = self.last()
        for d in ("kit", "shots"):
            (at / d).is_dir() and shutil.copytree(at / d, self.desk / d, dirs_exist_ok=True)
        self.cuts = old.get("cut", 0) if same else 0
        if same and not again:  # 接着备的，上回在窗口里看过的还算
            self.seen, self.faces = {k: {int(i): p for i, p in got.items()} for k, got in old["seen"].items()}, old["faces"]
        same = same and not again and self.cuts not in (1, 2)  # 上回断在半路、有没核过的，接着备；连着三轮都这样就照备好的测，等人看（等服务的轮每一刻钟重来一次，不能回回付钱）
        self.now = both if same else self.now
        self.lay_cells()
        if not same:
            try:  # 格号每轮从头编：卡上换了话的格，上回那一行不算数，免得会话断了就照它测
                got = json.loads((self.kit / "data.json").read_text())
                got["cells"] = [c for c in _list(got.get("cells")) if isinstance(c, dict) and c.get("cell") in self.now and old.get("cards", {}).get(c["cell"]) == self.has[c["cell"]]]
                self.t.save(self.kit / "data.json", got)
            except (OSError, ValueError, AttributeError, TypeError):  # 上回断在写到一半的地方：读不成的清单不带进来
                (self.kit / "data.json").unlink(missing_ok=True)
            return False
        if self.cuts:
            self.cut = "连着三轮都没做完"
        self.proved, self.bad, self.fixed, self.opened, self.after_round = set(old["proved"]), old["bad"], set(old.get("fixed", [])), old.get("opened", {}), old["round"]
        self.judge(self.now, prove=False)
        self.t.say(f"备料：这几格跟 {old['round']} 一字不差，直接重放那一回备好的，不起会话")
        return True

    def lay_cells(self):
        self.t.save(self.desk / "cells.json", {k: {"卡上": self.full[k], **({"缺": [f"{a}：{b}" for a, b in self.labels[k]]} if k in self.labels else {}), **({"靠": self.chain[k]} if k in self.chain else {})} for k in self.now})

    # -- 代跑脚本 --

    def trial(self, env):
        """体检用：不备料，只看 run 那条命令进不进得去 → (哪儿不对, 要留意的)"""
        (self.base / "tmp").mkdir(parents=True, exist_ok=True)
        why = self.open(env, None, None) if holds(self.base / "tmp") else LOOSE
        deaf = [str(p) for p in self.conf["ports"] if not listening(p)]
        return why, [] if why else [x for x in (self.apart and f"run 载入的配置里这几样指着本机，ports 里没写，备料的脚本连不上：{'、'.join(self.apart[:6])}。备数据用得着的补进 ports",
                                                deaf and f"ports 里的 {'、'.join(deaf)} 这会儿没有东西在听：写错了，还是它没起？") if x]

    def open(self, env, hand, shots):
        """应用起好了：记下这一场的端口、临时目录、窗口在哪，许写哪几个目录。→ 用不了的原因。
        开关给了不等于开成了：项目自己的配置里也写着它、后载入的，会盖回平时那个值，应用连的还是真服务，看起来却跟开着一样。脚本那头看 run 之后还在不在，应用那头看它自己的环境。"""
        self.live, self.hand, self.shots, self.words, self.dead = {"PORT": str(env["PORT"]), "APP_TMP": env["APP_TMP"]}, hand, shots, [*self.spare.values()], True
        own = [Path(os.path.realpath(self.wt / x)) for x in self.conf["writes"]]
        if away := [str(p) for p in own if not p.is_relative_to(self.wt)]:
            return f"[blackbox.data] writes 指到了受测副本外面：{'、'.join(away)}"
        for p in own:  # writes 点名的目录上面那一层还没有的，先建好：脚本只写得了点了名的，自己建不出上面那一层
            p.parent.mkdir(parents=True, exist_ok=True)
        self.walls, self.lent, self.laid = [self.kit, self.base / "tmp", env["APP_TMP"], *own], (on := self.on or dict.fromkeys(self.conf["switches"], "qa-inc")), set()  # 这一场没开着的拿假值试：盖得掉的现在就说，别等备完了、另起那一场才知道
        rc, said = self.execute(["/usr/bin/env"], raw=True)
        if rc and on and not self.on:  # 许是假值绊住了它：照平常再进一回
            self.lent = on = {}
            rc, said = self.execute(["/usr/bin/env"], raw=True)
        self.dead, self.lent, lines = bool(rc), self.on, said.splitlines()
        if rc:
            return f"[blackbox.data] run 没过（{rc}）：{said[-300:]}"
        pairs = [(k, v) for k, eq, v in (l.partition("=") for l in lines) if eq]
        self.words += [v for k, v in pairs if SECRET.search(k) and len(v) >= 6 and not v.startswith("/")]
        self.apart = [f"{k}（{p}）" for k, v in pairs for p in dict.fromkeys(HERE_AT.findall(v)) if int(p) not in (*self.conf["ports"], int(env["PORT"]))]
        off, at = [n for n, v in on.items() if f"{n}={v}" not in lines], "经 run 起的脚本"
        if self.on and not off:
            heard = ears(env["APP_TMP"])
            off, at = [n for n, v in self.on.items() if astray(heard, n, v)], "应用"
        self.dull = MUTED.format("、".join(off), at) if off else ""
        if self.on and off:
            self.mute.update({k: self.dull for k, r in self.plan["cells"].items() if r["switch"] == self.flip})
        return self.dull if self.on or not hand else ""

    def execute(self, args, minutes=10, raw=False):
        """关在笼子里、经项目那条 run 命令跑 → (退出码或「超时」, 它说的话)。"""
        tmp, log = self.base / "tmp", self.base / "out.log"  # 输出记在它写不到的地方
        own = os.path.realpath(tempfile.mkdtemp(prefix="qa-", dir="/tmp"))  # 临时目录一条脚本一个，用完就删：自己清掉它是常见写法。路径要短：本地套接字的路径放不下 104 个字，tsx、进程池都靠它
        shut = [os.path.realpath(Path.home() / x) for x in SEALED]
        env = {k: v for k, v in os.environ.items() if k in KEEP} | self.live | self.lent | {
            "WF_WORKTREE": str(self.wt), "QA_KIT": str(self.kit), "QA_PASSWORDS": str(self.base / "passwords.json"), "TMPDIR": own, "TMPPREFIX": f"{own}/zsh",
            "PATH": os.pathsep.join(p for p in (os.environ.get("PATH") or os.defpath).split(os.pathsep) if not any(Path(os.path.realpath(p)).is_relative_to(x) for x in shut)),  # 它读不了的目录不留在 PATH 里：Claude 自己的 rm 替身排在最前面，find、python 一叫就是没权限
            "COREPACK_HOME": os.environ.get("COREPACK_HOME") or f"{os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache'}/node/corepack",  # 缓存换了地方，corepack 会当成没装过、去连外网
            "UV_CACHE_DIR": str(tmp / "uv"), "XDG_CACHE_HOME": str(tmp / "cache"),
            "npm_config_cache": str(tmp / "npm"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1"}
        cage, led = fence([self.live["PORT"], *self.conf["ports"]], [*self.walls, own], self.walls[:3], [tmp, own]), []
        try:
            with open(args[0], "rb") as f:  # 照第一行写的解释器起，不直接执行这份文件：新写出来的可执行文件，macOS 头一回要先查上几秒，改一次脚本就等一次
                first = f.readline(300).decode(errors="replace")
            with open(log, "w+", errors="replace") as f, self.t.group([*cage, "/bin/sh", "-c", self.conf["run"], "qa-data", *(first[2:].split() if first[:2] == "#!" else []), *args], self.rd, "备料脚本", cwd=self.wt, env=env, stdout=f, stdin=subprocess.DEVNULL) as p:
                try:
                    rc = p.wait(timeout=60 * (min(minutes, max(1, self.left())) if self.begun else minutes))  # 卡住的脚本（等着应用占着的锁）别把会话的时间都耗在这。会话收了以后的重放不照它掐：慢而健康的 make 会被误杀
                except subprocess.TimeoutExpired:
                    rc = "超时"
        finally:  # 被 Ctrl-C、TERM 打断的也收
            evict(self.kit)
            shutil.rmtree(own, ignore_errors=True)
            os.path.isdir(own) and not os.path.islink(own) or Path(own).unlink(missing_ok=True)  # 脚本把它换成了软链、文件的，上一行不收
            led = self.unhook()
        said = log.read_text(errors="replace").replace(own, "$TMPDIR")  # 临时目录每条换一个名字：不换掉，同一个毛病回回看着都像新的
        log.unlink()
        if led:  # 核对那一条印的也不算数：它看的可能是外面的东西
            rc, said = rc or 1, ("" if raw else f"{said.rstrip()}\n") + f"✗ {'、'.join(led)} 成了软链：链接摘掉了，这一条不算跑成。这几个目录里只放真的文件"
        said = said if raw else self.clean(said)
        raw or self.note(f"$ {' '.join(args)} → {rc}\n{said}")
        return rc, said

    def unhook(self):
        """脚本写得了的目录成了软链，引擎退回上一版、留底、抄料，应用存东西，项目的 cleanup，都会顺着走到外面去删、去抄：只摘链接，被换掉的目录补一个空的。→ 摘了哪些
        沙箱不许它直接建；整个目录挪进来、两边对换的拦不住。Codex 的会话不归我们的沙箱管，整张桌子它自己都换得了。"""
        led, lent = [], Path(self.live.get("APP_TMP", self.base)) / "kit"
        for at, top in [(self.desk / d, self.desk) for d in ("kit/files", "req", "shots")] + [(p, p) for p in sorted(self.walls[3:])]:
            if got := unlink(at, top):
                led += got
                at.mkdir(parents=True, exist_ok=True)
        led += [p for at in (lent, *map(Path, self.lent.values())) if at.is_relative_to(lent) for p in unlink(at, lent)]  # 交给应用的那份不补：不在了，下一条命令以前照原件重抄
        led += [p for p in self.desk.rglob("*") if p.is_symlink() and not p.unlink()]
        return [str(p).replace(f"{self.desk}/", "").replace(f"{self.wt}/", "").replace(str(lent), "$APP_TMP/kit") for p in led]

    def clean(self, text):
        for w in sorted(set(self.words), key=len, reverse=True):
            text = text.replace(w, "***")
        return self.t.hush(KEYS.sub("***", text))

    def note(self, text):
        with open(self.base / "runs.log", "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {text}\n")

    def check(self, ids):
        """→ {编号: check 说的那一行}，没回的不在里面。"""
        got, (rc, said) = {}, self.execute([str(self.kit / "check"), *ids], raw=True) if ids else (0, "")
        ids and self.note(f"$ check {' '.join(ids)} → {rc}\n{self.clean(said)}")
        for line in said.split("\n"):  # 先认行、后遮口令：遮掉的那一截会把整行弄得不成 JSON
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("id") in ids:
                got[r["id"]] = r
        return got

    def groups(self, keys):
        """这些格里要开测试开关的，照开法分 → [(开关 {名字: 值}, [格号…])]。开法不一样的不放一场：断网的那一个会把收信的也带坏。"""
        out = {}
        for k in keys:
            if on := self.plan["cells"][k]["switch"]:
                out.setdefault(json.dumps(on, sort_keys=True), (on, []))[1].append(k)
        return list(out.values())

    def lend(self, on, env, fresh=True):
        """开关的值落到这一场 → {名字: 值}。$QA_KIT 下的是备好的一份料（假邮箱里的信）：起应用以前照它抄一份新的交出去，应用删了、回了，原件不动，下一场还是起点的样子。"""
        out = {}
        for name, v in on.items():
            if not v.startswith("$QA_KIT/"):
                out[name] = re.sub(r"\$(APP_TMP|PORT)", lambda m: str(env[m[1]]), v)
                continue
            src, to = (Path(at) / v.removeprefix("$QA_KIT/") for at in (self.kit, f"{env['APP_TMP']}/kit"))
            if fresh or not to.exists() or self.lots.get(name) != stamps(src):  # 会话改过 kit/ 里那一份的，也照新的抄
                self.lots[name] = stamps(src)
                unlink(to, f"{env['APP_TMP']}/kit")  # 脚本写得了那里：顺着链接会删到外面去
                shutil.rmtree(to, True)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, to, ignore=links) if src.is_dir() else shutil.copy(src, to) if src.is_file() else to.mkdir(exist_ok=True)
            out[name] = str(to)
        return out

    def prove(self, keys, times=2):
        """这几格要的料放进去、读回来，文件打开看一遍 → {格号: [哪儿不对]}。要开关的照开法一组一组核，脚本拿得到那几个开关的值。"""
        out, usual = {}, [k for k in keys if not self.plan["cells"][k]["switch"]]
        for on, some in [({}, usual)] * bool(usual) + self.groups(keys):
            self.lent = self.lend(self.flip, self.live, False) if self.on else self.lend(on, self.live)
            out |= self.put(some, times)
        self.lent = self.on
        return out

    def put(self, keys, times):
        """连放两遍：正式那场还要再放，第二遍多造出一份来，会被当成应用的毛病。东西在、脚本却没跑成的也不算：那是上一遍留下的，换个环境就没了。"""
        rows, items = {k: self.plan["cells"][k] for k in keys}, self.plan["items"]
        ids = [i for i in items if any(i in r["items"] for r in rows.values())]
        fresh, fell = [i for i in ids if items[i]["source"] != "现成"], {}
        new = [i for i in fresh if i not in self.laid] if times == 1 and not any(v.startswith("$QA_KIT/") for v in self.flip.values()) else []  # 只放一遍的：环境刚建好，造的东西不该已经在。带着一份替身的料起的那一场不看：假邮箱里的信本来就先在
        if new and (there := self.check(new)) and all(there.get(i, {}).get("ok") is True for i in new):
            self.stale = new
        self.laid |= {*fresh}
        def make(some):
            rc, said = self.execute([str(self.kit / "make"), *some])
            fell.update(dict.fromkeys(some, f"（make 退出 {rc}：{' ⏎ '.join(said.strip().splitlines()[-3:])[-300:]}）" if rc else ""))
            return rc
        for _ in range(times if fresh else 0):
            if (rc := make(fresh)) == "超时":
                break
        if fresh and rc not in (0, "超时") and len(fresh) > 1:  # 一样崩了，会把后面的都挡住：一样一样再放一遍，各算各的
            for i in fresh:
                if make([i]) == "超时":
                    break
        got = self.check(ids)
        why = {i: f"「{items[i]['what']}」" + ("" if got.get(i, {}).get("ok") is True else f"核出来不对：{self.clean(_s(got[i].get('seen'), 120)) or '没说哪儿不对'}" if i in got else "check 没回这一样") + fell.get(i, "")
               for i in ids if got.get(i, {}).get("ok") is not True or fell.get(i)}
        files = {}
        for f in {f for r in rows.values() for f in r["files"]}:
            mine = self.plan["files"].get(f)
            odd, self.opened[f] = file_faults(self.kit / "files" / f, mine) if mine else file_faults(self.samples[f])
            if odd and not mine and Path(f).suffix.lower() in WRY:
                self.opened[f] = f"项目自带的就是这样：{'；'.join(odd)}"
            elif odd:
                files[f] = ("" if mine else "（项目自带的样本）") + "；".join(odd)
        meant = lambda k, f: f not in self.plan["files"] and ODD.search(self.all[k])  # 卡上要的就是坏文件，项目又正好自带一份
        return {k: said for k, r in rows.items() if (said := [why[i] for i in r["items"] if i in why] + [f"{f} {files[f]}" for f in r["files"] if f in files and not meant(k, f)])}

    def arm(self):
        """会话用 Write 写出来的脚本没有可执行位，它自己又没有终端可改：带 #! 的替它补上。"""
        for f in self.kit.rglob("*") if self.kit.is_dir() and not self.kit.is_symlink() else []:
            if f.is_file() and not f.is_symlink() and f.read_bytes()[:2] == b"#!":
                f.chmod(0o755)

    def judge(self, keys, prove=True, times=2, count=False):
        """重读清单；prove 的再查脚本、放进去核；count 的把没核过的记一回。→ 整份清单的毛病：有它就没跑脚本"""
        self.arm()
        plan, form = read(self.kit, {k: self.all[k] for k in self.now}, self.spare, self.logins, self.samples, self.conf["switches"])
        for k, r in plan["cells"].items():  # 看过以后起点、开关又改写过的，原来看过的不算数
            if self.faces.get(k, face(r)) != face(r):
                self.seen.pop(k, None)
            if r["ready"] and k not in form and (k in self.labels or k in self.chain) and not (r["items"] or r["files"] or r["switch"] or k in self.seen):
                form[k] = ["这一格标着缺，说备好了，可没登记靠哪几样，窗口里也没 seen 过：现成的也登记进 items，或者先去看一眼"]
        whole, self.plan, self.form = form.pop("", []), plan, form
        self.props |= {v.split("/")[1] for on, _ in self.groups(plan["cells"]) for v in on.values() if v.startswith("$QA_KIT/")}
        if not prove:
            return whole
        whole += forbidden(self.kit, self.main, self.spare.values(), self.logins)
        for k in keys:
            self.bad.pop(k, None)
        todo = [k for k in keys if k in plan["cells"] and plan["cells"][k]["ready"] and k not in form]
        self.bad.update({k: ["整份没过，没往下核：" + whole[0]] for k in todo} if whole else self.prove(todo, times))
        self.proved = self.proved - set(keys) | {k for k in todo if k not in self.bad}
        odd = [k for k in todo if count and not whole and k in self.bad]  # 整份清单的毛病不算哪一格修过一轮
        self.tries.update(odd)
        now = {k: [CHURN.sub("", x) for x in self.bad[k]] for k in odd}
        self.worn.update(k for k in odd if count == "点名" or now[k] != self.heard.get(k))  # 没点名、毛病又跟上回一字不差的，还没轮到修它
        self.heard |= now
        for k in set(todo) - set(self.bad):  # 核过了的从头数：换了环境又坏，是另一回事
            self.worn.pop(k, None), self.heard.pop(k, None)
        self.fixed = self.fixed - set(self.bad) | {k for k in todo if self.tries[k] and self.ready(k)}
        return whole

    def ready(self, k):
        """这一格的起点有了：清单写全了，该核的也核过了。"""
        r = self.plan["cells"].get(k)
        return bool(r and r["ready"] and k not in self.form and k not in self.bad and k not in self.mute and (k in self.proved or not (r["items"] or r["files"])))

    def sighted(self, k):
        return self.ready(k) and len(self.seen.get(k, {})) >= len(self.plan["cells"][k]["starts"])

    def added(self, keys):
        """靠备料才放进来的格：没有它，这一场本来不走。"""
        return [k for k in keys if k in self.labels or k in self.chain]

    def barred(self, k, via=()):
        """这一格不放去测：标着缺、没补上的，没过审的，靠着这样一格、自己又没另备起点的。"""
        return k not in self.filled() and (k in self.labels or k in self.refused or any(self.barred(x, (*via, k)) for x in self.leans.get(k, []) if x not in via))

    def later(self, keys):
        """要开着测试开关才测得了的格，一种开法另放一场。接在它后面、自己没有起点的跟着它走。"""
        out, own = self.groups([k for k in keys if k in self.plan["cells"] and self.plan["cells"][k]["ready"] and k not in self.form]), self.filled()  # 还没核过的也另放：没开着开关的那一场里，它的起点放进去了也不是卡上要的样子
        for _, some in out:
            for k in keys:
                if k not in own and not any(k in got for _, got in out) and any(x in some for x in self.leans.get(k, [])):  # 接着两种开法的，只跟头一个走：走两回，章就重了
                    some.append(k)
        return out

    def switched(self, env):
        """这一场要给应用的开关；头一场不开。"""
        self.on = self.lend(self.flip, env)
        return self.on

    def filled(self):
        """有自己的起点的格：缺口补上了，或者另备了一份、不用再等前一格。"""
        return {k for k in self.now if self.ready(k) and (self.plan["cells"][k]["items"] or self.plan["cells"][k]["files"] or self.plan["cells"][k]["switch"] or k in self.seen)}

    # -- 会话那头 --

    def left(self):
        """还能用几分钟：几回会话合着算，正开着的那一回也算。"""
        return self.conf["max_min"] - (self.spent + (time.monotonic() - self.begun if self.begun else 0)) / 60

    def session(self, keys, ask, prompt):
        """起一场备料会话。没跑成（到时间、撞额度、断了）不停这一轮：它写下的照用，写了多少核多少。"""
        if self.dead or self.left() < 3:
            return None if self.dead else self.t.say(f"备料的 {self.conf['max_min']:g} 分钟用完了，不再起会话")
        self.todo, self.held, most, broken = list(keys), {k for k in self.now if k not in keys and self.ready(k)}, self.left(), False
        shutil.rmtree(self.base / "best", True)
        self.best, self.mark, self.tried, self.nays = {}, {}, self.tools(), {}
        self.keep_best()
        self.begun = time.monotonic()
        try:
            self.t.ai("data", f"{ask}你在 {self.desk}，规矩在系统说明里（同一份在 data-prep.md）。受测副本在 {self.wt}，只读。许开的测试开关：{'、'.join(self.conf['switches']) or '没有'}。"
                      + (f"可是{self.dull}：靠它的格写 ready 为 false、环境，supply 写这一句。" if self.dull else "") + f"还剩 {most:.0f} 分钟。", prompt, self.desk, self.rd, gate=self, limit=most, patient=False)
        except SystemExit as e:
            why, broken = self.t.hush(str(e.code).removeprefix("✗ ")), True
            self.cut = "会话撞了额度" if "额度" in why else "时间用完了" if "跑满" in why else "会话断了"
            self.t.say(f"备料会话没跑成（{why[:200]}）：它写下的照用")
        except BaseException:  # 被人打断：留最后核过的那一版
            self.cut = "被打断"
            self.go_back()
            raise
        finally:
            self.spent, self.begun = self.spent + time.monotonic() - self.begun, 0.0
            if led := self.unhook():
                self.t.say(f"备料会话把 {'、'.join(led)} 换成了软链：链接摘掉了，指着的东西没动，也不算它备的")
        broken = broken or not self.tried.items() <= self.tools().items()  # 脚本的最后一笔没 try 过就收工的，跟断了一样。新添的不算：原来那几份用不着它
        was, self.cut = self.cut, self.cut or "最后一遍没核完"  # 核到一半被人停掉的，下一轮接着备
        try:
            whole, back = self.judge(keys), False
        except BaseException:  # 收尾这一遍被人停掉：改到一半的脚本别留给下一轮
            broken and self.go_back()
            raise
        fewer = lambda sign: sum(map(self.ready, self.now)) < len(self.best) and any(map(sign, self.best))
        if self.best and self.tools() != self.mark and (whole or fewer(self.faults if broken else self.wrecked) or self.shaky(keys)):
            self.go_back("data.json", "files", *self.props)  # 脚本改坏了、改到一半、说不准的：先只退脚本，清单、样本、替身的料留它写的（哪一格备不了、为什么）
            whole, broken, back = self.judge(keys), True, True  # 清单跟退回来的脚本对不上的，下面整套一起退
        if self.best and (whole or self.lost() or broken and fewer(self.faults)):  # 清单也不行、把别的格备好的冲掉了的：整套退回最后一次核过的那一版
            self.go_back()
            whole, back = self.judge(keys), True
        if back and (odd := self.overruled(keys)):
            was = was or f"{'、'.join(odd)} 最后一次 try 没过就收工了"
        self.amiss, self.cut = whole, was
        if whole:
            self.t.say("备料没成：" + "；".join(whole)[:300])

    def nay(self, k):
        """try 刚核完：这一格会话自己说不行 → (照它说的，那一行该怎么写, 核的时候是哪一版脚本)。写明备不了的，跟哪一版脚本没关系。"""
        r = self.plan["cells"].get(k) or {}
        if k in self.form or self.ready(k) or not r:
            return None
        if not r["ready"]:
            return {x: r[x] for x in ("kind", "why", "supply")}, {}
        why = "；".join(self.bad.get(k, []))
        return ({"kind": "数据", "why": "备料会话收工以前，最后一次 try 没过", "supply": why[:200]}, self.tried) if "核出来不对" in why else None

    def overruled(self, keys):
        """退回了上一版，会话自己最后一次 try 说不行的格照样不算备好：它看过窗口、把核法改严了，退回去的那一份松，会说它是好的。写进清单，重放、下一轮也认。→ 改了哪几格。
        核法没改过的不管：说它不行的是同一份 check，照旧的 make 重放又好了，就是好了。"""
        strict = lambda then: not then or any(then.get(f) != h for f, h in self.mark.items() if f != "make" and f.split("/")[0] not in self.props)
        odd = {k: {**got[0], "ready": False} for k in keys if self.ready(k) and (got := self.nays.get(k)) and strict(got[1])}
        if odd:
            got = json.loads((self.kit / "data.json").read_text())
            for c in got["cells"]:
                isinstance(c, dict) and c.update(odd.get(_s(c.get("cell"), 20), {}))
            self.t.save(self.kit / "data.json", got)
            self.judge(keys, prove=False)
            self.proved -= {*odd}
        return [k for k in odd if self.nays[k][1]]

    def lapse(self):
        """备料断在哪，做完了是空的。会话自己收了工、活没干完的也算：不说出来，下面缺的就成了「要人给」。现算：后来当场补写好的不算。"""
        lost = [k for k in self.now if k in self.form]
        return self.cut or ("清单整份没过" if self.amiss else f"会话收工了，{len(lost)} 格没写好：{'、'.join(lost[:12])}" if lost and self.spent else "")

    def tools(self):
        """脚本和替身的料各是什么内容，清单和样本不算。不看改动时间：脚本自己可能往 kit/ 里记东西。"""
        return {at: hashlib.sha1(f.read_bytes()).hexdigest() for f in self.kit.rglob("*") if f.is_file() and (at := str(f.relative_to(self.kit))) != "data.json" and not at.startswith("files/")}

    def wrecked(self, k):
        """脚本自己没跑成，不是跑成了、说这一格不对：后一种是会话看过窗口、把核法改严了，不替它改回去。"""
        return any("（make 退出 " in x or "check 没回这一样" in x for x in self.faults(k))

    def shaky(self, keys):
        """只核了 keys，脚本却动过：keys 里没有一格证得了它还跑得通，别的备好的格就说不准了。make 放进去的、新登记的才算证，原来那一样现成的不算：脚本坏了也核得过。"""
        sure = lambda k: self.ready(k) and any(self.plan["items"][i]["source"] != "现成" or i not in self.best.get(k, ()) for i in self.plan["cells"][k]["items"])
        return self.best and self.tools() != self.mark and any(self.ready(k) for k in self.now if k not in keys) and not any(map(sure, keys))

    def keep_best(self):
        """核过的这一版抄一份：后面断在半路、改坏了，退得回来。备好的比上一版少、又有坏掉的，不抄；看过窗口、主动收回的那几格不算坏掉。"""
        held = {k: self.plan["cells"][k]["items"] for k in self.now if self.ready(k)}
        if not held or len(held) < len(self.best) and any(map(self.faults, self.best)):
            return
        self.best, self.mark = held, self.tools()
        shutil.rmtree(self.base / "best", True)
        try:
            shutil.copytree(self.kit, self.base / "best", ignore=links)
        except OSError:  # 有抄不走的（脚本把权限改没了）：这一版没有退路
            shutil.rmtree(self.base / "best", True)

    def go_back(self, *stay):
        """退回抄下来的那一版。stay 里的几样留现在的。"""
        self.unhook()
        if (best := self.base / "best").is_dir():
            for p in [p for p in self.kit.iterdir() if p.name not in stay]:
                shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
            shutil.copytree(best, self.kit, dirs_exist_ok=True, ignore=lambda at, names: [n for n in names if n in stay and Path(at) == best])

    def lost(self):
        """不该动的、原来备好了的格里，这一回给弄没了的。"""
        return [k for k in review.order(self.held) if not self.ready(k)]

    def wait(self, p, seconds):
        """等会话跑完，一边替它跑 ./qa-data 交来的命令。"""
        end = time.monotonic() + seconds
        while p.poll() is None:
            if time.monotonic() > end:
                raise subprocess.TimeoutExpired(p.args, seconds)
            unlink(req := self.desk / "req", self.desk) and req.mkdir(parents=True)  # 换成了软链的（Codex 换得了）：顺着它会把别处的 .json 当成命令收掉
            for f in sorted(req.glob("*.json")):
                try:
                    code, said = self.serve([str(x) for x in json.loads(f.read_text())])
                except Exception as e:  # 哪一条命令出什么岔子，都要给它回话：没人回，它就一直等
                    code, said = 2, f"✗ 这条命令没跑成（{type(e).__name__}：{e}）\n{USAGE}"
                f.unlink(missing_ok=True)
                (tmp := f.with_suffix(".part")).write_text(json.dumps({"code": code, "said": said}, ensure_ascii=False))
                tmp.replace(f.with_suffix(".out"))
            time.sleep(0.1)
        return p.returncode

    def serve(self, a):
        op, rest = (a[0], a[1:]) if a else ("", [])
        if op == "run":
            self.judge([], prove=False)
            script = (self.desk / rest[0]).resolve() if (self.desk / rest[0]).exists() else (self.kit / rest[0]).resolve()
            if not script.is_relative_to(self.kit.resolve()) or not os.access(script, os.X_OK):
                return 2, "✗ 只跑 kit/ 里的脚本，第一行写明用什么跑（#!/bin/sh 这类）；要跑别的命令，写成脚本再跑"
            if odd := forbidden(self.kit, self.main, self.spare.values(), self.logins):
                return 2, "✗ 没跑：" + "；".join(odd)
            self.lent = self.lend(self.flip if self.on else {n: v for on, _ in self.groups(self.plan["cells"])[::-1] for n, v in on.items()}, self.live, False)
            rc, said = self.execute([str(script), *rest[1:]])
            return (rc if isinstance(rc, int) else 1), (said if len(said) < 20000 else said[:12000] + "\n…（中间略）…\n" + said[-7000:]) + f"\n（退出 {rc}）"
        if op == "try":
            named = [k for k in rest if k in self.now]
            keys = named or self.todo
            whole = self.judge(keys, count="点名" if named else True)
            self.tried = self.tools()
            if whole:
                return 1, "✗ 先把这些改对，改完再 try：\n" + "\n".join(f"- {x}" for x in whole)
            self.nays |= {k: self.nay(k) for k in keys}
            lost = self.lost()
            lost or self.shaky(keys) or self.keep_best()
            wrong = [k for k in keys if self.faults(k)]
            spent = [k for k in wrong if self.worn[k] > FIXES]
            return int(bool(wrong or lost)), "\n".join(
                [f"✓ {sum(self.ready(k) for k in keys)} 格核过，{sum(not self.ready(k) and k not in wrong for k in keys)} 格写明了备不了"]
                + [f"✗ {k}：{'；'.join(self.faults(k))}" for k in wrong]
                + [f"✗ {k} 不归这一回修，原来备好了，现在{'；'.join(self.faults(k)) or '没了'}：照原样放回去" for k in lost]
                + [f"留意 {f}：{self.opened[f]}。这一格要的是规整的，就自己另造一份" for f in dict.fromkeys(f for k in keys if self.ready(k) for f in self.plan["cells"][k]["files"]) if self.opened.get(f, "").startswith("项目自带的就是")]
                + ([f"这几格修满 {FIXES} 轮了，别再修：改成 ready 为 false，写清为什么、要谁补什么：{'、'.join(spent)}"] if spent else []) + [self.unseen(keys)])
        if op == "hand" and rest and rest[0] in HAND:
            return self.act(rest)
        if op == "seen" and len(rest) > 1:
            return self.sight(rest[0], rest[1:])
        if op == "status":
            return 0, f"还剩 {self.left():.0f} 分钟；空账号：{'、'.join(self.spare)}\n" + "\n".join([*(f"✗ {k}：{'；'.join(self.faults(k))}" for k in self.todo if self.faults(k)), self.unseen(self.todo)])
        return 2, USAGE

    def unseen(self, keys):
        todo = [k for k in keys if self.ready(k) and not self.sighted(k) and (self.on or not self.plan["cells"][k]["switch"])]
        return f"窗口里还没看过起点的 {len(todo)} 格：{' '.join(todo)}（./qa-data seen <账号> <格号…>）" if todo else "备好的格，窗口里都看过了"

    def act(self, args):
        if args[0] == "switch-user":
            self.who = ""
        r = subprocess.run([sys.executable, str(HERE / "qa-hand"), *args], cwd=self.desk, capture_output=True, text=True, errors="replace", timeout=180, stdin=subprocess.DEVNULL,
                           env={**{k: v for k, v in os.environ.items() if k in KEEP}, "QA_HAND_DIR": str(self.hand), "QA_SAMPLES": str(self.kit / "files"), "QA_SHOTS": str(self.shots)})
        said = self.clean(r.stdout + r.stderr)
        if "--secret" in args and not r.returncode:
            self.who = args[-1]
        if args[0] == "shot" and not r.returncode and (pic := self.shots / Path(r.stdout.strip()).name).is_file():
            pic.parent == self.desk / "shots" or shutil.copy(pic, self.desk / "shots")
            said = f"shots/{pic.name}"
        return r.returncode, said

    def sight(self, who, keys):
        """这一屏上看不看得见这几格的起点：照 find 那几个字核，不听会话说。"""
        if self.who != who and (self.who or who in (*self.spare, *self.people)):
            return 2, f"✗ 现在登录的不是「{who}」：" + (f"最后填的是「{self.who}」的口令" if self.who else "还没填过它的口令") + "。switch-user 以后从登录页进去再 seen"
        self.judge(keys, prove=False)
        rows = [(k, i, s) for k in keys if k in self.plan["cells"] for i, s in enumerate(self.plan["cells"][k]["starts"]) if s["account"] == who]
        if lost := [k for k in keys if k not in {k for k, _, _ in rows}]:
            return 2, f"✗ data.json 里这几格没有账号「{who}」的起点：{'、'.join(lost)}"
        screen = flat("".join(re.sub(r'(?m) = "[^\n]*"|^消失的字：.*$', "", self.act(x)[1]) for x in (["look"], ["text"], *(["text", w] for w in dict.fromkeys(s["find"] for _, _, s in rows)))))
        hit = [(k, i) for k, i, s in rows if flat(self.clean(s["find"])) in screen]  # 屏上的字遮过口令，要找的也照样遮：口令是个普通词的，不会一直说看不到
        pic = self.act(["shot", "seen-" + rows[0][0]])[1] if hit else ""
        for k, i in hit:
            self.seen.setdefault(k, {})[i], self.faces[k] = pic, face(self.plan["cells"][k])
        miss = [f"✗ {k}：这一屏上没有「{s['find']}」" for k, i, s in rows if (k, i) not in hit]
        return int(bool(miss)), "\n".join([f"✓ 看到了：{'、'.join(dict.fromkeys(k for k, _ in hit))}（{pic}）"] * bool(hit) + miss)

    # -- 三回备料 --

    def begin(self, hand):
        """备料的人用的手：不记格、不限步，不量尺子。"""
        self.who = ""  # 口令由手代填的账号里，现在登着的是哪一个
        self.t.save(hand / "state.json", {"free": True, "trees": {"00": "备料"}, "leaves": {"00.1.1": {}}, "open": "00.1.1", "accounts": [*self.people, *self.spare]})

    def first(self, prompt):
        """正式测以前那一回，窗口专门给它用，用完环境重建。"""
        if had := (self.kit / "data.json").is_file() and not self.dead:  # 上一轮那一套先照着放一遍：这一回改到一半断了，退得回来；哪几格还对，会话也不用自己猜
            self.begun = time.monotonic()
            try:
                self.judge(self.now, times=1)
            finally:
                self.spent, self.begun, self.stale = self.spent + time.monotonic() - self.begun, 0.0, []  # 干不干净，等重建过再看
        gap, self.cut = [k for k in self.now if k in self.labels], ""
        self.session(self.now, f"这一轮要备料的 {len(self.now)} 格在 cells.json" + (f"，其中 {len(gap)} 格写卡时就标了缺东西（{' '.join(gap[:20])}）" if gap else "")
                     + (f"。kit/ 里是上一轮备好的那一套，刚在这个环境里放过一遍，{sum(map(self.ready, self.now))} 格还对，接着用；不对的 status 里写着；卡上换了话的格，已经从 data.json 里去掉了" if had else "") + "。逐格想清起点，缺的补上，再到窗口里逐格看一眼。这个窗口专门给你用，正式测以前环境会重建、照你的 make 重放。", prompt)

    @contextlib.contextmanager
    def borrow(self, hand):
        """借正式那场的窗口：另起一份手的状态，不动测的人那份；走的每一步记回他那本流水，收尾对账才对得上。"""
        own = self.base / f"hand-{len(list(self.base.glob('hand-*'))) + 1}"
        own.mkdir()
        shutil.copy(hand / "port", own)
        self.begin(own)
        was, self.hand = self.hand, own
        try:
            yield
        finally:
            self.hand = was
            with open(hand / "hand-ops.jsonl", "a") as f:
                f.write((own / "hand-ops.jsonl").read_text() if (own / "hand-ops.jsonl").is_file() else "")

    def furnish(self, room):
        """测的人那间屋：造好的样本照原样跟项目自带的放在一起，新建的账号接在 personas.md 后面，data.md 写明从哪开始。当场又补了的，再放一遍。"""
        (room / "samples").mkdir(exist_ok=True)
        for f in (self.kit / "files" / name for name in self.plan["files"]):
            f.is_file() and not f.is_symlink() and shutil.copy(f, room / "samples")
        who = room / "personas.md"
        head = "\n这一轮另建的账号（口令同样由手填：`./qa-hand type <编号> --secret <别名>`）：\n\n"
        rows = [f"- 别名「{x['alias']}」 · 角色：{x['role']} · 登录名：{x['user']}\n" for x in self.born(self.shown)]
        who.write_text(who.read_text().split(head)[0] + (head + "".join(rows) if rows else ""))
        (room / "data.md").write_text(self.mask(self.handover(self.shown)))

    def born(self, keys):
        """这几格用上了的新账号。清单上写了、没真建出来的不算。"""
        used = {s["account"] for k in keys if self.ready(k) and not self.barred(k) for s in self.plan["cells"][k]["starts"]}
        return [x for x in self.plan["accounts"] if x["alias"] in used]

    def replay(self, keys):
        """正式这一场，应用刚起好：备好的重放一遍，读回来核。"""
        self.where |= dict.fromkeys(keys, self.flip)
        self.shown = [k for k in keys if k in self.plan["cells"] and self.plan["cells"][k]["ready"]]
        self.shown and self.judge(self.shown, times=1, count=True)

    def mend(self, hand, prompt):
        """重放没核过的，和要开着开关才看得见起点的：就在正式这个窗口里修一回。"""
        todo = [k for k in self.shown if not self.ready(k) or self.on and not self.sighted(k)]
        if todo and self.left() >= 3:
            with self.borrow(hand):
                self.session(todo, "正式测马上开始：环境重建过，照 kit/ 只重放了这一场要测的几格" + (f"，测试开关开着（{'、'.join(self.on)}）" if self.on else "") + "，别的格的东西不在是正常的。下面几格要你就在这个窗口里核对、修好，只动这几格，别的起点别碰：\n"
                             + "\n".join(f"- {k}：{'；'.join(self.faults(k)) or '窗口里还没看过起点'}" for k in todo) + "\n", prompt)
        for k in self.shown:  # 修的时候才写上要开关的：这一场没开，别当成开着测的
            if k in self.plan["cells"] and self.plan["cells"][k]["switch"] not in ({}, self.flip):
                self.bad[k], self.cut = [f"要开着测试开关（{'、'.join(self.plan['cells'][k]['switch'])}）才测得了，这一场没开"], self.cut or f"{k} 要开着测试开关另测一场"

    def deal(self, hand, room, mask):
        """起测的人之前：每格的起点交到他手里。放他进来靠的就是备好的起点、这一场却没核过的，先替他盖上，不叫他白走。
        还有时间再补一回的，状态里记着 again：缺东西的格他不自己补测，等补上了再叫他。"""
        self.mask, st, stamp = mask, json.loads((hand / "state.json").read_text()), time.strftime("%Y-%m-%d %H:%M:%S")
        st.update(starts={k: mask(x) for k in st["leaves"] if (x := self.line(k))}, **({"again": []} if self.left() >= 8 and not self.dead else {}))
        for k in [k for k in st["leaves"] if self.barred(k) and k not in st.get("done", {})]:
            why, note = "缺数据" if k in self.labels else "前置没成", f"备好的起点在正式这一场没核过：{('；'.join(self.faults(k)) or self.state(k)[1])[:200] or '没备成'}"
            st.setdefault("done", {})[k], st.setdefault("why", {})[k] = "blocked", why
            with open(hand / "leaves.jsonl", "a") as f:
                f.write(json.dumps({"leaf": k, "result": "blocked", "why": why, "note": self.clean(note), "steps": 0, "by": "备料", "t": stamp}, ensure_ascii=False) + "\n")
        self.t.save(hand / "state.json", st)
        self.furnish(room)

    def more(self, hand, prompt):
        """测的人盖了缺数据这几类的格：当场补上，再叫他走一次。→ 叫他再走的格。
        报过问题、量到过运行时错误，又整格没走成的不补：多半是应用把数据弄丢了，补上再走成，毛病就盖住了。走了一半的，起点是在的，缺的是别的，照补（问题在待审池里，丢不了）。"""
        lines = lambda name: [json.loads(l) for l in (hand / name).read_text().split("\n") if l.strip()] if (hand / name).is_file() else []
        st, said = json.loads((hand / "state.json").read_text()), {r.get("leaf"): r for r in lines("leaves.jsonl")}
        broke = {r.get("leaf") for r in lines("bugs.jsonl")} | {r.get("leaf") for r in lines("alarms.jsonl") if r.get("ruler") == "runtime"}
        want = [k for k in review.order(st.get("done", {})) if st["done"][k] in ("partial", "blocked") and st.get("why", {}).get(k) in SHORT and said.get(k, {}).get("by") != "备料"
                and k.split(".")[0] != st.get("cross") and k not in st.get("retried", {}) and (k not in broke or st["done"][k] == "partial")]
        if not want or "again" not in st or self.left() < 3:
            return []
        if rest := want[AGAIN:]:
            self.t.say(f"测的人说缺东西的有 {len(want)} 格，当场最多补 {AGAIN} 格，这几格留到下一轮：{' '.join(rest)}")
        want = want[:AGAIN]
        self.t.say(f"测的人说缺东西的 {len(want)} 格（{' '.join(want)}）：当场补一回，补上的再走一次")
        self.passed = {k for k, how in st["done"].items() if how == "pass"}
        for k in want:
            if src := [x for x in self.trail.get(k, []) if x in self.passed]:
                self.doubts.append(f"{k} 说缺东西（{said.get(k, {}).get('note') or st['why'][k]}），可它接着的 {'、'.join(src)} 走成了：多半是应用没做出来，或者做丢了")
        self.now, self.off = review.order({*self.now, *want}), ""
        self.lay_cells()
        for k in want:
            self.seen.pop(k, None)
        with self.borrow(hand):
            self.session(want, "正式测走到这几格，测的人说缺东西。就在他正用的这个环境里补上，只加不改，别的起点别碰；真补不了的写明白。本来该由应用自己那一步做出来、却没有的，先记进 suspects，再补：\n"
                         + "\n".join(f"- {k}：{st['why'][k]}，{said.get(k, {}).get('note') or '没说缺什么'}" for k in want) + "\n", prompt)
        fits = lambda k: self.ready(k) and self.plan["cells"][k]["switch"] in ({}, self.flip)  # 补的时候才发现要开关的：这一场没开，留到下一轮
        got = [k for k in want if fits(k) or st["why"][k] == "前置没成"]  # 前置没成的，后面的格可能已经把它要的做出来了：没补成也再走一次
        st.update(again=got, starts={**st.get("starts", {}), **{k: self.mask(x) for k in got if (x := self.line(k))}})
        self.t.save(hand / "state.json", st)
        late = [k for k in got if fits(k)]
        self.late, self.shown = [*self.late, *late], review.order({*self.shown, *late})
        return got

    # -- 交接和清单 --

    def faults(self, k):
        r = self.plan["cells"].get(k)
        return self.form.get(k) or (self.bad.get(k) if r and r["ready"] else None) or []

    def line(self, k):
        """进格时手打给测的人看的那一句。什么都不缺、也没备东西的格不说。"""
        r, held = self.plan["cells"].get(k), k in self.labels or k in self.chain
        if not r or not r["ready"] or not (r["items"] or r["files"] or r["switch"] or held):
            return ""
        if not self.ready(k):
            return "" if held else "这一格原来另备了起点，这一场没放进去：照卡走，找不到再盖 blocked 缺数据"
        on = [x for x in self.trail.get(k, []) if x in self.scope and self.where.get(x) == self.where.get(k) and x not in self.passed and (x not in self.labels or self.ready(x))]  # 前一格这一场也有人走：走成了就用它做出来的那一条，应用中间弄丢了才看得出来
        return (f"{'、'.join(on)} 走成了就接着它走，没走成从这里开始，别盖前置没成：" if on else "") + "；".join([f"账号「{s['account']}」· {s['entry']} · 找「{s['find']}」· 现在是：{s['state']}" + (f"（顶替卡上写的「{s['instead']}」，不用写 --swap）" if s["instead"] else "") for s in r["starts"]]
                        + [f"样本 {f}" for f in r["files"]])

    def handover(self, keys):
        items = [i for i in self.plan["items"].values() if i["source"] != "现成" and any(i["id"] in self.plan["cells"][k]["items"] for k in self.shown if self.ready(k))]
        rows = [f"- {k}：{x}" for k in review.order(keys) if self.ready(k) and (x := self.line(k))]
        return "\n".join(["# 开测前替你备好的起点", "", "都是虚构的，只是起点：卡上的动作照样由你做，看到的跟卡上不一样照样报。写着账号的，用这里的，不用卡上的。",
                          "找不到、状态对不上：先照卡上的条件另找一条，再找不到盖 `blocked 缺数据`，写明找的是哪一条，别报成应用的问题。", "",
                          *(["## 这一场有的服务是假的", "", *(f"- {self.plan['switches'][n]}{plainly(v, '（这一场开的是「{}」）')}" for n, v in self.flip.items()), ""] if self.flip else []),
                          "## 这一轮多出来的东西", "", "列表里看到它们、条数因此多了，都不是问题。", "", *([f"- {i['what']}" for i in items] or ["（没有）"]),
                          "", "## 每一格从哪开始", "", *(rows or ["（没有要特别交代的）"])]) + "\n"

    def aliases(self):
        return list(self.spare)

    def words_ok(self):
        """备料起的名字：进屋前过门时不打码。"""
        return [*self.plan["files"], *(x["user"] for x in self.plan["accounts"]), *(s["find"] for r in self.plan["cells"].values() for s in r["starts"])]

    def state(self, k):
        """→ (准备状态, 卡在哪)"""
        r = self.plan["cells"].get(k)
        if k in self.refused:
            return "RULE_PENDING" if self.refused[k].startswith("规则没定") else "没过审", self.refused[k]
        if k in self.mute:
            return "ENV_BLOCKED", self.mute[k]
        if r and r["ready"] and not r["switch"] and (lack := [what for kind, what in self.labels.get(k, []) if kind == "服务"]):  # 光备了数据就说备好的：照卡上写的算
            return "ENV_BLOCKED", f"服务：{lack[0]}"
        if r and r["ready"]:
            if why := self.faults(k):
                return "DATA_BLOCKED", "；".join(why) + (f"（核了 {self.tries[k]} 回都没过）" if self.tries[k] else "")
            return ("READY", "规则还没定，照几种说法各核一遍，结果单列" if k in self.pending else "") if self.sighted(k) else ("没核", "要开着测试开关另起一场才看得到" if r["switch"] and not self.on else "窗口里没看到起点")
        if (r["kind"] == "依赖" if r and r["kind"] else k in self.chain) and not self.barred(k):
            return "没核", f"接着 {'、'.join(self.leans.get(k, [])) or '前面那格'} 走"
        if r and r["kind"]:
            return KINDS[r["kind"]], f"{r['why']}。要补：{r['supply'] or '没写'}"
        if k in self.labels:
            kind, what = self.labels[k][0]
            return "DATA_BLOCKED" if kind in FILL else "ENV_BLOCKED", f"{kind}：{what}"
        return ("DEPENDENCY_BLOCKED", f"要等 {self.chain[k]} 做出来") if k in self.chain else ("没核", self.off or "备料没看这一格")

    def report(self, last=None):
        """准备清单写进 data/readiness.md → 给人看的三句话。last：测完了，每格的结论——说备不了、测的人却走成了的，不再叫人去补。"""
        p, states = self.plan, {k: self.state(k) for k in review.order(self.all)}
        for k, (st, why) in states.items():
            if st in KINDS.values() and (last or {}).get(k) in ("pass", "fail"):
                states[k] = "没核", f"备料说备不了（{why}），测的人照卡走成了"
        made = {k: [*(i for i in p["cells"][k]["items"] if i in p["items"] and p["items"][i]["source"] != "现成"), *(f for f in p["cells"][k]["files"] if f in p["files"]), *p["cells"][k]["switch"]]
                for k in states if self.ready(k)}
        made = {k: v for k, v in made.items() if v}
        used, born = {x["alias"] for x in self.born(made)}, self.born(states)
        things, back = [*dict.fromkeys(x for v in made.values() for x in v), *(x["alias"] for x in p["accounts"] if x["alias"] in used)], [k for k in made if k in self.added(made) or k in self.late]
        name = lambda x: p["items"][x]["what"] if x in p["items"] else f"账号「{x}」" if x in used else x
        stuck = {k: why for k, (st, why) in states.items() if st in ("DATA_BLOCKED", "ENV_BLOCKED", "DEPENDENCY_BLOCKED")}
        asks = collections.defaultdict(list)
        for k, why in stuck.items():
            asks[(p["cells"].get(k) or {}).get("supply") or why].append(k)
        for m, why in self.far:
            asks[f"「{m}」整块走不到：{why}"] += []
        n, total = collections.Counter(st for st, _ in states.values()), len(states) + len(self.far)
        few = lambda xs, wide: "、".join(x if len(x) <= wide else x[:wide - 1] + "…" for x in xs[:3]) + (f" 等 {len(xs)} 样" if len(xs) > 3 else "")
        item = {i for r in p["cells"].values() for i in r["items"]}
        said = [f"缺了什么：{len(things) + len(asks)} 样，卡住 {len(back) + len(stuck)} 格" + (f"，另有 {len(self.far)} 块整个走不到" if self.far else ""),
                f"qa-inc 自己补上：{len(things)} 样，救回 {len(back)} 格" + (f"，另给 {len(made) - len(back)} 格备了专用的起点" if len(made) > len(back) else "") + (f"（{few([name(x) for x in things], 24)}）" if things else ""),
                f"还要人给：{len(asks)} 样，{len(stuck)} 格等着" + (f"（{few(list(asks), 48)}）" if asks else "")] if things or asks else [] if self.off else [f"没发现缺东西：{n['READY']} / {total} 格的起点在窗口里看过了"]
        if (cut := self.lapse()) and (asks or n["没核"]) or self.off.startswith("备料用不了"):  # 不先说这一句，看的人会以为下面的要自己去造
            said = [f"备料没做完（{' '.join((self.off or cut).split())}）：下面缺的不等于补不了，" + ("弄好再跑一次" if self.off else "再跑一次会接着备" if self.cuts < 2 else "再跑就照备好的这些测，要接着备加 --data-only")] + (said if things or asks else [])
        if self.stale:
            said.append(f"环境没重建干净：备好的 {len(self.stale)} 样，还没放进去就已经在了（{few([name(x) for x in self.stale], 24)}）。多半是 [setup] cleanup 没收掉，列表里会混着备料试过的别的东西，条数对不上先别算应用的；本来就有的，来源该写「现成」")
        if odd := list(dict.fromkeys(self.doubts + p["suspects"])):
            said.append(f"备料时撞见 {len(odd)} 处像是应用自己的毛病（备料不往待审池里写），请人看：{few(odd, 60)}")
        broke = [k for k in self.tries if not self.ready(k)]
        cell = lambda s: str(s).replace("|", "／").replace("\n", " ") or "—"
        rows = []
        for k, (st, why) in states.items():
            r = p["cells"].get(k) or {"need": "；".join(f"{a}：{b}" for a, b in self.labels.get(k, [])), "items": [], "files": [], "starts": [], "switch": {}}
            src = [f"模拟：{'、'.join(r['switch'])}"] * bool(r["switch"]) + list(dict.fromkeys([p["items"][i]["source"] for i in r["items"] if i in p["items"]] + ["造的" if f in p["files"] else "项目自带的样本" for f in r["files"]])) or (["现成"] if st == "READY" else [])
            got = ([f"存的地方核过 {len(r['items'])} 样"] if r["items"] and k in self.proved else []) + [f"{how}：{'、'.join(f + (f'（{self.opened[f]}）' if self.opened[f].startswith('项目自带的') else '') for f in fs)}" for how, no in (("文件打开看过", False), ("文件只看了大小", True)) if k in self.proved and (fs := [f for f in r["files"] if self.opened.get(f) and self.opened[f].endswith(("没打开", "没法核")) == no])] + (
                [f"窗口里看到{'、'.join(dict.fromkeys('「' + s['find'] + '」' for s in r['starts']))}（{'、'.join('desk/' + x for x in dict.fromkeys(self.seen[k].values()))}）"] if self.sighted(k) else [])
            rows.append("| " + " | ".join(map(cell, (k, plain(self.all[k])[:80], r["need"], "、".join(src), "；".join(got), f"{st}（{STATES[st]}）" if st in KINDS.values() else st, why))) + " |")
        rows += [f"| {m} | 整块没画格 | — | — | — | ENV_BLOCKED（环境不支持） | {cell(why)} |" for m, why in self.far]
        out = [f"# 测试准备清单 · {self.rd.name}", "", *(f"- {x}" for x in said), "", "| 测试卡编号 | 测试场景 | 所需数据 | 数据来源 | 验证结果 | 准备状态 | 阻塞原因 |", "|---|---|---|---|---|---|---|", *rows, "",
               "「没核」：没拦着，照旧去测，只是没在窗口里看过它的起点。「READY」只算脚本当场核到的。", "", "## 汇总", "",
               f"- 计划测试场景 {total}，已具备执行条件 {n['READY']}，准备就绪率 {n['READY']} / {total}" + (f"（{n['READY'] / total:.0%}）" if total else ""),
               f"- 自动生成和补齐 {len(things)} 样；自动修复成功 {len(self.fixed - set(broke))} 格、没修好 {len(broke)} 格", "- 各类没准备好的：" + (" · ".join(f"{STATES[s] if s in KINDS.values() else s} {n[s] + (len(self.far) if s == 'ENV_BLOCKED' else 0)}" for s in STATES if s != "READY" and (n[s] or s == "ENV_BLOCKED" and self.far)) or "没有")]
        if self.off:
            out.append(f"- 备料没起：{self.off}")
        if self.after_round:
            out.append(f"- 这一套是 {self.after_round} 那一轮备的，截图也是那时拍的；" + ("这一轮重放一遍、又读回来核过" if self.shown else "这一轮还没重放过，上面说核过的都是那时核的"))
        out += ["", "## 还能怎么提高", "", *([f"- {x}" + (f"（{'、'.join(ks)}）" if ks else "") for x, ks in asks.items()] + [f"- {x}" for x in p["ideas"]] or ["- 没有"])]
        for title, got in (("新建的账号", [f"「{x['alias']}」{x['role']}，登录名 {x['user']}" for x in born]), ("造的文件", [f"{f}：{x['what'] or '没写是什么'}（{self.opened[f]}）" for f, x in p["files"].items() if self.opened.get(f)]), ("东西是怎么来的", [f"{i['what']}：{i['source']}" + (f"，{i['how']}" if i["how"] else "") for i in p["items"].values() if i["id"] in item]),
                           ("开着测试开关测的", ["、".join(ks) + "：" + "；".join(f"{n}{plainly(on[n], '={}')}（{p['switches'][n]}）" for n in on) for on, ks in self.groups([k for k in states if self.ready(k)])]), ("哪些服务是真的", [f"{x['name']}：{x['how']}" + (f"，{x['covers']}" if x["covers"] else "") for x in p["services"]]),
                           ("备料时撞见的疑似问题（备料不往待审池里写，请人看一眼）", odd)):
            out += ["", f"## {title}", "", *(f"- {x}" for x in got)] if got else []
        text = self.clean("\n".join(out)) + "\n"
        (self.base).mkdir(exist_ok=True)
        (self.base / "readiness.md").write_text(text)
        self.t.save(self.base / "readiness.json", {"总数": total, "就绪": n["READY"], "补上": len(things), "救回": sorted(made), "等人": {x: ks for x, ks in asks.items()}, "状态": {k: st for k, (st, _) in states.items()}})
        was, self.made, self.told = self.told, sorted(made), [self.clean(x) for x in said]
        return self.told if self.told != was else []

    def used(self, k, last):
        """测的人真从备好的起点走的：同一场里它接着的那几格都走成了的，用的是它们做出来的那一条，除非他说缺、当场又补过。别的场走成的不算：环境重建过。"""
        before = [x for x in self.trail.get(k, []) if self.where.get(x) == self.where.get(k)]
        return self.ready(k) and (k in self.late or not before or any(last.get(x) != "pass" for x in before))

    def origin(self, k, last):
        """报问题的那一格，起点是不是备料造的：看问题的人要知道，数据造错了也会长得像应用坏了。"""
        r = self.plan["cells"].get(k)
        got = [self.plan["items"][i]["what"] for i in r["items"] if i in self.plan["items"] and self.plan["items"][i]["source"] != "现成"] if r and self.used(k, last) else []
        got += [f for f in r["files"] if f in self.plan["files"]] if r and self.ready(k) else []
        on = [plainly(v, "开的是「{}」。") + self.plan["switches"][n] for n, v in r["switch"].items()] if r and self.ready(k) else []
        return (f"（起点是备料造的：{self.clean('、'.join(got))[:80]}）" if got else "") + (f"（这一格是开着测试开关测的：{self.clean('；'.join(on))[:120]}）" if on else "")

    def swaps(self, last):
        """起点顶替了卡上点名那一条的格：跟测的人自己换的一样列出来。"""
        rows = {k: [s for s in r["starts"] if s["instead"]] for k, r in self.plan["cells"].items() if last.get(k) and self.used(k, last)}
        return [{"格": k, "换了": self.clean("；".join(f"卡上写的「{s['instead']}」，备料备的是账号「{s['account']}」的「{s['find']}」" for s in got))[:200], "结论": last[k], "截图": ""} for k, got in rows.items() if got]

    def results(self, last):
        """测完以后补的那两句：补出来的测成什么样；哪几格开着测试开关，真的那一头还没人验过。"""
        got = collections.Counter({"pass": "过", "fail": "挂"}.get(last.get(k), "没走成" if last.get(k) in (None, "", "partial", "blocked", "fused") else "规则待定") for k in {*self.made, *self.late})
        fake = [k for k in review.order(self.where) if self.where[k] and last.get(k) in ("pass", "fail")]
        return "；".join([f"补出来的 {sum(got.values())} 格：" + " · ".join(f"{n} {x}" for x, n in got.items())] * bool(got)
                        + [f"{len(fake)} 格是开着测试开关测的（{'、'.join(fake[:8])}{' 等' if len(fake) > 8 else ''}）：那一头是模拟的，真的没验"] * bool(fake))

    def store(self):
        """整套留着：同一批格再来直接重放（等服务的轮每一刻钟重来一次，不能回回付钱），换了卡的当起手。人另要一份的，照 folder 抄过去。"""
        name = self.rd.name
        if self.plan["cells"] or self.spent:  # 会话跑过、一格都没写的也记一笔：不记，等服务的轮每一刻钟都从头付一回钱
            (new := self.keep.with_name(self.keep.name + ".new")).is_dir() and shutil.rmtree(new)
            shutil.copytree(self.kit, new / "kit", ignore=links)
            (new / "shots").mkdir()
            for p in {self.desk / p for got in self.seen.values() for p in got.values()}:
                p.is_file() and shutil.copy(p, new / "shots")
            self.t.save(new / "plan.json", {"round": name if self.spent else self.after_round or name, "digest": self.digest(self.now), "cut": self.cuts + 1 if self.lapse() or self.bad or self.form or not self.plan["cells"] else 0, "now": self.now, "cards": {k: self.has[k] for k in self.now}, "seen": self.seen, "faces": self.faces, "proved": sorted(self.proved), "bad": self.bad, "fixed": sorted(self.fixed), "opened": self.opened})
            shutil.rmtree(self.keep, ignore_errors=True)
            new.rename(self.keep)  # 抄全了才换：抄到一半断的，上一套还在
            for p in sorted(self.keep.parent.glob("*/plan.json"), key=lambda p: p.stat().st_mtime)[:-6]:  # 分支、模块范围各留一套，最多六套
                shutil.rmtree(p.parent, ignore_errors=True)
        if self.conf["folder"]:
            try:
                to = Path(self.conf["folder"]).expanduser() / name
                shutil.copytree(self.kit, to, dirs_exist_ok=True, ignore=links)
                for f in (self.base / "readiness.md", self.base / "runs.log"):
                    f.is_file() and shutil.copy(f, to)
            except OSError as e:
                self.t.say(f"准备清单和样本没抄成 {self.conf['folder']}（{e.strerror or e}）：原件在 {self.base}")
