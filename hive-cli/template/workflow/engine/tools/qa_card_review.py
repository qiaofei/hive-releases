"""集章卡的业务审核。先隔离项目资料和联网调研，再带着两份依据核卡。没过审的格只跳过自己，拿不准的规则展开成候选。"""
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

# 审卡三家都能做，默认用各家最强的型号、最高的档（Gemini Carbon 最高就到 high）
DEFAULT = {"claude": {"model": "fable", "effort": "max"},
           "codex": {"model": "gpt-6.3-astra", "effort": "xhigh"},
           "gemini": {"model": "gemini-4-carbon-high", "effort": "high"}}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
AGENT = "qa-inc-reviewer"  # 给 agy 的自定义 agent 叫这个名字
VERDICTS = ("pass", "revise", "uncertain")
KINDS = ("path", "result")  # 候选的两种。path 操作路径不同，各写一格、各走一遍。result 操作相同、只是预期结果不同，合在一格里走一遍
ROUND, OPEN = "整轮", "规则待定"
INPUT_ALL = 240_000  # 审卡材料最多放几个字。三家默认模型里 Codex 的窗口最小，是 272k token，中文一字按一个 token 往多里估，余下的留给规矩、调研和卡片
AGY_MESSAGE = 160_000  # 一条消息最多给 agy 几个字节。它只收 192,000 字节（1.6.4 实测），多的悄悄截掉、照样报成功，留出余量
# 卡上一格的行首：格号。列表记号、勾选框、加粗、反引号都认，写成标题的只认三段号（### 01.1 是给分区编号）。认不出的行不会送审，却会跟着卡进屋
CELL = r"^[ \t]*(?:#+[ \t]*(?=[*_`]*\d\d\.\d+\.\d)|(?:[-*+•][ \t]*)?(?:\[[ xX]\][ \t]*)?)[*_`]*(\d\d(?:\.\d+){1,2}+)(?![A-Za-z0-9_])[*_`]*"
NEEDS = r"\[前置[:：]([^\]\n]*)\]"  # 格上标的：要用哪几格做出来的数据或状态
WEAK = r"\[弱前置[:：][^\]\n]*\]"  # 格上标的：最好接着那几格的产物走，它们没测、没成时照这一格写的条件另找起点。不连带去掉
GAPS = ("账号", "权限", "数据", "服务", "版本")  # 环境缺口的几类：缺另一个账号或角色 · 这个账号没权限 · 要的数据没有也造不出 · 靠的服务没接 · 这个版本里还没有
GAP = rf"\[缺[:：][ \t]*({'|'.join(GAPS)})[ \t:：,，]*([^\]\n]*?)[ \t]*\]"  # 格上标的：这一格在当前受测环境里测不了、缺的是什么。照样审，过了审也不进黑盒，单列成环境缺口
HALF_GAP = r"[\[【]缺[:：]"  # 写了开头的缺口标签：类别不在那几类里、没写全的门里打回
EXACT = r"\[精确数据(?:[:：][^\]\n]*)?\]"  # 格上标的：要用卡上点名的那份数据（回归某个问题、法定规则、金额公式、权限边界），不许换成同类的
NUMBER = r"(?<![\d.])\d\d(?:\.\d+){1,2}(?!\d|\.\d)"  # 句子里提到的格号
PENDING = r"\[规则待定[:：][^\]\n]*\]"  # 只由 release() 写，制图员自己写的不算
# 只有下列通用词和维护者明确声明可公开的行业词能从项目侧进入联网会话。
TOPICS = """
企业协作 办公自动化 医疗服务 门诊 挂号 分诊 接诊 病历管理 医嘱处方 药房 检验检查 住院护理 随访 医保结算
电商零售 采购申请 采购订单 供应商管理 订单管理 物流配送 仓储收货 库存盘点 售后退货 退款 客户服务
财务管理 支付收款 对账开票 费用报销 银行保险 生产制造 质量管理 设备维护 工程项目 教育培训 政务服务
人事管理 考勤请假 薪资管理 法务 合同管理 案件管理 档案管理 文档协作 电子签名 项目管理 软件开发
客户关系 销售跟进 预约排班 任务分派 业务交接 工单处理 审批流程 权限分离 身份核对 组织隔离
用户注册 登录认证 账号管理 角色切换 邮件收发 消息通知 待办队列 日历日程 即时通信 多语言 界面导航
信息检索 记录匹配 筛选排序 表单录入 草稿保存 数据校验 批量操作 导入导出 文件上传 报表分析
数据同步 状态流转 异常处理 撤销更正 防止重复操作 操作留痕 数据隐私 无障碍交互 可用性测试 用户任务分析
""".split()


def shape(**props):
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


TEXT = {"type": "string"}
SOURCE = shape(url=TEXT, finding=TEXT, limits=TEXT)
RESEARCH = shape(journey=TEXT, sources={"type": "array", "items": SOURCE})
CANDIDATE = shape(kind={**TEXT, "enum": list(KINDS)}, text=TEXT)
CHECK = shape(target=TEXT, verdict={**TEXT, "enum": list(VERDICTS)}, evidence=TEXT, reason=TEXT, change=TEXT,
              question=TEXT, candidates={"type": "array", "items": CANDIDATE})
SCHEMA = shape(comparison=shape(sources={"type": "array", "items": TEXT}, impact=TEXT, gaps=TEXT),
               checks={"type": "array", "items": CHECK})


