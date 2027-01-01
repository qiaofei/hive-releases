"""跨队交接。只记录一次请求的接手及证据，不从摘要发起开发、写表或批准操作。"""
import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import json
import os
import re

import pm_delivery
import task_docs
import team
import team_roles

TEAMS = {"dev": "开发", "test": "测试", "product": "产品", "assistant": "项目助理", "watcher": "项目助理"}
PHASES = {"offered": "待接手", "charging": "扣次待核", "taken": "已接手", "withdrawn": "已收回",
          "verified": "已查证", "failed": "未通过", "missing": "缺证"}
FINISHED = ("verified", "failed", "missing")
NEXT = {"offered": "发起方确认接手人", "charging": "先核对原用量和在途工作，勿重派",
        "taken": "查原执行者进度，勿重派", "withdrawn": "已收回，先查在途结果",
        "verified": "发起方对照原件汇总", "failed": "保留失败，核修复授权和复验条件",
        "missing": "补齐所列条件，再按原范围查证"}
RECORD_ERRORS = (ValueError, OSError, KeyError, TypeError, AttributeError, argparse.ArgumentTypeError)


def label(text):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", text):
        raise argparse.ArgumentTypeError("编号只用小写字母、数字和中间的短横线")
    return text


def line(text):
    if not text.strip() or len(text) > 1000 or not text.isprintable():
        raise argparse.ArgumentTypeError("请用一行简述，原件留在原处")
    return text.strip()


