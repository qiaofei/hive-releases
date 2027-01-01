"""Read-only views of native Hive records. Do not create lock files, call Lark or launch work."""
import argparse
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
import re
import time

import task_docs
import work_process
import work_records as records
from wf_files import goal_text, section, task_message, trial_text

STALE = 60 * 60
RECENT = 7 * 24 * 60 * 60
PHASES = {
    "planned": ("未启动", "核对前置和原授权后，按计划开工"),
    "starting": ("准备启动", "等监督进程接手"), "setup": ("准备环境", "等待环境就绪"),
    "running": ("执行中", "查进度和原会话，无需重复派工"),
    "gating": ("交付检查中", "核完检查结果再交付"), "queued": ("等待交付检查", "前一项结束后继续"),
    "slot": ("排队中", "等空闲名额"), "after": ("等前置", "前置交出后由引擎接续"),
    "quota": ("等额度", "到时由引擎再试，勿重复启动"),
    "need_human": ("等本人决定", "核对报告中的待决项，再由本人决定"),
    "stopped": ("已暂停", "先查暂停原因和在途工作，保持暂停"),
    "stuck": ("卡住了", "先核对失败原件和在途工作"),
    "merged": ("已交出", "对照原件核实合入、装入和验收，不能据此签收"),
}
TYPES = {"dev": "开发", "job": "委托", "team": "跨队", "night": "值班", "qa": "增量质检", "goal": "跟进",
         "test": "测试", "pr": "审批"}


def stamp(value):
    if isinstance(value, str):
        date = datetime.fromisoformat(value)
        if date.tzinfo is None:
            raise ValueError("时间缺时区")
    else:
        date = datetime.fromtimestamp(value, timezone.utc)
    return date.astimezone().isoformat(timespec="seconds")


def clean(value, size=320):
    plain = " ".join(str(value).split())
    return plain if len(plain) <= size else plain[:size - 1] + "…"


def row(kind, key, title, owner, status, summary, next_step, at, *, attention=False, closed=False, details=(), **fields):
    return dict(id=kind + ":" + key, kind=TYPES[kind], title=clean(title, 160), owner=clean(owner, 64),
                status=clean(status, 72), summary=clean(summary), next=clean(next_step), updated=stamp(at),
                attention=attention, closed=closed, details=[clean(s, 1500) for s in details if s], **fields)


def dropped(st):
    """The person said not to do this one. Its branch and files stay, and starting it again takes this back."""
    return (st.get("phase") in ("stopped", "stuck", "need_human") and "dropped" in st
            and st["dropped"] == st.get("total", {}).get("restarts", 0))