def brief_schema(extra, vendor="codex"):
    if not isinstance(extra, list) or len(extra) > 50 or any(
            not isinstance(t, str) or not re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+)*", t) or len(t) > 40 for t in extra):
        raise ValueError("[blackbox] public_topics 只能列可公开的行业词，最多 50 个，每个最多 40 字，只用文字、空格或短横线")
    return brief_for(shape(topics={"type": "array", "items": {**TEXT, "enum": list(dict.fromkeys(TOPICS + extra))}}, objective=TEXT), vendor)


def brief_for(schema, vendor):
    """选题的结构给哪一家用（撞额度换了家的照原来那份词表重做）：「最多 6 个」只写给认它的几家，多选了的由命令行当场打回重交，不为它停整轮。
    Codex 认不认这个字段没核过，照旧由 public_input 拦。"""
    topics = {k: v for k, v in schema["properties"]["topics"].items() if k != "maxItems"}
    return {**schema, "properties": {**schema["properties"], "topics": {**topics, **({} if vendor == "codex" else {"maxItems": 6})}}}


def public_input(brief, schema):
    """禁止把模型自由生成的文字、卡片或任何项目材料拼到搜索输入中。"""
    terms = schema["properties"]["topics"]["items"]["enum"]
    if not isinstance(brief, dict) or brief.keys() != {"topics", "objective"} or not nonempty(brief["objective"]):
        raise ValueError("缺少本轮独立的业务目标")
    picked = brief["topics"]
    if not isinstance(picked, list) or not 1 <= len(picked) <= 6 or any(t not in terms for t in picked):
        raise ValueError("调研主题必须从公开词表中选 1 到 6 个，未联网")
    return {"topics": [t for t in terms if t in picked]}


def nonempty(s):
    return isinstance(s, str) and bool(s.strip())


def tier(model):
    """agy 的型号名里写着的档位（gemini-4-carbon-high → high），没写的给空。"""
    return last if (last := model.rpartition("-")[2]) in EFFORTS else ""


def settings(vendor, table):
    """审卡不继承制图、黑盒、wf reviewer 或那一家的 default。只认那一家模型表里的审卡专用行。"""
    where = f"[models{'' if vendor == 'claude' else '.' + vendor}] qa-inc-review"
    row = table.get("qa-inc-review", {})
    if not isinstance(row, dict) or set(row) - {"model", "effort"}:
        raise ValueError(f"{where} 只认 model 和 effort")
    cfg = {**DEFAULT[vendor], **row}
    if not isinstance(cfg["model"], str) or not re.fullmatch(r"[\w][\w./:@-]*(\[1m\])?", cfg["model"]):
        raise ValueError(f"{where} 的 model 要写模型名")
    if vendor == "gemini" and "effort" not in row:
        cfg["effort"] = tier(cfg["model"]) or cfg["effort"]  # 两边对不上 agy 就不起
    if cfg["effort"] not in EFFORTS:
        raise ValueError(f"{where} 的 effort 要写 {' / '.join(EFFORTS)}")
    return cfg


