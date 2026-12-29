"""飞书工具共用的几样（records-lark.py · needs-lark.py）：调 lark-cli · 在返回里找键 · 认链接 · 翻页读整张表 · 给单选 / 多选列补选项、照模板上色。"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from records_common import die


def throttled(error):
    """飞书明确报配额或限流时，避免继续探表或立即补查。"""
    return bool(re.search(r"(?<![a-z])(?:quota|rate[ _-]?limit(?:ed)?|too[ _-]many[ _-]requests)(?![a-z])|(?:^|[\s:：])429\b|配额|限流|调用次数.{0,12}上限",
                          str(error), re.I))


def cli_error(result):
    """出错码可能只在 JSON 中，stderr 还可能另有普通警告。"""
    messages, codes = [], []
    for raw in (result.stderr, result.stdout):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw, strict=False)
        except ValueError:
            messages.append(raw.strip()[:500])
            continue
        if not isinstance(obj, dict):
            continue
        error = obj.get("error")
        if isinstance(error, str):
            messages.append(error)
        for part in (obj, error):
            if isinstance(part, dict):
                codes.extend(str(part[k]) for k in ("code", "status", "status_code", "http_status", "http_status_code")
                             if isinstance(part.get(k), (int, str)) and part[k])
                messages.extend(part[k] for k in ("message", "hint") if isinstance(part.get(k), str) and part[k])
    # 保留原来可直接读的报错。只有配额码要优先露出，避免后续工具截短提示时漏判。
    if messages:
        return " ".join([code for code in codes if throttled(code)] + messages)
    return " ".join(codes) or f"退出码 {result.returncode}"


def lark(*args, cwd=None, service="base", timeout=None):
    """以 user 身份跑 lark-cli <service>（base 多维表格 · sheets 表格 · drive 云空间），返回解析过的 stdout，失败时带上 CLI 的错误和提示。"""
    if not shutil.which("lark-cli"):
        die("没有 lark-cli：先装（npm i -g @larksuite/cli 之类）并 lark-cli auth login")
    if os.getenv("WF_COMMISSION"):
        die("本机候选的检查程序不直接访问飞书")
    if os.getenv("WF_NIGHT"):
        die("值班开发副本不直接访问飞书，材料交回值班会话")
    r = subprocess.run(["lark-cli", service, *args, "--as", "user"], capture_output=True, text=True, cwd=cwd, timeout=timeout)
    out = None
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        pass
    if r.returncode != 0 or (isinstance(out, dict) and out.get("ok") is False):
        die(f"lark-cli {service} {args[0]} 失败：{cli_error(r)}")
    return out if out is not None else {}


def find(obj, key):
    """在返回的 JSON 里按键名找第一个值（各命令返回的形状没全核过）。"""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            got = find(v, key)
            if got is not None:
                return got
    return None


def items(obj):
    """返回里第一个「元素都带 name 的列表」（表 / 字段 / 视图列表）；逐层往下找，不进字段的选项。"""
    level = [obj]
    while level:
        for v in level:
            if isinstance(v, list) and v and all(isinstance(x, dict) and "name" in x for x in v):
                return v
        level = [c for v in level for c in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else [])]
    return []


def names(obj):
    return [x["name"] for x in items(obj)]


def token(link, kind, *, timeout=None):
    m = re.search(rf"/{kind}/([A-Za-z0-9]+)", link)
    if m:
        return m.group(1)
    if kind == "base" and link.startswith("http"):
        got = find(lark("+url-resolve", "--url", link, timeout=timeout), "base_token")
        if got:
            return got
    die(f"认不出{'多维表格' if kind == 'base' else '文件夹'}链接：{link}")


def field_get(base, table, name):
    return find(lark("+field-get", "--base-token", base, "--table-id", table, "--field-id", name), "field") or {}


def add_fields(base, table, cols):
    """给已有的表加列。带公式的要声明看过公式说明，不然 lark-cli 不建（1.0.100，12-25 真飞书核过）。"""
    lark("+field-create", "--base-token", base, "--table-id", table, "--json", json.dumps(cols, ensure_ascii=False),
         *(("--i-have-read-guide",) if any(f["type"] == "formula" for f in cols) else ()))


def two_words(table, name, col, want):
    """模块列已有选项、[owners] 的模块一个都对不上（不分大小写）：像是两套词（表里中文、配置英文代码名或反过来），补了就一列两套。
    报一行、返回 True，调用方别补选项。"""
    have = {o.get("name", "").casefold() for o in col.get("options") or []}
    if not have or have & {w.casefold() for w in want}:
        return False
    print(f"要人改 · {table}「{name}」：[owners] 的模块一个都不在选项里（{'、'.join(want[:3])}{'…' if len(want) > 3 else ''}），像是两套词，没补；"
          "把 [owners] 换成表里的叫法，或由人在飞书界面把表里的选项改名成 [owners] 的叫法，再跑 init；"
          "改名别用 lark-cli 改字段：那是整字段覆盖，已有行的值会被清空")
    return True


LEVEL = {"高": ("Red", "Dark"), "中": ("Orange", "Light"), "低": ("Gray", "Lighter")}  # 分级（优先级 · 严重度）的颜色：越高越深
LEVEL.update(P0=LEVEL["高"], P1=LEVEL["中"], P2=LEVEL["低"])


def tone(color):
    """(hue, lightness) → 选项里的颜色键；None → 不带，飞书自己配。"""
    return dict(zip(("hue", "lightness"), color or ()))


def put(base, table, column, col, options):
    """v3 +field-update 是整列覆盖：照刚读到的列定义只换选项（选项按名认，带回去的行值不丢；漏带的选项连行值一起删）。"""
    new = {k: col[k] for k in ("type", "name", "multiple", "description", "default_value") if k in col}
    lark("+field-update", "--base-token", base, "--table-id", table, "--field-id", column,
         "--json", json.dumps({**new, "options": options}, ensure_ascii=False), "--yes")


def add_options(base, table, mods, column="模块", col=None, seen=None, colors=None, ordered=False):
    """给单选 / 多选列补选项（批量写没有的选项飞书拒，12-09 真跑核过）：往后加，已有的选项不动；colors 里有的带上颜色。
    ordered：照 mods 的先后插在后一个已有选项前面（看板的列照选项先后排，状态要插在该在的位置）。col：刚读到的列定义，照它写；
    seen：先前读的（命令开头那份），里面都有了就不读不写，缺的话写前重读——v3 +field-update 是整列覆盖，拿旧定义写会把别人
    这期间补的选项删掉、行里用它的值清空（12-09 真飞书核过）。"""
    if seen and seen.get("type") == "select" and all(m in [o.get("name") for o in seen.get("options") or []] for m in mods):
        return
    col = col or field_get(base, table, column)
    have = [o.get("name") for o in col.get("options") or []]
    miss = [m for m in mods if m not in have]
    if not miss or col.get("type") != "select":
        return
    opts = list(col.get("options") or [])
    for m in reversed(miss) if ordered else miss:
        after = set(mods[mods.index(m) + 1:]) if ordered else ()
        opts.insert(next((i for i, o in enumerate(opts) if o.get("name") in after), len(opts)), {"name": m, **tone((colors or {}).get(m))})
    put(base, table, column, col, opts)
    print(f"+ {table} {column}列补了选项：{'、'.join(miss)}")


def paint(base, table, column, colors, seen=None):
    """已有选项的颜色照 colors（选项 → (hue, lightness)）改：只改颜色，选项、顺序、行里的值都不动，colors 没写的选项不碰；都对就不写。
    飞书给没定色的选项随手配色（待办优先级高、低同是绿）。seen 同 add_options：看着都对就不读，要写先重读。"""
    off = lambda col: [o["name"] for o in col.get("options") or [] if o.get("name") in colors
                       and any(o.get(k) != v for k, v in tone(colors[o["name"]]).items())]
    if seen is not None and not off(seen):
        return
    col = field_get(base, table, column)
    miss = off(col)
    if miss and col.get("type") == "select":
        put(base, table, column, col, [{**o, **tone(colors[o["name"]])} if o["name"] in miss else o for o in col["options"]])
        print(f"+ {table} {column}列照模板改了颜色：{'、'.join(miss)}")


def plain(v):
    if isinstance(v, list):
        return ",".join(x.get("name", "") if isinstance(x, dict) else str(x) for x in v)
    return "" if v is None else str(v)


def records(base, table, conds=(), only=(), raw=False, *, manifest=None):
    """读整张表（可带筛选和投影），翻页读完；返回 [{列: 文本, "record_id": …}]。raw：格子照 lark-cli 给的原样（关联是 [{id}]，plain 会变空串）。"""
    rows, offset = [], 0
    seen, anonymous_pages = set(), set()
    with tempfile.TemporaryDirectory(prefix="records-") as tmp:
        while True:
            args = ["+record-list", "--base-token", base, "--table-id", table, "--format", "ndjson",
                    "--output", "r.ndjson", "--overwrite", "--offset", str(offset)]
            for c in only:
                args += ["--field-id", c]
            if conds:
                args += ["--filter-json", json.dumps({"logic": "and", "conditions": list(conds)}, ensure_ascii=False)]
            f = Path(tmp) / "r.ndjson"
            f.unlink(missing_ok=True)
            got = lark(*args, cwd=tmp, timeout=60 if manifest is not None else None)
            if not f.is_file():
                die(f"{table} 读取不完整，未收到 ndjson 文件")
            try:
                page = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
            except (OSError, ValueError) as exc:
                die(f"{table} 读取不完整，ndjson 文件损坏：{exc}")
            if isinstance(got, dict) and "records_count" in got and got["records_count"] != len(page):
                die(f"{table} 读取不完整，ndjson 行数与清单不符")
            if manifest is not None:  # 值班决策还必须有可核实的完整快照。
                if (not isinstance(got, dict) or got.get("base_token") != base
                        or not isinstance(got.get("has_more"), bool) or "records_count" not in got
                        or not got.get("table_id") or not isinstance(got.get("columns"), dict)):
                    die(f"{table} 读取不完整，请核对 lark-cli 的 ndjson 清单")
                if offset and (set(got["columns"]) != set(manifest["columns"])
                               or any(got.get(k) != manifest.get(k) for k in ("table_id", "rev"))):
                    die(f"{table} 翻页期间变动，稍后重读")
                manifest.update(got)
            for row in page:
                if not isinstance(row, dict):
                    die(f"{table} 读取不完整，ndjson 行格式错误")
                rid = row.get("record_id")
                if rid is None and manifest is None:
                    continue  # 普通查询兼容没有 record_id 的返回
                if not isinstance(rid, str) or not rid or rid in seen:
                    die(f"{table} 行标识缺失或重复")
                seen.add(rid)
            rows += [r if raw else {k: (v if k == "record_id" else plain(v)) for k, v in r.items()} for r in page]
            more = got.get("has_more") if manifest is not None else find(got, "has_more")
            nxt = got.get("next_offset") if manifest is not None else find(got, "next_offset")
            if more is not None and not isinstance(more, bool):
                die(f"{table} 读取不完整，翻页标识异常")
            if not more:
                return rows
            if not page or nxt is not None and (not str(nxt).isdecimal() or int(nxt) <= offset):
                die(f"{table} 翻页中断")
            if nxt is None and not any(row.get("record_id") for row in page):
                # 旧返回既没有行标识又没给游标时，不能无限重读同一页。
                signature = json.dumps(page, sort_keys=True, ensure_ascii=False)
                if signature in anonymous_pages:
                    die(f"{table} 翻页中断，重复收到相同内容")
                anonymous_pages.add(signature)
            offset = int(nxt) if nxt is not None else offset + len(page)  # 没给下一页的位置：按读到的行数往后翻，别截在第一页