def deadline(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return stamp.isoformat()
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("截止时间应带日期和时区，如 2026-12-17T17:00+08:00")


def parser():
    p = argparse.ArgumentParser(prog="wf team", description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("roles", "查看团队、负责人和岗位卡"), ("status", "只读查进度、证据和用量"),
        ("ask", "交出一个明确的查证问题"), ("take", "确认由谁接手，额外协助先扣次"),
        ("reply", "原接手人交回结果与原件引用"), ("withdraw", "收回单项，保留记录"),
        ("retest", "原执行者在修复后复验，保留上轮证据"),
        ("renew", "原接单人重新核权后换轮。保留旧回执，必查项仍须验证"),
    ):
        cmd = sub.add_parser(name, help=help_text, allow_abbrev=False)
        if name == "roles":
            cmd.add_argument("selector", nargs="?", help="岗位名、卡名，或 product、dev、test、shared、project 分类")
        else:
            cmd.add_argument("request", type=label, help="原委托号")
            if name != "status":
                cmd.add_argument("item", type=label, help="本委托内唯一的查证事项短名")
        if name in ("roles", "status"):
            cmd.add_argument("--json", action="store_true", help="输出结构化结果")
        if name in ("ask", "renew"):
            cmd.add_argument("--watch", type=line, nargs=3, metavar=("班号", "编号", "rev"),
                             help="无开发任务的值班查证须关联本班扫描记录")
        if name == "ask":
            cmd.add_argument("--from", dest="sender", type=lambda key: "assistant" if key == "watcher" else key,
                             choices=("dev", "test", "product", "assistant"), required=True)
            cmd.add_argument("--to", choices=("product", "dev", "test"), required=True)
            cmd.add_argument("--goal", type=line, required=True, help="只查什么")
            cmd.add_argument("--scope", type=line, required=True, help="依据、版本、身份和样本范围")
            cmd.add_argument("--stop", type=line, required=True, help="交什么证据、做到哪里停")
            cmd.add_argument("--until", type=deadline, help="原授权截至时间，不延长原授权")
            cmd.add_argument("--task", type=label, help="开发版任务短名，自动核对原委托及提交")
            cmd.add_argument("--role", choices=("reviewer", "test-runner", "product-review"),
                             help="分工试点的独立职责，只用于已交出的本机候选")
            cmd.add_argument("--required", action="store_true", help="原约定交付前必查，缺证拦住对应开发任务")
            cmd.add_argument("--planned", type=line, help="原流程或人已明确要求的出处。额外协助不填")
        if name in ("take", "reply"):
            cmd.add_argument("--by", type=label, required=True, help="执行者的唯一短名")
        if name in ("take", "withdraw", "retest"):
            cmd.add_argument("--round", type=int, default=1, help="要操作的当前轮次，首轮可省略")
        if name == "reply":
            cmd.add_argument("--round", type=int, required=True, help="接手回执中的轮次")
            cmd.add_argument("--outcome", choices=FINISHED, required=True)
            cmd.add_argument("--result", required=True, type=line)
            cmd.add_argument("--evidence", required=True, type=line, help="原件引用，缺证时写缺口")
            cmd.add_argument("--experience", type=line, help="单列体验发现，不改变原通过条件")
            cmd.add_argument("--test-run", help="关联本项目同一提交的实测轮次 test:T…")
            cmd.add_argument("--fix-part", type=label, help="已定位实现偏差的单个实例。仅预授权且实测失败时尝试一次修复")
        if name in ("withdraw", "retest", "renew"):
            cmd.add_argument("--reason", type=line, required=True)
        if name == "renew":
            cmd.add_argument("--round", type=int, required=True, help="要保留的原轮次")
            cmd.add_argument("--scope", type=line, required=True, help="重新核实的授权出处、版本和样本范围")
            cmd.add_argument("--until", type=deadline, help="原来有期限的须重新确认期限")
    return p


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def folder(wf):
    return task_docs.regular_path(wf.SHARED / ".handoffs")


def check_reply(reply):
    outcome = reply["outcome"]
    result, evidence = line(reply["result"]), line(reply["evidence"])
    if outcome == "verified" and not (pm_delivery.observed(result) and pm_delivery.pass_reference(evidence)):
        raise ValueError("结果不符或缺原件引用，不能登记通过。请给原文位置、原件编号、文件名或链接。缺材料用 missing，实测不符用 failed")


def read_items(wf, request):
    path = task_docs.regular_path(folder(wf) / f"{label(request)}.json")
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if data.get("request") != request or not isinstance(data.get("items"), dict):
        raise ValueError("委托记录异常")
    return data["items"]


def check_round(row):
    line(row["goal"])
    if (row["phase"] not in PHASES or type(row["required"]) is not bool
            or row["sender"] not in TEAMS or row["to"] not in TEAMS or type(row["round"]) is not int):
        raise ValueError("交接记录异常")
    if (watch := row.get("watch")) is not None:
        if (watch != [row["version"][k] for k in ("shift", "key", "rev")]
                or not all(isinstance(v, str) and v for v in watch)):
            raise ValueError("值班查证缺少匹配的班号、编号或版本")
    if row["task"]:
        label(row["task"])
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", row["version"]["head"]):
            raise ValueError("缺少受测提交")
    if row["phase"] == "taken" or row["phase"] in FINISHED:
        label(row["by"])
    if row["phase"] in FINISHED:
        if row["reply"]["outcome"] != row["phase"]:
            raise ValueError("回执与结论不符")
        # 保留旧版回执供查询和复验。只有使用结果时才判定它能否作为通过依据。
        line(row["reply"]["result"])
        line(row["reply"]["evidence"])


def check_history(key, row):
    label(key)
    if not isinstance(row["history"], list) or row["round"] != len(row["history"]) + 1:
        raise ValueError("交接轮次异常")


def read(wf, request):
    items = read_items(wf, request)
    for key, row in items.items():
        check_history(key, row)
        check_round(row)
    return items


def request_rounds(wf, request, sid):
    for key, current in read_items(wf, request).items():
        try:
            check_history(key, current)
            rounds = []
            for number, row in enumerate((*current["history"], current), 1):
                if row["version"].get("shift") != sid:
                    continue
                check_round(row)
                if row["round"] != number:
                    raise ValueError("交接轮次异常")
                rounds.append(row)
        except RECORD_ERRORS:
            yield request, key, None
            continue
        if rounds:
            yield request, key, rounds


def shift_rounds(wf, sid, cache=None):
    """按原班号找各事项的轮次。只读摘要可保留同一份账里其余完好的事项。"""
    try:
        path = folder(wf)
        files = sorted(p for p in path.iterdir() if p.suffix == ".json") if path.exists() else []
    except (*RECORD_ERRORS, SystemExit):
        yield "", "", None
        return
    for file in files:
        try:
            if cache is None:
                yield from request_rounds(wf, file.stem, sid)
                continue
            # wait 每五秒看本机。交接账原子替换，没换过的文件沿用本次等待读到的轮次。
            stat = file.lstat()
            stamp = (stat.st_ino, stat.st_ctime_ns, stat.st_size)
            if file not in cache or cache[file][0] != stamp:
                cache[file] = stamp, list(request_rounds(wf, file.stem, sid))
            yield from cache[file][1]
        except (*RECORD_ERRORS, SystemExit):
            yield file.stem, "", None


def write(wf, request, items):
    path = folder(wf)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    task_docs.replace_bytes(path / f"{request}.json",
                            json.dumps(dict(request=request, items=items), ensure_ascii=False, indent=2).encode())


def version(wf, request, task, watch=None, *, preview=False):
    if watch:
        if task:
            raise ValueError("开发任务按 --task 核对原班次，不能另外指定 --watch")
        sid, key, rev = watch
        state = wf.night().read(wf.STATE / ".nightwatch" / "shift.json")
        record = state.get("queue", {}).get(key, {}).get("record")
        ticket = dict(shift=sid, key=key, rev=rev, record=record)
        if why := wf.night().local_stop(wf.STATE, ticket):
            raise ValueError(why)
        if (not record or state.get("shift") != sid or state.get("failed") or key in state.get("uncertain", {})
                or state["seen"].get(key) != rev):
            raise ValueError("本班没有可核实的原行或最新版本，先核对当班扫描记录")
        if not preview:
            wf.night().require_home(wf, state)
        return ticket
    if not task:
        return {}
    st = wf.load(task)
    if not st.get("wt") or st.get("phase") == "merged":
        raise ValueError("任务还没有可核对的副本，或已交出。只查原进度")
    if team.request_for(wf.SHARED, task) != request:
        raise ValueError("任务不属于这个委托号")
    if st.get("night") and (why := wf.night().local_stop(wf.STATE, st["night"])):
        raise ValueError(why)
    wt = wf.WT / task
    if (str(task_docs.regular_path(wt)) != st["wt"] or
            wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wt, check=False) != st["branch"]):
        raise ValueError("原任务副本或分支已变")
    head = wf.git("rev-parse", "--verify", "HEAD", cwd=wt)
    if (wf.git("--no-optional-locks", "status", "--porcelain", "--untracked-files=normal",
               "--ignore-submodules=none", cwd=wt) or wf.git("rev-parse", "HEAD", cwd=wt) != head):
        raise ValueError("受测副本有未提交改动或版本发生变化，先核对干净提交")
    result = dict(head=head, shift=(st.get("night") or {}).get("shift"), into=st["into"])
    if "stage" in st:
        import stage_checks
        result.update(stage_checks.version(wf, task, st, request))
    return result