def cli_version(exe, env):
    """版本只用来认是哪一份安装。模型、账号和联网能力由实际选题与调研验证。"""
    try:
        safe = {k: env[k] for k in ("PATH", "HOME", "CODEX_HOME") if k in env}
        p = subprocess.run([exe, "--version"], cwd="/", env=safe, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    match = re.fullmatch(rb"(?:codex-cli )?(\d+\.\d+\.\d+(?:[-+][\w.-]+)?)(?: \(Claude Code\))?", p.stdout.strip())
    return match[1].decode("ascii") if match and not p.returncode else ""


def resolve_cli(name, pin, env):
    """只为审卡选命令。保留入口的绝对路径，避免换工作目录后再让 PATH 选一次。pin 和用户目录那份只管 Codex。"""
    def release(version):
        return tuple(map(int, version.split("."))) if re.fullmatch(r"\d+\.\d+\.\d+", version) else ()

    # 只认绝对目录。切到临时目录前后，空项、. 和相对路径可能指向完全不同的程序。
    search = os.pathsep.join(p for p in env.get("PATH", os.defpath).split(os.pathsep) if os.path.isabs(p))
    first = shutil.which(name, path=search)
    if name != "codex":
        if not first:
            raise ValueError(f"独立业务审卡要用 {name}，PATH 里找不到：装好登好，或者换一家（[blackbox] review_ai）。未起制图或黑盒会话")
        return {"cli": first, "version": cli_version(first, env), "selection": "PATH 首选"}
    home = Path(env.get("HOME") or Path.home())
    if not isinstance(pin, str):
        raise ValueError("[blackbox] review_codex 要写 Codex 可执行文件的绝对路径")
    if pin:
        exe = home / pin[2:] if pin.startswith("~/") else Path(pin)
        if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
            raise ValueError("[blackbox] review_codex 不是可执行的绝对路径，请核对 workflow/config.local.toml，不会改用其他安装")
        return {"cli": str(exe), "version": cli_version(str(exe), env), "selection": "review_codex 指定"}

    local = home / ".local/bin/codex"
    available = local.is_absolute() and local.is_file() and os.access(local, os.X_OK)
    if not first and not available:
        raise ValueError("独立业务审卡要用 codex，PATH 里找不到 codex，~/.local/bin/codex 也不可用：装好登好，或者换一家（[blackbox] review_ai）。未起制图或黑盒会话")
    exe = first or str(local)
    version = cli_version(exe, env)
    why = "PATH 首选" if first else "用户目录"
    # 不遍历执行 PATH 中的其他程序。包装脚本或预发布版无法可靠比较，保留原入口。
    if first and available and (current := release(version)) and not local.samefile(exe):
        other = cli_version(str(local), env)
        if release(other) > current:
            why = f"用户版较新，PATH 首选为 {exe} {version}"
            exe, version = str(local), other
    return {"cli": exe, "version": version, "selection": why}


def describe(config):
    return (f"{config.get('vendor', 'codex').capitalize()}，{config['cli']} {config['version'] or '版本未知'}（{config['selection']}），"  # 15.16.41 及以前的轮没记哪一家，那时只有 Codex
            f"{config['model']} · {config['effort']}")


AGY_SAID = (("conflicts with --effort", "型号名里的档位跟 effort 不一样，两边要写同一档"), ("(available:", "这个型号没有这一档"),
            ("not supported for model", "agy 不认这个型号名，或者它不能调档位（没网、没登录时它也这么说）：跑 agy models 看看"), ("invalid model selection", "agy models 里没有这个型号"),
            ("authentication", "认证失败，请检查 agy 登录"), ("safety filter", "被 Gemini 的内容过滤拦下（偶尔误拦），可以重跑或换一家"))


def failure_reason(vendor, events):
    """会话没成的原因。只转述已知类别，不转发原始请求。"""
    if vendor == "gemini":
        said = " ".join(str(e["result"].get("error", "")) for e in events if isinstance(e.get("result"), dict))
        tiers = re.search(r"\(available: ([\w, ]+)\)", said)
        return next((why for sign, why in AGY_SAID if sign in said), "") + (f"，它有 {tiers[1]}" if tiers else "")
    if vendor == "claude":
        said = {str(e[k]) for e in events[-4:] for k in ("error", "api_error_status") if e.get(k)}  # 只看收尾那几条：中途报过、又缓过来的不算
        return ("model_not_found，当前 CLI 或账号不支持该模型" if said & {"model_not_found", "404"} else
                "认证失败，请检查 Claude 登录" if said & {"authentication_failed", "401"} else
                "请求被限流（429），过一会儿再跑" if said & {"rate_limit", "429"} else "")
    for event in reversed(events):  # Codex 会把服务端错误再次编码成 JSON 字符串
        if event.get("type") not in ("error", "turn.failed"):
            continue
        err = event
        for _ in range(5):
            if isinstance(err, dict):
                if err.get("code") == "model_not_found":
                    return "model_not_found，当前 CLI 或账号不支持该模型"
                if err.get("status") == 401:
                    return "认证失败，请检查 Codex 登录"
                err = err.get("error") or err.get("message")
            elif isinstance(err, str):
                try:
                    err = json.loads(err)
                except ValueError:
                    break
            else:
                break
    return ""


def project_docs(wt):
    """制图、审卡和全量来源清单共用同一组原件。环境说明只给制图定位，不进审卡材料。"""
    from knowledge import CORE, local_material
    docs = {}
    for topic, limit in (("domain", 24000), ("design", 16000)):
        path = local_material(wt, topic)
        name = path if path == f"workflow/{topic}.md" else CORE[topic][0]
        docs[name] = (path, limit)
    return docs


def materials(wt, samples, prs, full, names, basis, experience, clean, env="", *, sources=None):
    """在制图前取快照，不从制图会话的自述推断业务规则。不给 diff、源码、环境命令或账号文件。env：开测前黑盒摸底得的受测环境清单（只有别名、角色、入口和数据的类别）。"""
    def doc(path, limit):
        if not path.is_file() or not path.resolve().is_relative_to(wt.resolve()):
            return ""
        with path.open(errors="replace") as f:
            text = f.read(limit + 1)
        return clean(text[:limit]) + ("（后文截断）" if len(text) > limit else "")

    if sources is None:
        sources = project_docs(wt)
    docs = {name: doc(wt / path, limit) if path else "" for name, (path, limit) in sources.items()}
    docs.update({"样本说明": doc(wt / samples / "README.md", 5000),
                 "测试依据": clean(basis), "手测经验": clean(experience), "受测环境": clean(env)})
    said, cut = bodies(prs, INPUT_ALL - sum(map(len, docs.values())))
    return {"mode": "全量" if full else "增量", "scope": names,
            "PR": [{"number": p["number"], "title": clean(p["title"]), "body": clean(said[p["number"]]),
                    "带入的原始PR": [src["number"] for src in p.get("sources", [])]} for p in prs],
            **docs, "没放全的PR描述": {f"#{n}": f"截掉 {k} 字" for n, k in cut.items()}}


def digest(cards):
    return hashlib.sha256(json.dumps(cards, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def command(config, system, source, room, *, research=False):
    """每一步均为新会话，在空目录 room 里跑 → (命令, 从哪个文件喂输入)。只有不持有项目材料的调研环节能联网，三家都不给命令行、读写文件和 MCP 工具。"""
    model, effort, schema = config["model"], config["effort"], room / "schema.json"
    if config["vendor"] == "claude":
        fed = room / "input.json"  # 材料里写着「@/路径」的，Claude 会自己把那个文件的内容塞进会话，不算工具调用、日志里也看不见。@ 换成 JSON 转义：意思不变，它不再展开
        fed.write_text(source.read_text().replace("@", "\\u0040"))
        return [config["cli"], "-p", "--output-format", "stream-json", "--verbose", "--model", model, "--effort", effort, "--system-prompt", system,
                "--tools", *(["WebSearch", "--allowedTools", "WebSearch"] if research else [""]), "--strict-mcp-config", "--setting-sources", "",
                "--disable-slash-commands", "--no-session-persistence", "--json-schema", schema.read_text()], fed
    if config["vendor"] == "gemini":  # agy 没有限定工具的参数：在 room 里放一张只列了这几样工具的 agent 卡。finish 是它交结构化结果用的，不列就交不出来
        card, turns = room / f".agents/agents/{AGENT}.md", room / "turns.jsonl"
        card.parent.mkdir(parents=True)
        card.write_text(f"---\nname: {AGENT}\ndescription: 独立业务审卡员\ntools:\n{'  - search_web' + chr(10) if research else ''}  - finish\n"
                        f"excludeDefaultComponents: true\nmainAgent: true\nsubagent: false\n---\n{system}")
        turns.write_text("".join(json.dumps({"event": "user", "message": {"content": m}}, ensure_ascii=False) + "\n" for m in messages(source.read_text())))
        deny = [f"{what}(*)" for what in ("command", "read_file", "write_file", "read_url", "execute_url", "mcp")]
        return [config["cli"], "--agent", AGENT, "--model", model, "--effort", effort, "--input-format", "stream-json", "--output-format", "stream-json",
                "--json-schema", str(schema), "--disable-slash-commands", "--settings", json.dumps({"allowNonWorkspaceAccess": False, "permissions": {"deny": deny}})], turns
    return [config["cli"], "exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral",
            *[a for feature in ("shell_tool", "unified_exec", "view_image", "apps", "plugins", "hooks", "memories", "multi_agent")
              for a in ("--disable", feature)], "-c", 'web_search="live"' if research else 'web_search="disabled"',
            "--sandbox", "read-only", "-m", model, "-c", 'approval_policy="never"',
            "-c", "model_reasoning_effort=" + json.dumps(effort),
            "-c", "developer_instructions=" + json.dumps(system, ensure_ascii=False),
            "--output-schema", str(schema), "--output-last-message", str(room / "result.json"), "-"], source


def messages(text):
    """输入比 agy 一条消息的上限长，就按顺序分几条给，最后一条才要结论。"""
    raw, parts = text.encode(), []
    while raw:
        end = min(len(raw), AGY_MESSAGE)
        while end < len(raw) and raw[end] & 0xC0 == 0x80:  # 别从一个字中间切开
            end -= 1
        parts.append(raw[:end].decode())
        raw = raw[end:]
    n = len(parts)
    return parts if n == 1 else [f"（输入太长，分 {n} 段给，按顺序拼起来才是完整的一份。这是第 {i} 段，"
                                 + ("后面还有：先别判断，结果里的字段都填空交回。" if i < n else "到齐了：现在照规矩对完整的输入作答。") + f"）\n{p}" for i, p in enumerate(parts, 1)]


def answer(vendor, events):
    """Claude 和 agy 把结构化结果写在最后的结束事件里。Codex 另写成文件，不走这里。"""
    ends = [e if vendor == "claude" else e.get("result") for e in events if (e.get("type") if vendor == "claude" else e.get("event")) == "result"]
    return ends[-1].get("structured_output") if ends and isinstance(ends[-1], dict) else None


def source_key(url):
    """只比对搜索工具返回的公开页面，不发请求。忽略页内锚点和 CLI 自动附加的来源标记。"""
    if not nonempty(url) or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
        return None
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        if p.scheme not in ("http", "https") or p.username is not None or p.port is not None:
            return None
    except ValueError:
        return None
    if not re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}", host) or host.endswith((".local", ".internal", ".localhost")):
        return None
    query = "&".join(s for s in p.query.split("&") if s != "utm_source=chatgpt.com")
    return p.scheme, host, p.path or "/", query


def web_evidence(vendor, events, online, result=None):
    """只认本次成功会话完成的真实检索 → (搜索词, {来源: 网址和标题})。不能拿开始事件、消息里伪造的链接或上一次重试充数。用了搜索以外的工具就作废。"""
    queries, pages = {"claude": claude_search, "codex": codex_search, "gemini": agy_search}[vendor](events, online)
    queries = list(dict.fromkeys(q for q in queries if nonempty(q)))
    if online and not queries:
        raise ValueError(f"没有可核对的实时搜索结果，请检查 {vendor.capitalize()} 命令行的版本、联网权限和网络")
    return queries, grounded(result) if vendor == "gemini" and online else pages


def grants(vendor, events, online):
    """只核这一场用没用没给的工具，用了就抛。没成的那几场（撞额度、断了）也拿它核。"""
    {"claude": claude_search, "codex": codex_search, "gemini": agy_search}[vendor](events, online)


class Forbidden(ValueError):
    """审核会话用了没给的工具：这一轮作废。跟「结果核不过」分开，接手的那一家犯了也不当它只是接不了。"""


def only(tool, granted):
    if tool not in granted:
        raise Forbidden(f"审核会话使用了未授权的工具 {tool}")


def listed(rows):
    """搜索工具回的一组网页里，认得出公开网址的。"""
    return {key: {"url": r["url"], "title": r.get("title") if nonempty(r.get("title")) else key[1]}
            for r in rows if isinstance(r, dict) and (key := source_key(r.get("url")))}


def codex_search(events, online):
    queries, pages = [], {}
    for event in events:
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        kind = "view_image" if item.get("tool") == "view_image" else item.get("type")
        if kind in ("command_execution", "file_change", "mcp_tool_call", "collab_tool_call", "view_image", "web_search"):
            only(kind, {"web_search"} if online else ())
        if kind != "web_search" or event.get("type") != "item.completed" or item.get("status") in ("failed", "error"):
            continue
        action, results = item.get("action"), item.get("results")
        if not isinstance(action, dict) or not isinstance(results, list):
            continue
        hits = listed(results)
        if action.get("type") == "search" and hits:
            q = action.get("queries") or [action.get("query") or item.get("query")]
            queries += q if isinstance(q, list) else []
        pages.update(hits)
    return queries, pages


def claude_search(events, online):
    queries, pages = [], {}
    for event in events:
        said, got = event.get("message"), event.get("tool_use_result")
        if event.get("type") == "assistant" and isinstance(said, dict):
            for block in said.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    only(block.get("name"), {"StructuredOutput", *(["WebSearch"] if online else [])})
        elif event.get("type") == "user" and isinstance(got, dict) and isinstance(got.get("results"), list):
            hits = listed(x for r in got["results"] if isinstance(r, dict) and isinstance(r.get("content"), list) for x in r["content"])
            queries += [got.get("query")] if hits else []
            pages.update(hits)
    return queries, pages


def agy_search(events, online):
    """agy 的日志只有搜索词，没有搜到哪些页，来源另由 grounded() 核。manage_task 是它自带、去不掉的，只看得到自己的后台任务。"""
    queries = []
    for event in events:
        step = event.get("step_update")
        if not isinstance(step, dict):
            continue
        call = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
        if tool := step.get("tool_name") or call.get("name") or ("invoke_subagent" if step.get("subagent_info") else ""):
            only(tool, {"finish", "manage_task", *(["search_web"] if online else [])})
        if tool == "search_web" and step.get("state") == "DONE" and not call.get("error") and isinstance(call.get("parameters"), dict):
            queries.append(call["parameters"].get("query"))
    return queries, {}


def grounded(result):
    """agy 给的来源是 Google 搜索发的跳转链接。逐条问一次 Google 它通向哪里：真发过的回原网址，改过、编的回 404。只问去向，不打开原网页。"""
    pages, sources = {}, result.get("sources") if isinstance(result, dict) else None
    for s in sources[:6] if isinstance(sources, list) else []:
        url = s.get("url") if isinstance(s, dict) else None
        if not nonempty(url) or not re.fullmatch(r"https://vertexaisearch\.cloud\.google\.com/grounding-api-redirect/[\w=-]+", url):
            continue
        try:
            p = subprocess.run(["curl", "-q", "-s", "-o", os.devnull, "-w", "%{http_code} %{redirect_url}", "--proto", "=https", "--max-time", "20", url],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
            code, _, page = p.stdout.decode(errors="replace").partition(" ")
        except (OSError, subprocess.TimeoutExpired):
            code, page = "", ""
        if code[:1] not in ("3", "4"):
            raise ValueError("核不了 Gemini 给的来源：这台机器上的 curl 没从 Google 问到结果，请检查网络和代理")
        if key := source_key(page):
            pages[source_key(url)] = {"url": page, "title": key[1]}
    return pages


def research_notes(result, pages):
    """交给最终审核的是有出处的业务摘要，不传网页原文或搜索摘要。"""
    if not isinstance(result, dict) or result.keys() != RESEARCH["properties"].keys() or not nonempty(result["journey"]):
        raise ValueError("缺少看卡前独立推演的业务动线")
    sources = result["sources"]
    if not isinstance(sources, list) or not 1 <= len(sources) <= 6:
        raise ValueError("请列出 1 到 6 个有用的公开来源")
    used, notes = set(), {}
    for s in sources:
        if not isinstance(s, dict) or s.keys() != SOURCE["properties"].keys() or not all(map(nonempty, s.values())):
            raise ValueError("每个来源都要给出链接、具体做法和适用边界")
        key = source_key(s["url"])
        if key not in pages or key in used:
            raise ValueError("来源重复或链接与本次搜索记录不符")
        used.add(key)
        if pages[key]["url"] not in [n["url"] for n in notes.values()]:  # agy 的两条跳转链接可能通向同一页，它自己看不出来
            notes[f"S{len(notes) + 1}"] = {**s, **pages[key]}
    return {"journey": result["journey"], "sources": notes}


def validate(result, targets, sources, locked=()):
    """即使 CLI 宣称完成也要逐格对账。漏审、多审、重复结论或没有证据一律不放行。locked 是上一次已通过、不重判的格，对它们多说的不听。"""
    if not isinstance(result, dict) or not isinstance(result.get("checks"), list):
        raise ValueError("没有返回 checks 数组")
    comparison = result.get("comparison")
    if (result.keys() != SCHEMA["properties"].keys() or not isinstance(comparison, dict)
            or comparison.keys() != {"sources", "impact", "gaps"} or not nonempty(comparison["impact"])
            or not isinstance(comparison["gaps"], str)):
        raise ValueError("缺少行业做法与本轮需求的对照")
    ids = comparison["sources"]
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in sources for i in ids):
        raise ValueError("业务对照未引用本轮已核实的来源编号")
    unseen = set(targets)
    problems = []
    for r in result["checks"]:
        if (not isinstance(r, dict) or r.keys() != CHECK["properties"].keys() or not isinstance(r["candidates"], list)
                or any(not isinstance(v, str) for k, v in r.items() if k != "candidates")):
            raise ValueError("审核项字段不完整或格式错误")
        key, verdict = r["target"], r["verdict"]
        if key in locked:
            continue
        if key not in unseen:
            raise ValueError(f"格号不在本轮或重复审核：{key}")
        unseen.remove(key)
        if verdict not in VERDICTS or not r["evidence"].strip() or not r["reason"].strip():
            raise ValueError(f"{key} 缺少有效结论、依据或理由")
        if verdict != "pass":
            if not r["change"].strip():
                raise ValueError(f"{key} 没说怎么改或缺什么依据")
            problems.append(r)
        elif r["change"].strip():
            raise ValueError(f"{key} 判了通过却仍要求改卡")
        if verdict == "uncertain" and key != ROUND and not key.startswith(OPEN):  # 整轮、规则待定那一项没有哪一格可展开：判了 uncertain 只当意见，不为它停
            options = [c for c in r["candidates"] if isinstance(c, dict) and c.keys() == {"kind", "text"} and c["kind"] in KINDS and nonempty(c["text"])]
            if not nonempty(r["question"]) or not 2 <= len(options) <= 3 or len(options) < len(r["candidates"]) or len({same(c["text"]) for c in options}) < len(options):
                raise ValueError(f"{key} 判了 uncertain，要给出一句话问题和 2 到 3 个不同的具体候选")
    if unseen:
        raise ValueError("漏审：" + "、".join(sorted(unseen)))
    return problems


def bodies(prs, room):
    """PR 描述给全文。几个 PR 加起来放不下 room 个字时才截，短的给全、长的平分剩下的，截在哪、截了多少当场写明。→ ({PR 号: 描述}, {PR 号: 截掉几个字})"""
    out, cut = {}, {}
    for i, p in enumerate(todo := sorted(prs, key=lambda p: len(p["body"]))):
        text, share = p["body"].strip(), max(0, room) // (len(todo) - i)
        out[p["number"]] = text
        if len(text) > share:
            cut[p["number"]] = len(text) - share
            out[p["number"]] = f"{text[:share]}\n（#{p['number']} 的描述共 {len(text)} 字，几个 PR 加起来放不下，这里只有前 {share} 字，后面 {len(text) - share} 字没放进来）"
        room -= min(len(text), share)
    return out, cut


# ---- 卡上的格：拆、放回、展开、放行 ----
# 一套卡 = {文件名: 原文；没写出来的是 None}。审核员看的、锁定的、交给黑盒的都照同一种拆法认格，不会有哪一行躲过审核。

def live(text):
    """这张卡上有要审的格（写出来了，又不是 SKIP）。"""
    return text is not None and not re.match(r"\s*STATUS:\s*SKIP", text)


def pieces(text):
    """一张卡 → [[格号；卡头、标题、引用行是空, 原文]]，拼起来一字不差。一格 = 行首是格号的那一行，加上接着写在它下面的说明，到下一格、顶格的标题或引用行为止（缩进的还算它的）。"""
    out = [["", ""]]
    for line in re.findall(r"[^\n]*\n|[^\n]+", text):
        if m := re.match(CELL, line):
            out.append([m.group(1), line])
        elif out[-1][0] and line[0] in "#>":
            out.append(["", line])
        else:
            out[-1][1] += line
    return out


def same(body):
    """格的内容照空白归一后比：换行、缩进变了不算改写。"""
    return " ".join(body.split())


def order(keys):
    return sorted(keys, key=lambda k: [int(x) for x in k.split(".")])


def setting(text, quoted=True):
    """格以外的字里交代入口、账号、对象、前置的那些行：标题、正文、引用行。判据那一段、写着预期（→）的行不算。quoted=False：引用行只要写明账号、前置这些的。"""
    out, rule = [], False
    for line in text.splitlines(keepends=True):
        sure = line[:1] == "#" or re.match(r"[> \t*_-]*(账号|身份|前置|入口|对象|样本)[^：:→\n]{0,8}[：:]", line)
        rule = not sure and (line[:1] == ">" and rule or bool(re.match(r"[> \t*_]*判据", line)))
        if sure or not (rule or "→" in line or line[:1] == ">" and not quoted):
            out.append(line)
    return "".join(out)


def cells(raw, headed=False):
    """整套卡上的格 → {格号: 归一过的内容}。headed：连它上面的标题和交代的账号、对象一起算（入口、分区和用谁的身份写在那，换了，格就不是原来那格了）。
    判据不算：改一格多半要跟着改一条判据，别为它把整张卡都重审一遍。"""
    out = {}
    for text in raw.values():
        parts, path = pieces(text) if live(text) else [], {}
        for i, (key, body) in enumerate(parts):
            if key:
                out[key] = same(" ".join([*path.values(), body]) if headed else body)
            for line in setting(body, not i).splitlines() if not key else []:  # 标题下面交代的话跟着那一级标题走，卡头的管整张卡
                if depth := len(line) - len(line.lstrip("#")):
                    path = {d: t for d, t in path.items() if d < depth} | {depth: line}
                else:
                    top = 0 if line[:1] == ">" else max(path, default=0)
                    path = dict(sorted((path | {top: f"{path.get(top, '')} {line}"}).items()))
    return out


def without(raw, gone):
    """去掉这几格（连同写在它们下面的说明）。"""
    return {name: "".join(body for key, body in pieces(text) if key not in gone) if live(text) else text for name, text in raw.items()}


def renumber(raw, keep, taken, cross):
    """格号重复、前缀跟文件名对不上的行，认不准是哪一格，不能就这么交给审核员和手：换成没用过的合法格号再送审 → (卡, ["原来的号 → 新号"…])。
    keep = {已过审的格号: 内容}：重复的几行里跟它一字不差的那一行留着原号，没有就头一行留着。不是 SKIP 却一格都没写的卡，当没写出来（None）。"""
    rows = {name: pieces(text) if live(text) else [] for name, text in raw.items()}
    stay = {}  # {合法的号: (哪张卡, 第几段)}
    for name, parts in rows.items():
        for i, (key, body) in enumerate(parts):
            if key and key[:2] == name[:2] and (key not in stay or key in keep and same(body) == keep[key] != same(rows[name][stay[key][1]][1])):
                stay[key] = (name, i)
    taken, moved, out = {*taken, *keep, *stay}, [], {}
    for name, parts in rows.items():
        for i, part in enumerate(parts):
            if part[0] and stay.get(part[0]) != (name, i):
                new = name[:2] + part[0][2:]
                new = next_cell(new, taken, cross) if new in taken else new
                taken.add(new)
                moved.append(f"{name} 里的 {part[0]} → {new}")
                part[:] = new, part[1].replace(part[0], new, 1)
        out[name] = raw[name] if not parts else "".join(body for _, body in parts) if any(key for key, _ in parts) else None
    return out, moved


def restore(before, after):
    """改卡时弄丢的格照原样放回原来的位置 → 放回了哪几格。改写过的不算弄丢。after 就地改。"""
    now, back = cells(after), []
    for name, old in before.items():
        rows = [[key, body if body.endswith("\n") else body + "\n"] for key, body in pieces(old)] if live(old) else []
        gone = [key for key, _ in rows if key and key not in now]
        if not gone:
            continue
        back += gone
        if not live(after.get(name)):  # 整张卡没了、改成了 SKIP
            after[name] = old
            continue
        parts, last = pieces(after[name]), 0
        for key, body in rows:
            if key in gone:
                if parts[last][1] and not parts[last][1].endswith("\n"):
                    parts[last][1] += "\n"
                last += 1
                parts.insert(last, [key, body])
            elif key:
                last = next((i for i, (k, _) in enumerate(parts) if k == key), last)
        after[name] = "".join(body for _, body in parts)
    return back


def next_cell(home, taken, cross):
    """给多出来的候选路径分一个没用过的合法格号：跟原格同一个分区往后排。跨模块链只进不退，插不进原来那条，另起一条链。"""
    if home[:2] == cross and home.count(".") == 2:
        return f"{cross}.{max(int(k.split('.')[1]) for k in taken if k[:2] == cross) + 1}.1"
    stem = home.rpartition(".")[0]
    return f"{stem}.{max(int(k.rpartition('.')[2]) for k in taken if k.rpartition('.')[0] == stem) + 1}"


def expand(issues, taken, cross):
    """判了 uncertain 的格 → {原格号: {"question", "candidates": [{"id": "A", "kind", "text", "cell": 写在哪一格}]}}。
    操作相同的几个候选合在原格里走一遍。操作路径不同的各占一格，没有同操作的候选时头一条用原格号（别的格可能引用着它），其余给新号。"""
    taken, out = set(taken), {}
    for r in issues:
        if r["verdict"] != "uncertain":
            continue
        home, rows = r["target"], []
        merged = any(c["kind"] == "result" for c in r["candidates"])
        for letter, c in zip("ABC", r["candidates"]):
            cell = home if c["kind"] == "result" or not merged and not rows else next_cell(home, taken, cross)
            taken.add(cell)
            rows.append({"id": letter, "kind": c["kind"], "text": same(c["text"]).rstrip("。；;"), "cell": cell})
        out[home] = {"question": same(r["question"]), "candidates": rows}
    return out


def spots(items):
    """规则待定的条目 → {格号: (原格号, [写在这一格里的候选])}。"""
    out = {}
    for home, item in items.items():
        for c in item["candidates"]:
            out.setdefault(c["cell"], (home, []))[1].append(c["id"])
    return out


def more(items):
    """展开多出来几格：候选路径分到的新格号，不算原格。"""
    return len(set(spots(items)) - set(items))


def unlisted(name, text, items):
    """该写在这张卡里、却没写或没写全的候选 → {格号: 缺什么}。"""
    body, out = dict(pieces(text)), {}
    for cell, (home, ids) in spots(items).items():
        if cell[:2] == name[:2] and (miss := [x for x in ids if f"候选 {x}" not in body.get(cell, "")]):
            out[cell] = f"{'缺' if cell in body else '这一格没写，要写'}候选 {'、'.join(miss)}（{home} 的规则待定）"
    return out


def unlogged(raw, items):
    """自己列了候选、却没登记成规则待定的格。脚本不会给它标 [规则待定]，手会照普通格盖「过」。"""
    return {key for key, body in cells(raw).items() if key not in spots(items) and re.search(r"候选\s*[A-C]\s*[：:]", body)}


def stranded(gone, raw, cross, items, spare=()):
    """去掉几格以后，要用它们做出来的数据或状态的后续格也走不成 → {格号: 靠的是哪一格}。四种写法都认：[前置: 01.1.2] · 句子里提到前面的格
    （「01.1.2 建的那条」；提到后面的是「带着它去哪」，不算）· 「接上一格」「上一站」 · 跨模块链（cross 那张卡）一站带着东西去下一站，前面断了后面都走不成。
    分出去的候选路径跟原格靠同样的前置，排在它后面的「上一格」说的还是原格。[弱前置: …] 里写的不算：那一格没测时照条件另找起点，不跟着去掉。
    spare：备料另备了起点的格，前一格没了也走得成。"""
    needs, out, split = {}, {}, set(spots(items)) - set(items)
    for text in raw.values():
        before = ""
        for key, body in pieces(text) if live(text) else []:
            if not key:
                continue
            body = re.sub(WEAK, "", body)
            named = re.findall(NUMBER, body)
            for a, b in re.findall(rf"({NUMBER})[ \t]*(?:[~～\-–—]|到|至)[ \t]*({NUMBER})", body):  # 01.1.1～01.1.4：中间的也算
                if a.rpartition(".")[0] == b.rpartition(".")[0]:
                    named += [f"{a.rpartition('.')[0]}.{i}" for i in range(int(a.rpartition(".")[2]), int(b.rpartition(".")[2]))]
            told = re.findall(NUMBER, " ".join(re.findall(NEEDS, body)))
            needs[key] = {d for d in named if d != key and (d in needs or d in told)} | ({before} if before and re.search(r"[上前]一[格站]", body) else set())
            if key[:2] == cross:
                chain, _, stop = key.rpartition(".")
                needs[key] |= {k for k in {*needs, *gone} if k.rpartition(".")[0] == chain and int(k.rpartition(".")[2]) < int(stop)}
            before = before if key in split else key
    for cell, (home, _) in spots(items).items():
        if cell in needs and cell in split:
            needs[cell] = needs[cell] | needs.get(home, set()) - {cell, home}
    needs = {key: on for key, on in needs.items() if key not in spare}
    while found := {key: hit for key, on in needs.items() if key not in gone and key not in out for hit in sorted(on) if hit in gone or hit in out}:
        out |= found
    return out


def gaps(raw):
    """卡上标了 [缺: <类别> <缺的是什么>] 的格 → {格号: (类别, 缺的是什么)}。一格标了几个的照头一个。"""
    return {key: (m.group(1), same(m.group(2)) or "没写缺什么") for key, body in cells(raw).items() if (m := re.search(GAP, body))}


def release(raw, go, items, ok=()):
    """只把过审的格交给黑盒 → {文件名: 原文}，一格不剩的卡不给。候选格由脚本在行尾标明，同一组里有候选这一轮没放行的也写上（不然会把「没走」当成「没命中」）。
    去掉过格、或者有规则待定的卡，格以外的字留标题和交代账号、前置的（审核员是照它们放行的），判据和写着预期的行不给：里面还有没过审的那一格、没定的那条规则的预期，会被拿去当对错。
    ok：过了审、只是这一轮不进黑盒的格（环境缺口）。它们的预期是审过的，去掉它们不算「去掉过格」，判据照给。"""
    out, at = {}, spots(items)
    for name, text in raw.items():
        parts = pieces(text) if live(text) else []
        clean = all((key in go or key in ok) and key not in at for key, _ in parts if key)
        rows = [(key, re.sub(r"[ \t]*" + PENDING, "", body) if clean or key else setting(body, not i)) for i, (key, body) in enumerate(parts) if not key or key in go]
        if any(key for key, _ in rows):
            out[name] = "".join(tagged(body, key, at, items, go) if key in at else body for key, body in rows)
    return out


def tagged(body, key, at, items, go):
    home, ids = at[key]
    lack = [c["id"] for c in items[home]["candidates"] if c["cell"] not in go]
    first, nl, rest = body.partition("\n")
    return f"{first.rstrip()} [{OPEN}: {home} 候选 {'、'.join(ids)}{'；这一轮没走 ' + '、'.join(lack) if lack else ''}]{nl}{rest}"


def candidates_on(line):
    """release() 标的 → {of 原格号, cands 这一格上的候选, lack 同组里这一轮没走的}；不是候选格的返回空。"""
    m = re.search(r"\[" + OPEN + r": (\S+) 候选 ([A-C、]+)(?:；这一轮没走 ([A-C、]+))?\]", line)
    return {"of": m.group(1), "cands": m.group(2).split("、"), **({"lack": m.group(3).split("、")} if m.group(3) else {})} if m else {}


def settle(last, leaves):
    """候选格的章（hit 命中 · miss 没命中）换成结论。一组里命中一个，走过的格都算「规则待定」。整组走完一个都没命中，算应用有问题。
    没命中、同组又还有候选没走成的，定不了，算只走了一部分。"""
    groups = collections.defaultdict(list)
    for key, v in leaves.items():
        if v.get("cands"):
            groups[v["of"]].append(key)
    out = dict(last)
    for keys in groups.values():
        said = [last.get(k) for k in keys]
        lost = set(said) == {"miss"} and not any(leaves[k].get("lack") for k in keys)
        out.update({k: OPEN if "hit" in said else "fail" if lost else "partial" for k in keys if last.get(k) in ("hit", "miss")})
    return out