def job(data, wf=None):
    events, receipt = data["events"], data["receipt"]
    current = events[-1]
    phase = current["phase"]
    status, tip = records.PHASES[phase], current["next"]
    past = time.time() - datetime.fromisoformat(current["at"]).timestamp()
    attention = phase in ("decision", "blocked", "uncertain")
    if phase == "dispatch":
        if receipt.get("status") == "sent":
            status = "会话已开，等接手"
            tip = "查原会话是否已接手，勿重复交办"
            attention = past >= 600
            if attention:
                status = "接手待核"
        else:
            attention = True
            tip = "核实会话和在途工作。结果不明，勿重复交办"
    if phase == "doing" and past >= STALE:
        status, attention = "一小时无新进展", True
        tip = "先查原执行者，勿按超时重派。" + tip
    if phase == "uncertain":
        tip = "先查原件和回执，勿重复操作。" + tip
    details = [f"发起工作区 · {data['home']} · {data['branch']}", f"当前修订 · {current['rev']}"]
    if data.get("source"):
        details.append("来源 · " + data["source"] + (" · 当时版本 " + data["version"] if data.get("version") else ""))
    if receipt:
        result = {"sent": "启动已回执", "unknown": "启动未能确认", "refused": "确认未启动"}
        details.append(result[receipt["status"]] + " · " + stamp(receipt["at"]))
    session = data.get("session", {})
    where = {k: receipt[k] for k in ("chat", "terminal") if receipt.get(k)}
    if session.get("chat") or session.get("terminal"):  # Later than the launch receipt.
        where = {k: session[k] for k in ("chat", "terminal") if session.get(k)}
    for field, label in (("chat", "会话"), ("terminal", "终端"), ("operation", "启动操作")):
        if receipt.get(field):
            details.append(f"{label} · {receipt[field]}")
    for field, label in (("chat", "最近会话"), ("terminal", "续开的终端")):
        if session.get(field) and session[field] != receipt.get(field):
            details.append(f"{label} · {session[field]}")
    for event in reversed(events):
        parts = [stamp(event["at"]), event["rev"], event["owner"], records.PHASES[event["phase"]], event["summary"]]
        parts.extend(label + event[k] for k, label in (("why", "原因 · "), ("evidence", "依据 · "), ("next", "接着 · "))
                     if event.get(k))
        details.append(" · ".join(parts))
    result = row("job", data["key"], data["goal"], current["owner"], status, current["summary"], tip, current["at"],
               attention=attention, closed=phase in records.CLOSED, details=details, rev=current["rev"],
               chat=where.get("chat", ""), terminal=where.get("terminal", ""), home=data["home"],
               agent=session.get("agent", ""), resume=session.get("resume", ""), reopened=bool(session.get("terminal")),
               resumes=bool(session.get("resume")), evidence=current.get("evidence", ""),
               reach=bool(where or session.get("resume")), stamp=records.receipt_stamp(data), phase=phase, version=data["version"],
               workRow=data.get("row_key", ""), responsible="", handler="")
    if "commission" in data or "project" in data or "stage" in data:
        result["reserved"] = True
        if phase == "refused":
            result["next"] = "核对本次未启动的原因，保留原委托，不自动重派。"
    if "commission" in data:
        import commission_view
        commission_view.display(wf, data, result)
    # owner is the last checkpoint, including a stop or a handback. Old jobs
    # may have changed hands or lost their first event; never infer a principal.
    if result["phase"] == "doing":
        result["handler"] = result["owner"]
    if "stage" in data:
        import stage_view
        stage_view.display(wf, data, result)
    return result


def is_trial(wf, name, st, listed=None):
    """交接单和重新交办都核对演练标记。列表可复用本次已读的队列。"""
    if "goal_local" in st or "goal_candidate" in st:
        return True
    if listed is None:
        path = records.regular(wf.SHARED / "queue.md")
        listed = name in task_docs.queue(path, read=records.read).trials
    if listed or st.get("phase") == "merged":
        return listed
    prd = records.regular(wf.SHARED / name / "prd.md")
    return prd.exists() and goal_text(records.read(prd))