def check_deadline(row, at=None):
    if row["until"] and datetime.fromisoformat(row["until"]) <= (at or datetime.now(timezone.utc)):
        raise ValueError("原委托已到期，只查进度")


def check_scope(wf, request, row, *, preview=False):
    check_deadline(row)
    if row["sender"] in ("assistant", "watcher") and not row["version"].get("shift"):
        raise ValueError("当班项目助理只按本班任务交接，单独查证要带 --watch 班号 编号 rev")
    if row["version"] != version(wf, request, row["task"], row.get("watch"), preview=preview):
        raise ValueError("受测提交、班次或目标变化，旧结果留在原轮次，请核对后复验")


def result(row):
    return f"第 {row['round']} 轮 · {PHASES[row['phase']]} · {row.get('by', '未接手')} · {row['goal']}"


def persist(wf, a, items):
    if items[a.item]["version"].get("stage"):
        import stage_checks
        return stage_checks.record(wf, a.request, items, a.item)
    else:
        write(wf, a.request, items)


def mutate(wf, a):
    items = read(wf, a.request)
    row = items.get(a.item)
    if a.action == "ask":
        if a.required and not a.task:
            raise ValueError("交付前必查需要 --task 指定开发任务")
        fields = {k: getattr(a, k) for k in ("sender", "to", "goal", "scope", "stop", "task", "required", "planned", "until", "watch")}
        if a.role:
            import stage_checks
            if not a.task or a.role != stage_checks.ROLES.get(a.to) or a.required:
                raise ValueError("分工职责须与任务和接手方相符。候选验收独立于原有交付前必查项。")
            fields["role"] = a.role
        if row:
            if row.get("sender") == "watcher" and a.sender == "assistant":
                fields["sender"] = "watcher"  # Compare an old receipt without rewriting its identity.
            if row.get("role") != a.role or any(row.get(k) != v for k, v in fields.items()):
                raise ValueError("同一事项已存在，不能用新内容覆盖原委托")
            return "已有请求，勿重派。" + result(row)
        row = dict(**fields, phase="offered", round=1, history=[], created=now(), version=version(wf, a.request, a.task, a.watch))
        if a.role and (not row["version"].get("stage") or any(
                v.get("role") == a.role and v["version"].get("stage") == row["version"]["stage"] for v in items.values())):
            raise ValueError("未找到匹配的分工或同一职责已有查证，请查原回执或复验。")
        check_scope(wf, a.request, row)
        if a.required:
            if wf.load(a.task).get("phase") in ("queued", "gating", "merged"):
                raise ValueError("任务已经进入交付，先核对原进度")
            mark_required(wf, a.request, a.item, a.task)
        items[a.item] = row
    elif not row:
        raise ValueError("找不到原请求，先核对委托号和事项名")
    elif a.round != row["round"]:
        raise ValueError(f"轮次不符。先查 wf team status {a.request}，核对原回执和授权后再用 --round {row['round']}")
    elif a.action == "renew":
        if row["until"] and not a.until:
            raise ValueError("原来有期限，重接须明确当前授权期限")
        if row["phase"] in ("taken", "charging"):
            raise ValueError("原执行者仍在办或扣次待核，先核对用量、在途工作并收回原事项")
        if bool(a.watch) != bool(row.get("watch")):
            raise ValueError("原值班查证须用 --watch 重新核权，普通委托不能改挂值班")
        updated = version(wf, a.request, row["task"], a.watch)
        if a.watch and any(updated[k] != row["version"][k] for k in ("key", "record")):
            raise ValueError("不能改派到其他编号或原行")
        history = row.pop("history")
        history.append(dict(row))
        for key in ("by", "taken", "ended", "reply"):
            row.pop(key, None)
        row.update(phase="offered", version=updated, round=a.round + 1, scope=a.scope, until=a.until,
                   history=history, watch=a.watch, reason=a.reason, created=now())
        check_scope(wf, a.request, row)
    elif a.action == "withdraw":
        if row["phase"] in FINISHED or row["phase"] == "withdrawn":
            return result(row)
        row.update(phase="withdrawn", reason=a.reason, ended=now())
    elif a.action == "retest":
        if not row["task"] or row["phase"] not in (*FINISHED, "taken"):
            raise ValueError("仅已接手的开发版任务可交回原执行者复验")
        updated = version(wf, a.request, row["task"])
        if updated["shift"] != row["version"]["shift"] or updated["into"] != row["version"]["into"]:
            raise ValueError("班次或目标已变，重新核对授权")
        if row["phase"] == "taken" and updated == row["version"]:
            return "已有执行者，先查回执。" + result(row)
        row["history"].append({k: v for k, v in row.items() if k != "history"})
        row.pop("reply", None)
        row.pop("ended", None)
        row.update(phase="taken", version=updated, round=len(row["history"]) + 1, reason=a.reason, taken=now())
        check_scope(wf, a.request, row)
    elif a.action == "take":
        if row["phase"] != "offered":
            if row.get("by") == a.by and row["phase"] == "taken":
                check_scope(wf, a.request, row)
                return "已经接手，查进度，勿重复执行。" + result(row)
            raise ValueError("不能重复接手。" + result(row))
        check_scope(wf, a.request, row)
        if not row["planned"]:
            # 用量可核实且有余额才写待核标记。扣次时若进程中断，不能自动重试。
            def charging():
                row.update(phase="charging")
                persist(wf, a, items)

            used, full = team.use(wf.SHARED, a.request, "add", before_charge=charging)
            if full:
                raise ValueError("原委托的额外加派已用完，沿用已有分工")
            row["add_used"] = used["add"]
        row.update(phase="taken", by=a.by, taken=now())
    else:
        body = dict(result=a.result, evidence=a.evidence, experience=a.experience, outcome=a.outcome)
        if row.get("role") or a.test_run or a.fix_part:
            import stage_checks
            stage_checks.stamp(wf, row, body, a.test_run, a.fix_part)
        if row.get("by") != a.by:
            raise ValueError("执行者与接手回执不符")
        check_reply(body)
        if row["phase"] in FINISHED and row["reply"] == body:
            if row["version"].get("stage"):
                return "仅保留原轮相同回执，未改变当前候选或修订。" + result(row)
            return "已收到相同结果。" + result(row)
        if row["phase"] != "taken":
            raise ValueError("不能提交或覆盖这一轮结果。" + result(row))
        check_scope(wf, a.request, row)
        row.update(phase=a.outcome, reply=body, ended=now())
    a.repair = persist(wf, a, items)
    return result(row)


