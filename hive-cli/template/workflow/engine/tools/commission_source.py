"""Load a confirmed original, project constraints and current shift vetoes.

No write, no authority inferred from a title or a model. External reads run before
taking the dispatch locks. The local owner and the exact original are checked again
before using the result at each irreversible boundary.
"""
import json
import math
import re

import autonomy
import night_level
import task_docs
import work_dispatch
import work_records as records


def profile(wf):
    cfg = wf.CFG.get("autonomy", {})
    files, context = cfg.get("files"), cfg.get("context", [])
    check, minutes = cfg.get("accept"), cfg.get("minutes", 30)
    if (not isinstance(files, list) or not 1 <= len(files) <= 8 or not isinstance(context, list)
            or len(context) > 24 or not isinstance(check, str) or type(minutes) is not int or not 1 <= minutes <= 120):
        raise ValueError("请核实 [autonomy] 的 files、context、accept 与 minutes。")
    paths = [*files, *context, check, *cfg.get("local", {}).values()]
    for p in paths:
        if (not isinstance(p, str) or not re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", p)
                or p.startswith(("workflow/engine/", "workflow/tasks/")) or p in (wf.CONF, wf.LOCAL)):
            raise ValueError("本机试点只支持明确列出的普通文件。")
    if len(set(paths)) != len(paths) or any(p.startswith(("workflow/", "tests/", "test/")) for p in files):
        raise ValueError("只改原型文件，范围不得重叠或包含流程和检查程序。")
    if any(wf.SETUP.get(k) for k in ("command", "cleanup")) or not (wf.GATE.get("command") or "").strip():
        raise ValueError("试点需有项目完成门，暂不支持额外安装或清理步骤。")
    if not check.endswith((".py", ".cjs", ".mjs", ".js")):
        raise ValueError("请指定已固定的 Python 或 Node 验收脚本。")
    cap = wf.CFG.get("task_max_hours", 6)
    retries = wf.CFG.get("max_gate_fails", 3)
    if (type(cap) not in (int, float) or not math.isfinite(cap) or cap <= 0
            or type(retries) is not int or retries < 0):
        raise ValueError("请核实项目时间和返工上限。")
    return dict(files=files, context=context, accept=check, minutes=min(minutes, cap * 60), rework=min(1, retries))


def contents(wf, base, files, limit=160000):
    out = {}
    for p in files:
        line = wf.git("ls-tree", base, "--", p, cwd=wf.ROOT)
        if not line.startswith(("100644 blob ", "100755 blob ")):
            raise ValueError("原件不是 Git 中的普通文件。")
        raw = records.read(wf.ROOT / p, limit)
        if "\x00" in raw or wf.git("hash-object", "--no-filters", "--", p, cwd=wf.ROOT) != line.split()[2]:
            raise ValueError("原件与核准的检出不符。")
        out[p] = raw
        limit -= len(raw.encode())
    return out


def head(wf):
    branch = wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False)
    if not branch or wf.git("status", "--porcelain", "--untracked-files=normal", cwd=wf.ROOT):
        raise ValueError("请用干净、已提交且明确选定分支的独立检出。")
    return branch, wf.git("rev-parse", "HEAD", cwd=wf.ROOT)


def original(wf, ref, base, watch=None):
    """Local trusted briefs are pinned by project enrolment. Online originals must
    still be assigned, confirmed, complete, unclaimed and in the current release."""
    if ref.startswith("local:"):
        if watch:
            raise ValueError("值守只接当前原行。")
        name = records.label(ref[6:])
        path = wf.CFG["autonomy"].get("local", {}).get(name)
        if not path:
            raise ValueError("未找到已纳入项目范围的本地原件。")
        brief = contents(wf, base, [path], 12000)[path].strip()
        body, split, criteria = brief.partition("\n## 验收\n")
        if not split or not autonomy.substantive(body) or not autonomy.substantive(criteria):
            raise ValueError("本机原件须写清需求和验收。")
        key = records.identity("project", "版本", ref, path)
        return dict(ref=ref, key=key, row=records.row_identity("project", "版本", path),
                    rid=path, version=autonomy.digest(brief), brief=brief)
    if not re.fullmatch(r"NO\.\d+", ref):
        raise ValueError("请给本版原需求编号或已核实的本机原件。")
    import night_board as board
    if watch:
        shift = wf.night().read(wf.night().Watch(wf).file)
        if shift.get("shift") != watch["shift"] or shift.get("mode") != "autonomous":
            raise ValueError("值守授权已变化。")
        item = wf.night().check_item(wf, shift, ref, watch["rev"], "verify")
        identity = shift["binding"]
    else:
        _, _, identity, _ = board.identity(wf)
        work, _, _ = board.snapshot(wf, identity, dict(tiers=1),
                                    dict(only=["需求"], ids=[ref], readonly=False), checking=ref)
        item = work.get(ref)
    if not item or item["kind"] != "需求" or item["action"] not in ("verify", "plan", "inspect"):
        raise ValueError(item["reason"] if item else "原行不在本人本版独立负责范围。")
    row = item["row"]
    if any(not wf.repo.contains_task(base, task, preview=True) for task in item.get("dependencies", [])):
        raise ValueError("本机原型还没有前置交付，请先核实受测版本。")
    if (board.one(row.get("状态")) != "已确认" or board.plain(row.get("任务")).strip()
            or board.plain(row.get("PR")).strip() or item.get("blockers")):
        raise ValueError("原行尚未确认，已有交付或有阻塞。")
    brief = board.plain(row.get("需求")).strip() + "\n## 验收\n" + board.plain(row.get("验收场景")).strip()
    if len(brief) > 12000 or not row.get("record_id"):
        raise ValueError("原件不完整或过长，请核实。")
    return dict(ref=ref, key=item["work_key"], row=item["work_row"], rid=row["record_id"],
                version=item["rev"], fingerprint=autonomy.digest([row])[:20], brief=brief, account=identity)