def development(wf, name, st, queued, modified, listed=False):
    if not records.NAME.fullmatch(name) or not isinstance(st, dict) or not st and not queued:
        raise ValueError("无效任务记录")
    if "commission" in st:
        key = st["commission"]["source"]["key"]
        link = records.load(wf.STATE, key)
        if not link or link.get("commission", {}).get("task") != name:
            raise ValueError("委托原件待核。")
        return None  # The one owner and evidence trail are on the job.
    phase = st["phase"] if st else "planned"
    state, tip = PHASES[phase]
    folder = wf.SHARED / name / "work"
    trial = is_trial(wf, name, st, listed)
    output = folder / "development" if trial else folder
    progress = records.regular(output / "progress.md")
    report = records.regular(folder / "report.md")
    if trial and not report.exists():
        report = records.regular(output / "report.md")
    lines = [s.lstrip("-* ") for s in section(records.read(progress), "做到哪").splitlines() if s.strip()] if progress.exists() else []
    questions = section(records.read(report), "要你定什么") if report.exists() else ""
    if trial:
        questions = trial_text(questions)
    said = task_message(st, trial=trial)
    prd = records.regular(folder.parent / "prd.md")
    about = re.match(r"\s*# (.+)", records.read(prd)) if prd.exists() else None
    target, prior, source = queued or ("", None, "")
    into, prior = st.get("into", target), st.get("after", prior)
    home = st.get("home") or (str(wf.MAIN) if st else "")
    latest = lines[-1] if lines else ""
    attention = phase in ("need_human", "stuck")
    at = progress.stat().st_mtime if lines else st.get("t0") or modified
    if phase not in ("running", "gating"):
        at = modified
    summary = latest or "尚无进度节点"
    if phase == "merged":
        summary = said or summary
    if phase in ("stuck", "need_human"):
        summary = questions or (said or summary).splitlines()[0]
    if phase == "stopped":  # What it was asking no longer needs an answer.
        summary = latest or said.splitlines()[0] if said else summary
    if phase == "after":
        summary = f"等待 {prior or '前置任务'} 交出"
    if phase == "quota" and st.get("wait_until"):
        summary = time.strftime("%m-%d %H:%M 再试", time.localtime(st["wait_until"]))
    if phase == "planned":
        summary = (f"起于 {source} " if source else "") + f"并回 {into or '待定'}" + (f" · 在 {prior} 之后" if prior else "")
    if trial:
        if phase == "planned":
            summary = f"本地目标演练 · 起点 {into or '待核'}，只留候选"
            tip = "核对目标、草案、单文件和验收授权后另行点名。不能批量启动。"
        elif phase in ("need_human", "stopped", "stuck"):
            state = "演练交件待核" if st.get("goal_candidate") else "演练已停止"
            tip = "回发起工作区用 wf goal status 核对原请求和候选。不可重派，不可续跑。"
    if st and phase not in wf.ENDED:
        live = work_process.supervisor(name, dict(st, home=home))
        if live is not True:
            attention = True
            state = "中途断了" if live is False else "进程身份待核"
            tip = "先核对遗留进程、提交和交付回执，勿重复执行" if live is False else work_process.UNKNOWN
        elif phase in ("running", "gating") and at and time.time() - at >= STALE:
            state, attention = "一小时无新进展", True
            tip = "监督进程仍在，先核对原会话和检查日志"
    details = [f"发起工作区 · {home}" if home else "", f"目标 · {into}" if into else "",
               f"前置 · {prior}" if prior else "", f"任务目录 · {folder.parent}"]
    for field, label in (("branch", "任务分支"), ("base", "起点"), ("pushed", "已推提交"), ("pr", "PR"), ("night_pr", "值班 PR")):
        if st.get(field):
            details.append(f"{label} · {st[field]}")
    if said and said != summary:
        details.append("任务回报 · " + said)
    if questions:
        details.append("报告待决 · " + questions)
    if report.exists():
        details.append("报告 · " + str(report))
    if trial:
        details.append("本地目标演练不合入。交件时的快照只供回看，引用、回执与结果请另查「目标」。")
    elif st.get("night"):
        details.append("值班任务须先查 wf night status，核当班权限和在途执行者。")
    elif st and (state == "中途断了" or phase in ("stopped", "stuck", "need_human")):
        details.append(f"仅经授权、确认原执行者已停且核对签字后，在发起工作区用 wf start {name} 续这一条。")
    if lines:
        details.append("进度 · " + str(progress))
        details.extend(reversed(lines[-32:]))
    ask = phase == "need_human" and not trial and not st.get("night")
    if phase == "need_human" and st.get("night") and said.startswith(wf.night().OVER):  # Nothing in it is his to decide.
        phase, state, attention = "stopped", "已暂停", False
        summary = tip = "下次打开自动值守就接着做"
    if "stage" in st:
        ask, tip = False, "回原委托核对分工、候选和回执，不能作为普通任务重派。"
        details = [s for s in details if "wf start " not in s]
    if gone := dropped(st):
        phase, state, attention, ask = "dropped", "不做了", False, False
        tip = f"分支和文件都在，要接着做用 wf start {name}"
    return row("dev", name, name, "开发团队", state, summary, tip, at, attention=attention,
               closed=gone or phase == "merged", details=details, phase=phase, trial=trial, home=home,
               cycle=str(st.get("seq") or ""), evidence=clean(st.get("pr") or st.get("pushed") or
                   (str(report) if report.exists() else ""), 500),
               about=clean(about[1], 160) if about else "", answer=ask, ask=(questions or said).strip()[:1500] if ask else "",
               drop=not trial and not st.get("night") and "stage" not in st and phase in ("stopped", "stuck", "need_human"),
               workId="job:" + records.identity("", "local", name, "") if len(name) <= 96 else "",
               **({"staged": True} if "stage" in st else {}))


