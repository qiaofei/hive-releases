"""Settings for tools that read their own parts of the two Hive config files."""
import ast
import hashlib
import re
import subprocess
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from template.workflow.engine.tools.hive_paths import engine, RUNTIME_ID, BUNDLE

TOOLS = engine() / "tools"
NAMES = {"claude": "Claude", "codex": "Codex", "gemini": "Antigravity"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
LOCAL = "workflow/config.local.toml"


@cache
def source(file):
    try:
        return file.read_text() if file.resolve() == file.absolute() else ""
    except (OSError, UnicodeError):
        return ""


@cache
def defaults(file, name):
    """Read only literal defaults. Don't load the QA runner or invoke its commands."""
    match = re.search(rf"^{name} = (\{{.*(?:\n[ \t]+.*)*)", source(file), re.M)
    if match:
        try:
            value = ast.literal_eval(match[1])
            if isinstance(value, dict):
                return value
        except (SyntaxError, ValueError, RecursionError):
            pass
    return {}


def table(data, key):
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def group(label, rows, hint="", team=False):
    return dict(label=label, rows=rows, hint=hint, team=team)


def field(shared, mine, section, key, label, kind, default, **meta):
    preset = table(shared, section).get(key, default)
    local = table(mine, section)
    row = dict(id=f"extra:{section}.{key}", label=label, kind=kind,
               now=local.get(key, preset), preset=preset, mine=key in local, **meta)
    # Don't echo malformed config (tables, non-finite numbers, etc.) into the panel.
    for k in ("now", "preset"):
        if kind == "fallback" and isinstance(row[k], str):
            row[k] = [row[k]]
        if not valid(row, row[k]):
            row[k] = None
    return row


def model(shared, mine, vendor, key, label, base, lock="", fallback=None):
    section = "roundtable" if not key else "models" + ("" if vendor == "claude" else "." + vendor)
    path = f"{section}.{key or vendor}"
    def entry(config):
        data = table(config, "roundtable" if not key else "models")
        return table(data, vendor) if key and vendor != "claude" else data

    def resolve(raw):
        values = {**base, **raw}
        # qa-inc checks the stage's own row before borrowing the related stage's settings.
        if fallback and not values.get("model"):
            values = {**fallback, **raw}
        name = values.get("model", "opus" if key and vendor == "claude" else "")
        if not valid_model(name):
            return None
        effort = values.get("effort")
        suffix = name.rpartition("-")[2]
        if lock and lock != "top":
            effort = lock
        elif vendor == "gemini" and suffix in EFFORTS and key and (
                not effort or key == "qa-inc-review" and "effort" not in raw):
            effort = suffix
        elif key and not effort:
            effort = "high"
        return {"model": name, "effort": effort if effort in EFFORTS else ""}

    own = entry(mine).get(key or vendor)
    preset = resolve(table(entry(shared), key or vendor))
    row = dict(id="extra:" + path, label=label, kind="model", vendor=vendor, lock=lock,
               now=resolve(own) if isinstance(own, dict) else preset, preset=preset, mine=own is not None)
    if own is not None and (not isinstance(own, dict) or own.keys() - {"model", "effort"}):
        row["readonly"] = "含其他字段，请直接查看配置文件"
    return row


def models(shared, mine, vendor):
    def rows(config):
        data = table(config, "models")
        return data if vendor == "claude" else table(data, vendor)
    return {**rows(shared), **rows(mine)}


def roundtable(shared, mine):
    dirs = [BUNDLE / "template"] if RUNTIME_ID else (".agents", ".claude", "workflow/engine")
    script = next((source(Path(root) / "skills/roundtable/roundtable.py") for root in dirs
                   if (Path(root) / "skills/roundtable/roundtable.py").is_file()), "")
    if "roundtable" not in script or "seats" not in script:
        return
    seats = field(shared, mine, "roundtable", "seats", "参与席位", "seats", "",
                  hint="用逗号分隔，如 claude,codex。只选一家会分成两席，也可以写 claude:求稳,claude:求简。")
    rows = [seats]
    if "rt.get(" in script:
        for vendor, label in NAMES.items():
            data = models(shared, mine, vendor)
            base = {**table(data, "default"), **table(data, "reviewer")}
            rows.append(model(shared, mine, vendor, "", label, base))
    yield group("圆桌讨论", rows, "每席默认沿用该工具的审查模型。开始讨论时才会调用所选工具。")


def qa_models(shared, mine, qa, review, locks):
    for vendor, name in NAMES.items():
        data = models(shared, mine, vendor)
        base = table(data, "default")
        rows = [model(shared, mine, vendor, "qa-inc", "测试默认", base)]
        normal = {**base, **table(data, "qa-inc")}
        if "qa-inc-{stage}" in qa:
            for key, label in (("carto", "制图"), ("data", "备料"), ("probe", "环境摸底"), ("blackbox", "黑盒实测")):
                if key in ("data", "probe") and f"qa-inc-{key}" not in qa:
                    continue
                lock = locks.get(vendor, "top" if vendor == "gemini" else "") if key == "blackbox" else ""
                fallback = None
                if key in ("data", "probe"):
                    related = "qa-inc-carto" if key == "data" else "qa-inc-blackbox"
                    fallback = {**base, **table(data, related), **table(data, "qa-inc")}
                rows.append(model(shared, mine, vendor, "qa-inc-" + key, label, normal, lock, fallback))
        if preset := table(review, vendor):
            rows.append(model(shared, mine, vendor, "qa-inc-review", "业务审卡", preset))
        yield group("测试模型 · " + name, rows, "审卡有独立预设。黑盒实测固定使用最高强度。")


def modules(shared):
    names = set()
    for entries in table(shared, "owners").values():
        if isinstance(entries, str):
            names.add(entries)
        elif isinstance(entries, list):
            names.update(m for m in entries if isinstance(m, str))
    return sorted(names)


def blackbox(shared, mine):
    file = TOOLS / "qa-inc.py"
    qa, bb = source(file), defaults(file, "DEFAULTS")
    if not bb or 'local.get("blackbox"' not in qa:
        return

    def fields(specs, team=False):
        for key, label, kind, meta in specs:
            if key not in bb:
                continue
            row = field(shared, {} if team else mine, "blackbox", key, label, kind, bb[key], **meta)
            if team and key in table(mine, "blackbox"):
                row["readonly"] = "本机有覆盖，请先核对 config.local.toml"
            yield row

    yield group("增量测试工具", list(fields([
        ("carto_ai", "制图与备料", "vendor", {"empty": "跟随开发"}),
        ("review_ai", "业务审卡", "vendor", {"empty": "跟随审查"}),
        ("blackbox_ai", "黑盒实测与摸底", "vendor", {"empty": "跟随开发"}),
        ("fallback_ai", "额度用完时", "fallback", {"hint": "接手的工具将获得本场材料，并使用它自己的额度。"}),
    ])), "旧版引擎的审卡固定使用 Codex。" if "review_ai" not in bb else "")
    yield group("测试范围与用量", list(fields([
        ("modules", "测试模块", "multi", {"choices": [*(modules(shared) or ["app"]), "cross-flows"], "empty": "全部模块",
                                      "hint": "只限制未指定 PR 的测试。cross-flows 表示跨模块流程。"}),
        ("dry_run", "试运行", "bool", {"hint": "开启后仍会运行测试，结果只留在本机，不写待审池和动线表。"}),
        ("hours", "回看时长", "number", {"min": 1, "unit": "小时"}),
        ("max_cells", "每轮最多", "number", {"min": 1, "unit": "格"}),
        ("full_steps_per_cell", "全量巡检每格", "number", {"min": 4, "max": 12, "unit": "步"}),
        ("session_max_min", "单场会话上限", "number", {"min": 1, "unit": "分钟"}),
        ("probe_hours", "摸底结果复用", "number", {"min": 0, "unit": "小时", "decimal": True, "hint": "设为 0 会在每轮重新摸底。"}),
        ("probe_max_min", "环境摸底上限", "number", {"min": 1, "unit": "分钟", "decimal": True}),
    ])))
    yield group("测试计划与保留", list(fields([
        ("poll_minutes", "轮询间隔", "number", {"min": 0, "unit": "分钟", "hint": "设为 0 关闭轮询。"}),
        ("daily_at", "每天运行", "time", {"hint": "按本机时间执行，留空关闭。"}),
        ("keep_runs_days", "结果保留", "number", {"min": 0, "unit": "天", "hint": "设为 0 永久保留。"}),
    ])), "轮询和定时在下次执行 daemon-install 后生效。保存不会启动任务。")
    if '"qa-inc"' in qa:
        review = defaults(TOOLS / "qa_card_review.py", "DEFAULT")
        if "model" in review:
            review = {"codex": review}
        yield from qa_models(shared, mine, qa, review, defaults(file, "TOP"))
    yield group("测试环境与验收", list(fields([
        ("probe", "测前摸底", "bool", {"hint": "开测前先用一场只读会话检查测试环境。"}),
        ("viewport", "窗口尺寸", "viewport", {"hint": "按宽度和高度填写，例如 1280x800。"}),
        ("needs_timeout_s", "服务就绪超时", "number", {"min": 1, "unit": "秒", "decimal": True}),
        ("min_stamp_rate", "最低完成比例", "number", {"min": 0, "max": 1, "decimal": True, "hint": "填 0 到 1 之间的数。1 表示全部走完才推进测试进度。"}),
        ("bases", "跟踪分支", "branches", {"hint": "每行一项，如 main 或 dev/*。留空只看默认分支。"}),
        ("pool_rulers", "直接进入待审池", "multi", {"choices": ["runtime", "clip", "occlusion", "i18n", "console"], "empty": "仅作线索"}),
    ], True)), team=True)


def collaboration(shared):
    needs = source(TOOLS / "needs-lark.py")
    rows = []
    for key, label, kind, default, hint in [
        ("tz", "团队时区", "zone", "Asia/Singapore", "使用 IANA 名称，例如 Asia/Shanghai、America/Los_Angeles。"),
        ("ref", "只读参考表", "list", [], "填写需求表中的表名，每行一个。"),
        ("runs", "测试轮次表", "bool", False, "请先建好测试轮次表。这个开关只控制使用，不会建表。"),
    ]:
        if f'test.get("{key}")' in needs:
            rows.append(field(shared, {}, "test", key, label, kind, default, hint=hint))
    yield group("飞书与测试记录", rows, team=True)

    def status(label, value):
        return dict(label=label, readonly="已配置" if value else "未配置")
    rows = [status(label, table(shared, section).get(key)) for section, key, label in (
        ("test", "folder", "飞书文件夹"), ("test", "base", "团队多维表格"), ("test", "tool", "记录工具"),
        ("setup", "command", "初始化"), ("setup", "cleanup", "清理副本"), ("gate", "command", "交付检查"),
        ("app", "start", "启动应用"), ("app", "ready", "检查就绪"), ("app", "stop", "停止应用"))]
    rows.extend([status("通知命令", shared.get("notify")), status("底线路径", table(shared, "paths").get("redlines")),
                 status("项目经理权限", table(shared, "project").get("leaders")),
                 dict(label="成员与分工", readonly=f'{len(table(shared, "people"))} 人 · {len(modules(shared))} 个模块')])
    yield group("项目接入", rows, "脚本、账号、权限和接入地址请在 workflow/config.toml 中核对。", team=True)


def read(shared, mine):
    return [g for g in (*roundtable(shared, mine), *blackbox(shared, mine), *collaboration(shared)) if g["rows"]]


def valid_model(name):
    return isinstance(name, str) and bool(re.fullmatch(r"[A-Za-z0-9][\w./:@-]{0,99}(?:\[1m\])?", name))


def valid_seats(value):
    seats = []
    for item in value.split(","):
        vendor, _, angle = item.partition(":")
        vendor = "gemini" if vendor.strip() == "agy" else vendor.strip()
        if vendor not in NAMES:
            return False
        seats.append((vendor, angle.strip()))
    # A single vendor without an angle automatically gets two opposing seats.
    if len(seats) == 1:
        return not seats[0][1]
    seen = [v for v, _ in seats]
    return all(angle or seen.count(v) == 1 for v, angle in seats)


def valid(row, value):
    kind = row["kind"]
    if kind == "number":
        return (type(value) is int or row.get("decimal") and type(value) is float) and row["min"] <= value <= row.get("max", 2**31 - 1)
    if kind == "bool":
        return type(value) is bool
    if kind == "model":
        if not isinstance(value, dict) or value.keys() != {"model", "effort"} or not valid_model(value["model"]):
            return False
        effort = value["effort"]
        if effort not in EFFORTS or row["lock"] not in ("", "top", effort):
            return False
        if row["vendor"] == "gemini" and value["model"].rpartition("-")[2] != effort:
            return False
        return True
    if kind in ("list", "multi", "branches", "fallback"):
        if not (isinstance(value, list) and len(value) <= 512 and
                all(isinstance(v, str) and 0 < len(v) <= 150 and v.strip() == v and v.isprintable() for v in value)
                and len(set(value)) == len(value)):
            return False
        if kind == "branches":
            return all(re.fullmatch(r"[\w*][\w*./-]*", b) and ".." not in b and "//" not in b and not b.endswith(("/", ".")) for b in value)
        return all(v in (NAMES if kind == "fallback" else row.get("choices", value)) for v in value)
    if not isinstance(value, str) or len(value) > 1024 or not value.isprintable():
        return False
    if kind == "vendor":
        return value in NAMES or value == ""
    if kind == "seats":
        return valid_seats(value)
    if kind == "time":
        return not value or bool(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value, re.ASCII))
    if kind == "viewport":
        return bool(re.fullmatch(r"[1-9][0-9]{1,3}x[1-9][0-9]{1,3}", value))
    if kind == "zone":
        try:
            ZoneInfo(value)
            return True
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return False
    return False