def required_file(wf, task):
    return task_docs.regular_path(wf.STATE / task / "team-required.json")


def mark_required(wf, request, item, task):
    """按任务单独索引必查项。先写索引，异常中断后重试原请求，不能丢掉拦截。"""
    path = required_file(wf, task)
    index = json.loads(path.read_text()) if path.exists() else {}
    if index.get("request", request) != request:
        raise ValueError("必查项与原委托不一致")
    keys = sorted(set(index.get("items", [])) | {item})
    task_docs.replace_bytes(path, json.dumps({"request": request, "items": keys}).encode())


def check_evidence(wf, task, st, row):
    check_deadline(row)
    tested = row["version"]
    if tested["into"] != st["into"] or tested["shift"] != (st.get("night") or {}).get("shift"):
        raise ValueError("目标分支或班次变化，需重新验证")
    exclusions = [f":(exclude,literal){wf.TASKS}/{task}/{name}" for name in task_docs.ARCHIVED]
    cmd = ["git", "diff", "--quiet", "--ignore-submodules=none", tested["head"], "HEAD", "--", ".", *exclusions]
    if wf.run(cmd, st["wt"], check=False).returncode:
        raise ValueError("受测提交后仍有改动，请核对后交原执行者复验（wf team retest）")


def blocker(wf, task, st):
    """只查此任务明确登记的必查项。报告归档不改变业务版本。"""
    try:
        path = required_file(wf, task)
        request = team.request_for(wf.SHARED, task)
        items = read(wf, request)
        keys = sorted(k for k, v in items.items() if v["task"] == task and v["required"])
        # 两处原件互相核对。索引意外丢失时，仍要执行共享目录中登记的必查项。
        if path.exists():
            index = json.loads(path.read_text())
            if not keys or index != {"request": request, "items": keys}:
                raise ValueError("必查项缺失或委托号已变")
        for key in keys:
            row = items[key]
            if row["phase"] != "verified" or row["reply"]["outcome"] != "verified":
                return f"交付前必查 {request}/{key} 仍为{PHASES[row['phase']]}，请查 wf team status {request}"
            check_reply(row["reply"])
            check_evidence(wf, task, st, row)
    except (*RECORD_ERRORS, SystemExit) as exc:
        return f"无法核对交付前必查项，保留任务。{exc}"
    return ""