def handoff_row(request, key, item):
    import handoff
    handoff.check_history(key, item)
    handoff.check_round(item)
    phase, reply = item["phase"], item.get("reply") or {}
    status = handoff.PHASES[phase]
    tip = handoff.NEXT[phase]
    attention = phase in ("failed", "missing", "charging")
    if phase in ("taken", "offered") and item.get("until") and datetime.fromisoformat(item["until"]).timestamp() <= time.time():
        status, attention, tip = "委托已到期", True, "只查原进度，重新核权"
    if phase == "verified":
        # Report a historical reply only. Checking its applicability requires the original team command.
        status = "已交回，适用性待核"
        tip = "查当前版本和原回执，不据此放行"
    if phase in ("withdrawn", "taken"):
        tip += "。核对在途执行者"
    details = [f"第 {item['round']} 轮 · {request}/{key}", "范围 · " + item["scope"],
               "停止条件 · " + item["stop"], f"核原件 · wf team status {request}"]
    if item["task"]:
        details.append("开发任务 · " + item["task"] + " · " + item["version"]["head"])
    if reply:
        details.append("依据 · " + reply["evidence"])
    return row("team", f"{request}/{key}", item["goal"], item.get("by") or handoff.TEAMS[item["to"]],
               status, reply.get("result") or f"第 {item['round']} 轮 · {request}/{key}", tip,
               item.get("ended") or item.get("taken") or item["created"], details=details,
               evidence=clean(reply.get("evidence", ""), 500),
               attention=attention, closed=phase in ("verified", "withdrawn"), phase=phase, cycle=str(item["round"]))


def assistance(data, at, on):
    """Only accepted tickets in the current verified scope. Carry the original shift across handoffs."""
    for key, ticket in data.get("assistance", {}).items():
        item = data.get("queue", {}).get(key, {})
        origin = ticket.get("shift", "")
        if (not re.fullmatch(r"D[BY]-\d+", key) or not re.fullmatch("[0-9a-f]{16}", origin)
                or not ticket.get("rev") or not ticket.get("record") or item.get("record") != ticket["record"]):
            continue
        result = ticket.get("result")
        question = data.get("pending", {}).get(key, {}).get("question")
        taken = key in data.get("taken", {}) and not result
        changed = data.get("seen", {}).get(key) != ticket["rev"]
        attention = bool(question or changed or not on and not result)
        status = ("已接回" if taken else "原单已变" if changed else "等本人决定" if question else
                  "助理已交回" if result else "项目助理办理中" if on else "等下次值班")
        tip = question or ("请核对值班交件和原单版本" if changed else "请到值班记录核实本次交接")
        evidence = ticket.get("evidence") or ticket.get("basis") or ""
        cycle = sha256(json.dumps([origin, key, ticket["record"], ticket["rev"]]).encode()).hexdigest()
        yield row("night", origin + "/" + key, f'{key} · {item.get("title") or "值班交件"}', "项目助理", status,
                  result or ticket.get("basis") or status, tip, at, attention=attention, closed=bool(result or taken),
                  cycle=cycle, phase="reclaimed" if taken else "delivered" if result else "decision" if question else "doing",
                  ref=key, fingerprint=item.get("fingerprint", ""), home=data.get("home", ""), evidence=clean(evidence, 500),
                  details=[f"原接手班次 · {origin}", "值班原件 · wf night status", f"依据 · {evidence}"])


def shift_row(wf, data, at, receipts=None):
    shift = records.label(data["shift"])
    details = ["核原件 · wf night status --brief"]
    pending, uncertain = data.get("pending", {}), data.get("uncertain", {})
    for key, item in pending.items():
        details.append(f"{key} · 待本人决定 · {item['question']}")
    details.extend(f"{key} · 代接结果不明，不重复写表" for key in uncertain)
    details.extend(f"{key} · 本人已接回，核在途工作" for key in data.get("taken", {}))
    active_jobs = 0
    for key, ticket in data.get("assistance", {}).items():
        if data.get("queue", {}).get(key, {}).get("record") != ticket["record"]:
            continue
        result = "已交回，核实原件" if ticket.get("result") else "查在办委托，勿重派"
        active_jobs += int(not ticket.get("result") and key not in data.get("taken", {}))
        details.append(f"{key} · 助理 · {result}")
    on = wf.night().active(data)
    tickets = list(assistance(data, at, on))
    if receipts is not None:
        receipts.extend(tickets)
    # 有题没答是平常事，「自动值守」那行有数。只有结果不明、没读到表、断在半路才算要核对。
    alert = bool(uncertain or data.get("failed") or not on and not data.get("ended"))
    status = "值班期内" if on else "已交班" if data.get("ended") else "值班已断或到期"
    if data.get("failed"):
        status = "最近查表失败"
    details.append("上次成功查表 · " + (stamp(data["last_ok"]) if data.get("last_ok") else "未知"))
    return row("night", shift, "值班交接", "项目助理", status,
               f"待答 {len(pending)} · 结果待核 {len(uncertain)} · 助理在办 {active_jobs}",
               "", at,
               attention=alert, closed=not on and not alert, details=details, home=data.get("home", ""),
               receipts=[{k: t[k] for k in ("id", "ref", "title", "cycle", "fingerprint", "closed")} for t in tickets])