def write(request, texts, parsed, main, edit, replace, refresh, refused):
    """Rebuild the allowlist for this checkout. Never accept paths or types from the UI."""
    team = request.get("team") is True
    options = {r["id"]: r for g in read(*parsed) if g["team"] == team for r in g["rows"] if not r.get("readonly")}
    file = "workflow/config.toml" if team else LOCAL
    path = (Path.cwd() if team else main) / file
    before = text = texts[0 if team else 1]
    for change in request["changes"]:
        row = options.pop(change["id"], None)
        if not row or "value" not in change:
            raise refused("该设置不可修改、保存范围不符或同一项重复出现。")
        value = change["value"]
        if value is not None or team:
            if not valid(row, value):
                raise refused(f"请检查「{row['label']}」的填写内容。")
            if not team and value == row["preset"] and row["kind"] != "model":
                value = None
        text = edit(text, row["id"].removeprefix("extra:").split("."), value, file)
    if text != before:
        if not team and subprocess.run(["git", "-C", str(main), "check-ignore", "-q", LOCAL], timeout=10).returncode:
            raise refused(f"先把 {LOCAL} 加进项目的 .gitignore，免得个人配置被提交。")
        replace(path, before, text)
    result = refresh()
    if team:
        result["teamDigest"] = hashlib.sha256(text.encode()).hexdigest()
    return result
