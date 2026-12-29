"""The workbench calls this copy from its own package, including for old checkouts."""
import hashlib
import json
import re
import secrets

import task_docs
import work_records as records


def same(number, rid, key, entry):
    return key == number or rid == entry.get("record")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def duty(wf, number, rid, checks, advice):
    path = records.regular(wf.STATE / ".nightwatch" / "shift.json")
    if not path.exists():
        return
    shift = json.loads(records.read(path, 16_000_000))
    on = wf.night().active(shift)
    taken = any(same(number, rid, k, v) and v.get("record") == rid for k, v in shift.get("taken", {}).items())
    for key, item in shift.get("uncertain", {}).items():
        if same(number, rid, key, item):
            raise ValueError(f"{key} 值守中代接结果待核实，先核对原班次。")
    for key, item in shift.get("pending", {}).items():
        if same(number, rid, key, item):
            if on and not taken:
                raise ValueError(f"{key} 值守中正在等本人决定，先在当班会话答复或接回。")
            advice.append(f"{key} 有值班遗留待答，请先查 wf night status 和本人决定，不替本人决定。")
    for entry in shift.get("journal", []):
        if (entry.get("action") == "reply" and entry.get("result") == "在途，结果不明勿重发"
                and same(number, rid, entry["key"], shift.get("queue", {}).get(entry["key"], {}))):
            raise ValueError("值守回复结果未核实，先查原表，不要重复发送。")
    for key, ticket in shift.get("assistance", {}).items():
        if not same(number, rid, key, ticket):
            continue
        if ticket.get("result"):
            advice.append("先查 wf night status 里的助理成果，沿用已有结果。")
        elif not taken:
            if on:
                raise ValueError("助理已在值守中接手。请在值班会话里补充要求，或先核实结果并接回这一项。")
            checks.append((f"上班助理曾接手 {key}，先核实已停和在途结果。", fingerprint(ticket)))
    # Tests and sign-off are performed directly in the shift. There is no
    # development ticket proving whether they have already begun.
    if on and not taken:
        for key, item in shift.get("queue", {}).items():
            step = {"test": "测试", "signoff": "验收"}.get(item.get("action"))
            if step and same(number, rid, key, item):
                token = fingerprint([shift["shift"], key, item, shift["seen"].get(key)])
                checks.append((f"值守已列出 {key} 的{step}，先在值班会话确认已停或尚未开工、不会重复办理。", token))


def existing(wf, data, number, rid, checks, advice):
    """Read native development claims under start.lock. Even stopped tasks keep their work."""
    linked = data.get("linked", "").strip()
    from night_level import tasks
    names = set(tasks({"任务": linked}))
    tag = r"bug\s*[:：#]?\s*" + re.escape(number[4:]) if number.startswith("bug:") else re.escape(number)
    reference = re.compile(r"(?<![a-z0-9])" + tag + r"(?![a-z0-9])", re.I)
    queue = records.regular(wf.SHARED / "queue.md")
    jobs, listed = set(), {}
    if queue.exists():
        for line in records.read(queue).splitlines():
            if row := task_docs.ROW.fullmatch(line):
                jobs.add(row[1])
                # A queue entry can precede its PRD. Ignore the generated status
                # and delivery links, which may mention a different task.
                if any(reference.search(field) for field in task_docs.row_fields(row)):
                    listed[row[1]] = fingerprint(task_docs.row_fields(row))
    jobs.update(p.name for p in wf.STATE.iterdir() if records.NAME.fullmatch(p.name) and (p / "state.json").exists())
    found, done, mentions, past = set(), [], [], []
    for name in sorted(jobs):
        try:
            path = records.regular(wf.STATE / name / "state.json")
            state = json.loads(records.read(path)) if path.exists() else {}
            ticket = state.get("night") or state.get("night_history")
            match = ticket and same(number, rid, ticket["key"], ticket)
        except records.ERRORS as error:
            raise ValueError(f"无法核对 {name}/state.json，请先检查原件，勿重复交办。") from error
        if name in names:
            found.add(name)
        if match or name in names:
            if state.get("phase") != "merged":
                raise ValueError(f"已有关联任务 {name}，含排队、等人或暂停的任务。请先查 dev:{name}，沿原任务处理。")
            done.append(name)
            continue
        # Mentions include dependencies and explicit exclusions. They cannot
        # establish ownership like a linked short name or an actual duty ticket.
        path = records.regular(wf.SHARED / name / "prd.md")
        prd = records.read(path) if path.exists() else ""
        if name in listed or reference.search(prd):
            if state.get("phase") == "merged":
                past.append(name)
            else:
                mentions.append((name, state.get("phase"), listed.get(name), fingerprint(prd)))
    if past:
        advice.append("已交出的 " + "、".join(past[:3]) + " 提过该编号，核实关联，勿重复开发。")
    if mentions:
        refs = "、".join("dev:" + item[0] for item in mentions[:3])
        if len(mentions) > 3:
            refs += f" 等 {len(mentions)} 项"
        checks.append((f"未结任务 {refs} 的队列或 PRD 提到该编号。请先核实为不同工作。", fingerprint(mentions)))
    if data["action"] not in ("develop", "fix"):
        return
    if linked and (not found or names - found) and not data.get("checked"):
        raise ValueError("原单写有任务，本机未查全，可能在别处办理。请确认原执行者和结果后再交办。")
    if done:
        if data.get("state") not in ("验收未过", "重开"):
            raise ValueError(f"关联任务 {done[0]} 已交出，先查原交付和验收，不重复开发。")
        if not data.get("checked"):
            raise ValueError("已有任务交出，请核对原交付和在途工作，确认需新一轮后再交办。")