def inspection(directory, cycle=""):
    lock = records.regular(directory / "run.lock")
    busy = False
    if lock.exists():
        with lock.open("rb") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                busy = True
            # Migration takes this lock even in projects that have never run QA.
            if not busy and lock.stat().st_size == 0 and paths(directory) == [lock]:
                return
    runs = [p for p in paths(directory / "runs") if "-check" not in p.name and p.is_dir()]
    # The native names only contain month and day. A December run can precede a January run.
    if cycle:
        runs = [p for p in runs if p.name == cycle]
        if not runs:
            return
    last = max(map(task_docs.regular_path, runs), key=lambda p: p.stat().st_mtime, default=None)
    health = records.regular(directory / "health.json")
    issues = [key for key, value in json.loads(records.read(health)).items() if value] if health.exists() else []
    details = ["核原件 · python3 workflow/engine/tools/qa-inc.py status"]
    for folder in runs:
        if (folder / "cleanup.failed").exists():
            issues.append(f"{folder.name} 清理失败")
        if (folder / "pool-pending.json").exists():
            issues.append(f"{folder.name} 待核对写入")
    if last and not busy and not (last / "closed").exists():
        issues.append("最近一轮未见收尾记录")
    if issues:
        details.append("待核项目 · " + "、".join(issues))
    report = last and records.regular(last / "report.md")
    if last:
        details.append("最近轮目录 · " + str(last))
    has_report = bool(report and report.exists())
    status = "轮次锁占用中" if busy else "有异常" if issues else "已有报告" if has_report else "轮次待核"
    return row("qa", "latest", "增量质检", "测试团队", status, "最近轮次 · " + (last.name if last else "未发现"),
               "核对定时任务、游标和分项报告，勿重复开测", (report if has_report else last or directory).stat().st_mtime,
               attention=bool(issues or not busy and not has_report), details=details, cycle=last.name if last else "",
               evidence=str(report) if has_report else "",
               closed=bool(last and not busy and has_report and (last / "closed").exists()))


def test_round(path):
    data = json.loads(records.read(path))
    if (type(data.get("schema")) is not int or data["schema"] != 1 or data["id"] != path.stem
            or not re.fullmatch(r"T\d{8}-[0-9a-f]{12}", data["id"])):
        raise ValueError("轮次索引异常")
    if (data["phase"] not in ("已收尾", "执行中") or type(data["issues"]) is not bool
            or type(data.get("sync_pending", False)) is not bool
            or not isinstance(data["counts"], str) or not data["at"] or not data["folder"]):
        raise ValueError("轮次索引异常")
    closed = data["phase"] == "已收尾"
    phase = "回写待核实" if data.get("sync_pending") else data["phase"]
    title = " · ".join(filter(None, (data.get("kind"), data.get("refs"), data["id"])))
    tip = "按原目录和构建核对报告与回执，收尾不代表验收通过" if closed else "查原轮未测项，核对版本后在同一轮接续"
    if data.get("sync_pending"):
        tip = "先查原表、原轮报告和回执。结果不明，勿重复写表"
    return row("test", data["id"], title, "测试负责人", phase, data["counts"], tip,
               data["at"], closed=closed, attention=bool(data["issues"] or data.get("sync_pending")),
               evidence=clean(data["folder"], 500),
               details=["上次登记目录 · " + data["folder"], "用 test_runs.py show 和 pending 查原件，不凭索引签收。"])