def local_check(wf, source, watch=None, *, full=False):
    """Check vetoes by number AND original id, even after takeover or a new shift."""
    if source["ref"].startswith("local:"):
        return
    import night_choices as choices
    night = wf.night()
    shift = night.read(records.regular(night.Watch(wf).file))
    ref, rid = source["ref"], source["rid"]
    if reason := choices.barrier(shift, ref, rid):
        raise ValueError(reason)
    if watch:
        night.require_shift(shift, watch["shift"])
        if (shift.get("failed") or shift.get("mode") != "autonomous" or shift["scope"]["readonly"]
                or shift["seen"].get(ref) != watch["rev"]):
            raise ValueError("值守暂停、授权或原件变化。")
    if night.active(shift) and shift["scope"]["readonly"]:
        raise ValueError("该班只读，不自动开工。")
    checks, advice = [], []
    reserved = work_dispatch.duty(wf, ref, rid, checks, advice)
    if full:
        work_dispatch.existing(wf, dict(action="develop"), ref, rid, checks, advice, reserved)
    if reserved or checks or advice:
        raise ValueError("值守尚有保留委托或重叠工作，请核对原结果。")


def project(wf, setting):
    """Local preflight, once per board scan and again when claiming an original."""
    rev = autonomy.enrolled(wf, setting)
    branch, base = head(wf)
    cfg = profile(wf)
    contents(wf, base, [cfg["accept"]], limit=2_000_000)
    contents(wf, base, cfg["files"])
    contents(wf, base, cfg["context"])
    # The request can neither sign nor override protected paths. No signatures are
    # accepted in this mode, including signatures in the project's local brief.
    if wf.unsigned(cfg["files"], wf.REDLINES, wf.ROOT / wf.CONF, []):
        raise ValueError("项目允许的原型范围碰到底线，不自动开工。")
    try:
        minutes = json.loads(records.read(wf.STATE / "gate.json"))["minutes"]
        if type(minutes) not in (int, float) or minutes < 0 or not math.isfinite(minutes):
            raise ValueError
    except records.ERRORS:
        raise ValueError("请先完成 wf check。") from None
    local = wf.MAIN / wf.LOCAL
    personal = autonomy.digest(records.read(local) if local.exists() else "")
    return dict(owner=str(wf.ROOT), branch=branch, base=base, policy=rev, personal=personal,
                level=setting["level"], profile=cfg)


def current(wf, ref, *, watch=None):
    context = project(wf, night_level.load(wf.STATE))
    return dict(**context, source=original(wf, ref, context["base"], watch), watch=watch)


def recheck(wf, contract, *, online=False):
    source = contract["source"]
    if online and not source["ref"].startswith("local:"):
        if original(wf, source["ref"], contract["base"], contract["watch"]) != source:
            raise ValueError("原行、验收或负责人已变。")
    setting = night_level.load(wf.STATE)
    local = wf.MAIN / wf.LOCAL
    if (setting["level"] != contract["level"] or autonomy.enrolled(wf, setting) != contract["policy"]
            or autonomy.digest(records.read(local) if local.exists() else "") != contract["personal"]
            or head(wf) != (contract["branch"], contract["base"]) or str(wf.ROOT) != contract["owner"]):
        raise ValueError("等级、项目、版本或授权已变，已停。")
    local_check(wf, source, contract["watch"])


def clear(wf, name, st):
    """Human handbacks always win over a report produced by a member."""
    for path in (wf.SHARED / name / "work" / "report.md", wf.SHARED / name / "prd.md",
                 wf.STATE / name / "team-required.json", wf.STATE / name / "switch.json"):
        if records.regular(path).exists():
            raise ValueError("已有任务书、人工退回、交接或切换请求，转原委托核实。")
    if name in task_docs.queue(records.regular(wf.SHARED / "queue.md")):
        raise ValueError("任务已在旧队列，不能自动接管。")
    if (wf.SHARED / ".handoffs").exists():
        import handoff
        if why := handoff.blocker(wf, name, st):
            raise ValueError(why)