def reserve(wf, data):
    action, table, ref = data["action"], data["table"], data["ref"]
    rid = data.get("rid", "")
    key = records.identity(data.get("base"), table, ref, rid)
    owner, verb = records.ACTIONS[action]
    local = table == "local"
    source = ("本机开发" if local else table) + " " + records.text(ref, 96)
    number = "bug:" + ref.removeprefix("#") if table == "Bug与优化" else ref
    with records.lock(wf.STATE / "start.lock"), records.lock(wf.STATE / "nightwatch.lock"):
        if records.active(wf.STATE, key):
            raise ValueError(f"已有委托 job:{key}，请查「进行中」，勿重复交办。")
        checks, advice = [], []
        if local:
            state = json.loads(records.read(wf.STATE / records.label(ref) / "state.json"))
            if state.get("phase") == "merged" or state.get("night") and state["phase"] not in wf.ENDED:
                raise ValueError("任务已交出或仍在值守，先核对原执行者与在途结果。")
        else:
            duty(wf, number, rid, checks, advice)
            existing(wf, data, number, rid, checks, advice)
            if checks:
                review = fingerprint([key, data.get("version"), action, checks])
                if data.get("review") != review:
                    return dict(review=review, warning="".join(message for message, _ in checks))
                advice.append("本人已核对可能重叠的工作，先查现有结果，勿重复执行。")
        return dict(booking=records.begin(wf, key, f"{verb} · {source}", owner, "等岗位核对原单并接手",
                                          action=action, source=source, version=data.get("version", "")),
                    advice="".join(advice))


def handle(wf, data):
    if data["op"] == "reserve":
        return reserve(wf, data)
    if data["op"] == "unknown-chat":
        # No trustworthy source, so keep only an uncertainty marker. No content or deduplication.
        key = "desk-chat-" + secrets.token_hex(8)
        booking = records.begin(wf, key, "自由交办 · 无原单，不能防重", "Hive", "核对 Orca 会话，勿重复交办",
                                action="chat", source="自由交办")
        return records.receipt(wf.STATE, key, booking["rev"], "unknown", data.get("locator"))
    key = records.label(data["key"])
    if data["op"] == "receipt":
        return records.receipt(wf.STATE, key, data["rev"], data["status"], data.get("locator"),
                               checked=data.get("checked") is True)
    if data["op"] == "resumed":
        return records.resumed(wf.STATE, key, data["rev"], data.get("terminal"))
    if data["op"] == "check":
        return records.launching(wf.STATE, key, data["rev"])
    raise ValueError("工作操作不支持")