def approval(path, expected=None):
    rows = json.loads(records.read(path, 8_000_000))
    if not isinstance(rows, list):
        raise ValueError("审批历史异常")
    if not rows or expected is None and not rows[-1].get("sending"):
        return
    def cycle(entry):
        request = entry.get("sending") or entry.get("sent") or entry.get("rejected") or {}
        # GitHub's receipt replaces the send time. The provider's marker and
        # the actual reviewed head, not the time or just the PR number, survive.
        key = [entry["item"]["head"], request.get("marker") or request.get("at"), request.get("action")]
        return sha256(json.dumps(key).encode()).hexdigest()

    current = next((entry for entry in reversed(rows) if cycle(entry) == expected), None) if expected else rows[-1]
    if not current:
        return
    number = current["item"]["number"]
    if str(number) != path.stem or not path.stem.isdecimal():
        raise ValueError("审批编号不符")
    identifier = f"{path.parent.name}/{path.stem}"
    head = current["item"]["head"]
    if expected is not None and not current.get("sending"):
        sent = current.get("sent")
        if sent and sent.get("id") and sent.get("url", "").startswith("https://") and sent.get("marker"):
            return row("pr", identifier, f"PR #{number}", "审批人", "审批已有回执",
                       "已核实审批记录 · " + sent["action"], "请核对原提交与审批意见", sent["at"],
                       closed=True, phase="delivered", cycle=cycle(current), evidence=clean(sent["url"], 500),
                       details=["原提交 · " + head, "审批回执 · " + sent["url"]])
        if failed := current.get("rejected"):
            return row("pr", identifier, f"PR #{number}", "审批人", "原提交未发出", "审批人已记录拒绝",
                       "请回原审批记录核实", failed["at"], closed=True, phase="refused", cycle=cycle(current))
        return
    if not current["sending"]["at"]:
        raise ValueError("审批时间缺失")
    return row("pr", identifier, f"PR #{number}", "审批人", "提交结果待核",
               "未收到审批回执", "先核对原仓、账号与提交，然后查回执，勿重复审批", current["sending"]["at"],
               attention=True, cycle=cycle(current), details=["原提交 · " + head, f"核对后用 approver.py reconcile {number}"])