def hold_reason(wf, request, row, *, archived_shift=None):
    """查回执现在能否沿用。历史班按留档的原行核对，不拿新班授权重判旧轮次。"""
    try:
        if row["phase"] == "verified":
            check_reply(row["reply"])
        if row["phase"] not in ("offered", "taken", "verified"):
            return ""
        if archived_shift is not None and row.get("watch"):
            ticket = row["version"]
            if why := wf.night().ticket_change(archived_shift, ticket):
                return why
            end = min(datetime.fromtimestamp(archived_shift["until"], timezone.utc), datetime.now(timezone.utc))
            if archived_shift.get("ended"):
                end = min(end, datetime.fromisoformat(archived_shift["ended"]))
            check_deadline(row, end)
            key = ticket["key"]
            if (archived_shift.get("failed") or key in archived_shift.get("uncertain", {})
                    or archived_shift.get("queue", {}).get(key, {}).get("record") != ticket.get("record")):
                return "交班时未能核实原行或版本"
            return ""
        if row["phase"] != "verified" or not row["task"]:
            check_scope(wf, request, row, preview=True)
        else:
            st = wf.load(row["task"])
            if archived_shift is not None:
                ticket = st.get("night") or st.get("night_history") or {}
                if ticket.get("shift") != archived_shift["shift"]:
                    return "原班的开发任务已换班或移走，请按受测提交核对原回执"
                if why := wf.night().ticket_change(archived_shift, ticket):
                    return why
            if st.get("phase") != "merged":
                version(wf, request, row["task"])
                check_evidence(wf, row["task"], st, row)
    except (*RECORD_ERRORS, SystemExit) as exc:
        return str(exc)
    return ""