def followup(wf):
    """同一份原记录。进展摘要可复制，目标原话、原件、问答和内部稿只能在原检出单独打开。"""
    if (not (wf.STATE / "goals").exists() or wf.ROOT.parent == wf.WT.resolve()
            or os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT")):
        return
    from goal_store import Store
    store = Store(wf)
    g = store.read()
    if not g or not store.local(g):
        return
    if g.get("runtime_id") and g["runtime_id"] != wf.RUNTIME_ID and g["phase"] != "closed":
        # 列表按项目当前版本汇总。职责卡、授权和回执只在原运行包里核对。
        return row("goal", g["id"], "持续职责", g["responsibility"]["name"], "沿用开工版本",
                   "项目已切换版本，原跟进记录仍在。", "打开跟进核对原件和进度",
                   store.path.stat().st_mtime, phase=g["phase"], attention=True)
    status = store.public(g)
    phase, role = status["phase"], status.get("responsibility")
    labels = {"ready": "待核对", "working": "核验中", "waiting": "等待新证据", "paused": "已暂停",
              "exhausted": "已到上限", "blocked": "需核对", "uncertain": "回执待核对", "stopped": "已停止",
              "met": "已达标", "stale": "历史结论", "closed": "已结束"}
    if phase == "exhausted" and time.time() >= g["until"]:
        labels[phase] = "已到期"
    pending = len(status["pending"]) if status["current"] else 0
    title = "持续职责" if role else "项目目标"
    text = f'{len(status["history"])}/{g["budget"]} 轮 · {status["calls"]} 个请求'
    if pending:
        text += f" · {pending} 项待答"
    if phase in ("waiting", "working", "ready", "paused"):
        text += " · " + datetime.fromtimestamp(g["until"]).strftime("%m-%d %H:%M 到期")
    tip = "查看原件和复核结果"
    if phase == "uncertain":
        tip = "先查原请求回执，勿重复派工"
    elif phase == "waiting":
        tip = "有新证据时继续核对" if status["running"] else "核对原授权后继续"
    return row("goal", g["id"], title, role["name"] if role else "本机", labels[phase], text, tip,
               store.path.stat().st_mtime, phase=phase, closed=phase == "closed",
               attention=bool(pending) or phase in ("blocked", "uncertain", "paused", "stale") or
               phase in ("ready", "working") and not status["running"],
               details=["在发起检出用 wf goal status 核对同一编号。只在原授权内暂停、接续或结束。"])


def paths(directory):
    folder = task_docs.regular_path(directory)
    return sorted(folder.iterdir()) if folder.exists() else []


def collect(wf, *, with_duty=False, cycles=None, kinds=None):
    # A background observer only reads the providers it is actually waiting
    # for. Interactive lists and first-time linking still see the whole desk.
    if kinds is None:
        kinds = TYPES
    cycles = cycles or {}
    rows, warnings = [], []
    def add(label, fn, *args):
        try:
            if result := fn(*args):
                rows.append(result)
        except (*records.ERRORS, argparse.ArgumentTypeError, IndexError):
            warnings.append(f"{clean(label, 96)} · 原件异常或版本不支持，请先核实，勿重复执行。")

    def jobs():
        for path in paths(wf.STATE / ".work"):
            if path.suffix == ".json":
                add(path.stem, read_job, path.stem)

    def read_job(key):
        data = records.load(wf.STATE, key)
        if pointer := data.get("flowRef"):
            import work_store
            if work_store.claims(wf.STATE).get(key) == pointer:
                return None
            warnings.append(f"请核对旧版指引 {pointer}，勿重复交办。")
        return job(data, wf)

    def queue():
        path = records.regular(wf.SHARED / "queue.md")
        if path.exists():
            for line in records.read(path).splitlines():
                if match := task_docs.ROW.fullmatch(line):
                    if match[1] in scheduled:
                        warnings.append(f"任务 {clean(match[1])} 在队列中重复，请核对。")
                    scheduled.add(match)
            for name in scheduled:
                if not (wf.STATE / name / "state.json").exists():
                    add(name, development, wf, name, {}, scheduled[name], path.stat().st_mtime, name in scheduled.trials)

    def tasks():
        for directory in paths(wf.STATE):
            path = directory / "state.json"
            if path.exists() or path.is_symlink():
                add(directory.name, lambda: development(wf, directory.name, json.loads(records.read(path)),
                                                        scheduled.get(directory.name), path.stat().st_mtime,
                                                        directory.name in scheduled.trials))

    def teams():
        for path in paths(wf.SHARED / ".handoffs"):
            if path.suffix == ".json":
                add(path.stem, items, path)

    def items(path):
        import handoff
        records.regular(path)
        for key, item in handoff.read_items(wf, path.stem).items():
            add(f"{path.stem}/{key}", handoff_row, path.stem, key, item)

    def others():
        for path in paths(wf.STATE / ".work-tests"):
            if path.suffix == ".json":
                add(path.stem, test_round, path)

    def approvals():
        for directory in paths(wf.STATE / ".approver"):
            if directory.is_dir():
                for path in paths(directory):
                    if path.suffix == ".json":
                        add(f"审批 {path.stem}", approval, path, cycles.get(f"pr:{directory.name}/{path.stem}"))

    scheduled = task_docs.Queue()
    if "dev" in kinds:
        add("开发队列", queue)
        add("开发任务", tasks)
    if "job" in kinds:
        add("本机委托", jobs)
    if "goal" in kinds:
        add("本机跟进", followup, wf)
    if "team" in kinds:
        add("跨队交接", teams)
    shift = wf.STATE / ".nightwatch" / "shift.json"
    if "night" in kinds and shift.exists():
        add("值班", lambda: shift_row(wf, json.loads(records.read(shift, 16_000_000)), shift.stat().st_mtime,
                                     rows if with_duty else None))

    def archived_shift(name):
        # A completed shift can rotate before the next poll. The archive is
        # authoritative only for the whole shift, never for a carried ticket.
        archive = shift.with_name(name + ".json")
        if archive.exists():
            data = json.loads(records.read(archive, 16_000_000))
            if data.get("shift") == name and data.get("ended"):
                return shift_row(wf, data, archive.stat().st_mtime)

    for key in cycles:
        if re.fullmatch("night:[0-9a-f]{16}", key) and not any(r["id"] == key for r in rows):
            add("已交班", archived_shift, key[6:])
    qa = wf.STATE / "qa-inc"
    if "qa" in kinds and qa.is_dir():
        add("增量质检", lambda: inspection(qa, cycles.get("qa:latest", "")))
    if "test" in kinds:
        add("测试轮次", others)
    if "pr" in kinds:
        add("审批", approvals)
    if any("stage" in row for row in rows):
        import stage_view
        stage_view.connect(rows)
    rows.sort(key=lambda r: (not r["attention"], r["closed"], -datetime.fromisoformat(r["updated"]).timestamp(), r["id"]))
    return rows, warnings