def status(wf, request, as_json):
    items = read(wf, request)
    usage_hold = ""
    try:
        counts, _ = team.use(wf.SHARED, request, "status")
        usage = {k: counts[k] for k in team.LIMIT}
    except (OSError, UnicodeError, SystemExit) as exc:
        usage = dict.fromkeys(team.LIMIT)
        usage_hold = f"用量待核，暂停额外加派和质疑。{exc}"
    # 只读本机原件。任务内部的 merged 可能只是生成了 PR，不能据此承诺已合入或签收。
    path = task_docs.regular_path(wf.SHARED / "queue.md")
    jobs = {}
    for text in path.read_text().splitlines() if path.exists() else []:
        match = task_docs.ROW.fullmatch(text)
        if not match or (task_docs.request_id(text) or match[1]) != request:
            continue
        name = match[1]
        if name in jobs:
            raise ValueError("队列中有重复任务，请核对原记录")
        st = wf.load(name)
        phase = st.get("phase", "未启动")
        if phase == "merged":
            phase = "已交出，合入、装包及验收另核"
        elif phase not in wf.ENDED and st and (live := wf.work_process.supervisor(name, st)) is not True:
            phase = "上次执行已中断，先核对原件" if live is False else "进程身份待核，勿重复派工"
        jobs[name] = dict(phase=phase, into=st.get("into"), base=st.get("base"),
                          pushed=st.get("pushed"), pr=st.get("pr") or st.get("night_pr"),
                          report=str(wf.docs(name) / "report.md"), note=st.get("said") or st.get("review_pending"))
    for row in items.values():
        row["next"] = NEXT[row["phase"]]
        if why := hold_reason(wf, request, row):
            row["hold"] = why
    if as_json:
        data = dict(request=request, usage=usage, items=items, tasks=jobs)
        if usage_hold:
            data["usage_hold"] = usage_hold
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    budget = usage_hold or f"加派 {usage['add']}/{team.LIMIT['add']} · 质疑 {usage['challenge']}/{team.LIMIT['challenge']}"
    print(f"委托 {request} · {budget}")
    for name, job in jobs.items():
        print(f"{name} · {job['phase']} · {job['pr'] or job['report']}")
    for key, row in items.items():
        tag = " · 必查" if row["required"] else ""
        if row["task"]:
            tag += f" · {row['task']}@{row['version']['head'][:10]}"
        if row.get("watch"):
            tag += f" · {row['watch'][1]} · 班号 {row['watch'][0]}"
        print(f"{key} · {TEAMS[row['sender']]} → {TEAMS[row['to']]} · {result(row)}{tag}")
        print("  暂停 · " + row["hold"] if row.get("hold") else "  " + row["next"])
        print("  " + row["scope"] + " · " + row["stop"])
        if reply := row.get("reply"):
            print("  " + reply["result"] + " · " + reply["evidence"])
            if reply.get("experience"):
                print("  体验发现 · " + reply["experience"])
    if not items and not jobs:
        print("未找到本机交接或队列原件，不能据此开工。")


def command(wf, args):
    a = parser().parse_args(args)
    try:
        if a.action == "roles":
            return team_roles.show(wf, a.selector, a.json)
        if os.environ.get("WF_TASK"):
            if a.action != "status" or team.scope(None) != (wf.SHARED, a.request):
                raise ValueError("任务会话只查本委托。缺口交原接单人协调，成员不另派")
        if a.action == "status":
            return status(wf, a.request, a.json)
        # 新增交付约束与交付互斥。回复只能把待查变成有证据，不能改写已交结果。
        affects_gate = (a.action == "ask" and a.required) or a.action in ("retest", "renew")
        with wf.lock("exit") if affects_gate else nullcontext():
            with wf.lock("handoff-" + a.request):
                print(mutate(wf, a))
        # Only a newly persisted failure can consume explicit prior authority. Never retry on read or replay.
        if repair := getattr(a, "repair", None):
            try:
                with wf.lock("start"):
                    wf.start([repair.task], division=repair)
            except (*RECORD_ERRORS, SystemExit) as exc:
                print(f"实测回执已保留。请核对原委托和在途结果，不重派。{exc}")
    except RECORD_ERRORS as exc:
        raise SystemExit(f"交接暂停，先核对原件。{exc}") from exc
