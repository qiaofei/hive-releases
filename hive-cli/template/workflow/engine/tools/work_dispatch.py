"""The workbench calls this copy from its own package, including for old checkouts."""
import contextlib
import hashlib
import json
import re
import secrets
import time

import autonomy
import night_level
import task_docs
import work_records as records
import work_sources
from wf_files import goal_text, section


def same(number, rid, key, entry):
    return key == number or rid == entry.get("record")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def duty(wf, number, rid, checks, advice):
    path = records.regular(wf.STATE / ".nightwatch" / "shift.json")
    if not path.exists():
        return set()
    shift = json.loads(records.read(path, 16_000_000))
    night = wf.night()
    on = night.active(shift)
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
    # A reservation precedes the first delivery scan. The original ticket can be
    # temporarily missing even after a later shift has inherited that claim.
    return {records.label(name) for name, ticket in night.Watch(wf).retained(shift).items()
            if same(number, rid, ticket["key"], ticket)}


def drafts(wf, key, reference, known):
    """Task folders with a PRD for this original that nobody has started. Yields the name and which open commission wrote it."""
    others = []
    for path in sorted((wf.STATE / ".work").glob("desk-*.json")):
        with contextlib.suppress(*records.ERRORS):  # A damaged one blocks its own original only.
            if (job := records.active(wf.STATE, path.stem)) and path.stem != key and job["source"]:
                others.append(job["source"].rpartition(" ")[2])
    for path in sorted(wf.SHARED.glob("*/prd.md")):
        if path.parent.name in known or path.stat().st_mtime < time.time() - work_sources.RECENT:
            continue
        text = ""
        with contextlib.suppress(*records.ERRORS):
            text = records.read(path)
        text = text.replace(section(text, "不做什么") or "\0", "")
        if reference.search(text) and not goal_text(text):
            yield path.parent.name, next((ref for ref in others if re.search(re.escape(ref) + r"(?!\d)", text)), "")


def existing(wf, data, number, rid, checks, advice, reserved, key=""):
    """Read native development claims under start.lock. Even stopped tasks keep their work."""
    # The plugin before this one left its own ticket here. None of those is still being worked on.
    linked = re.sub(r"\bHive [0-9a-f]{16}\b(?: · [^,，、\n]*)?", "", data.get("linked", "")).strip(" ,，、")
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
    for name in sorted(jobs | reserved):
        try:
            path = records.regular(wf.STATE / name / "state.json")
            state = json.loads(records.read(path)) if path.exists() else {}
            ticket = state.get("night") or state.get("night_history")
            match = ticket and same(number, rid, ticket["key"], ticket)
        except records.ERRORS as error:
            raise ValueError(f"无法核对 {name}/state.json，请先检查原件，勿重复交办。") from error
        if name in reserved and not match:
            raise ValueError(f"值守已委托 {name}，本机缺少对应的任务凭据。请核对原班次和交件，不重复交办。")
        if name in names:
            found.add(name)
        if match or name in names:
            if work_sources.dropped(state):
                past.append(name)
                continue
            if state.get("phase") != "merged":
                raise ValueError(f"这条已经有任务了，到「进行中」看 {name}，在那里接着办。")
            done.append(name)
            continue
        # Mentions include dependencies and explicit exclusions. They cannot
        # establish ownership like a linked short name or an actual duty ticket.
        path = records.regular(wf.SHARED / name / "prd.md")
        prd = records.read(path) if path.exists() else ""
        if name in listed or reference.search(prd):
            if state.get("phase") == "merged" or work_sources.dropped(state):
                past.append(name)
            else:
                mentions.append((name, state.get("phase"), listed.get(name), fingerprint(prd)))
    if past:
        advice.append("已交出或作废的 " + "、".join(past[:3]) + " 提过该编号，核实关联，勿重复开发。")
    if mentions:
        refs = "、".join(item[0] for item in mentions[:3])
        if len(mentions) > 3:
            refs += f" 等 {len(mentions)} 项"
        checks.append((f"没做完的任务 {refs} 也写到这条，先看是不是同一件事。", fingerprint(mentions)))
    for name, ref in drafts(wf, key, reference, jobs | reserved) if key else ():  # Only when a person books it.
        if ref:
            checks.append((f"{ref} 的会话已经把这条写进 PRD，在等你说开跑。", fingerprint([name, ref])))
        else:
            advice.append(f"任务 {name} 的 PRD 写过这条，还没开跑，先看它，别重写。")
    if data["action"] not in ("develop", "fix"):
        return
    if done and data.get("state") not in ("验收未过", "重开"):
        raise ValueError(f"关联任务 {done[0]} 已交出，先查原交付和验收，不重复开发。")
    if linked and (not found or names - found):  # It may be running on another computer of theirs.
        checks.append(("原单记着有任务在做，这台电脑上没找到，可能在别处做。", fingerprint(linked)))


def offers(wf, shift):
    """Candidates are not claims. Every field will be checked again at the handover."""
    night = wf.night()
    grant = night_level.profile(wf.STATE)
    if (not night.active(shift) or shift.get("mode") != "autonomous" or shift.get("failed")
            or shift.get("home") != str(wf.ROOT) or not grant["scope"] or grant["broken"]
            or shift.get("authorization") != grant["revision"] or shift["scope"]["readonly"]
            or not shift.get("policy", {}).get("auto")):
        return
    for key, row in shift["queue"].items():
        category = row.get("category")
        if (row["action"] != "enqueue" or category not in grant["scope"] or row.get("desk")
                or night.choices.barrier(shift, key, row["record"]) or key in shift["uncertain"]
                or any(t["record"] == row["record"] for t in shift.get("assistance", {}).values())):
            continue
        yield dict(shift=shift["shift"], key=key, record=row["record"], category=category,
                   source=row["source"], version=row["fingerprint"], rev=shift["seen"][key],
                   authorization=grant["revision"])


def queue(wf):
    import work_store
    shift = wf.night().read(wf.STATE / ".nightwatch" / "shift.json")
    if not wf.night().active(shift) or shift.get("home") != str(wf.ROOT):
        return dict(active=False, candidates=[])
    candidates = list(offers(wf, shift))
    if candidates:
        with work_store.connect(wf.STATE) as db:
            if db:
                work_store.check(db, work_store.identity(wf))
                candidates = [c for c in candidates if not db.execute(
                    "SELECT 1 FROM work WHERE source=? LIMIT 1", (c["source"],)).fetchone()]
    return dict(active=True, candidates=candidates[:8])


def verify_offer(wf, data, *, fresh=False):
    offer = data["flow"]["automatic"]
    night = wf.night()
    shift = night.read(wf.STATE / ".nightwatch" / "shift.json")
    if (offer not in offers(wf, shift) or data.get("rid") != offer["record"]
            or data["version"] != offer["version"] or data.get("mode") != "work"
            or data["flow"]["authorization"] != offer["authorization"]
            or data.get("review") or data["action"] != "handle"):
        raise ValueError("值守范围、原单或本人决定已变化，暂停接单。")
    night.require_home(wf, shift)
    if fresh:
        # Read the board, version, account and ownership without holding a dispatch lock.
        item = night.check_item(wf, shift, offer["key"], offer["rev"], "enqueue")
        if (item["work_key"] != offer["source"] or item.get("category") != offer["category"]
                or night.board.digest([item["row"]])[:20] != offer["version"]):
            raise ValueError("原件归属或接单条件变化，等待下次巡查。")
    return offer


def needs_project(wf, data):
    if data.get("op") == "reserve" and "automatic" in data.get("flow", {}):
        return True
    if (data.get("op") == "reserve" and data.get("action") == "develop"
            and night_level.load(wf.STATE).get("project")):
        autonomy.operator(wf)
        return True
    return False


def reserve(wf, data, *, project=False):
    action, table, ref = data["action"], data["table"], data["ref"]
    rid = data.get("rid", "")
    key = records.identity(data.get("base"), table, ref, rid)
    row_key = records.row_identity(data.get("base"), table, rid)
    owner, verb = records.ACTIONS[action]
    local = table == "local"
    source = ("本机开发" if local else table) + " " + records.text(ref, 96)
    number = "bug:" + ref.removeprefix("#") if table == "Bug与优化" else ref
    automatic = "automatic" in data.get("flow", {})
    if automatic:
        if not project:
            raise ValueError("请在原项目核对值守授权。")
        verify_offer(wf, data, fresh=True)
        project = False
    if project:
        # Use the same reader as chat and CLI for the real row, its prerequisites
        # and the local profile. No remote work while holding dispatch locks.
        import commission
        if (action != "develop" or table != "版本" or data.get("state") != "已确认"
                or data.get("supports_project") is not True or not re.fullmatch(r"NO\.\d+", ref)):
            raise ValueError("需当前引擎和本人已确认的本版原需求。请先查原件，不自动开工。")
        contract = commission.source.current(wf, ref)
        item = contract["source"]
        if (item["rid"] != rid or item["fingerprint"] != data.get("version")
                or item["key"] != key or item["row"] != row_key):
            raise ValueError("原件、来源或修订有变，请刷新后再交办。")
    with records.lock(wf.STATE / "start.lock"), records.lock(wf.STATE / "nightwatch.lock"):
        if "flow" in data and data["flow"].get("op") == "refresh-source":
            import work_flow
            return work_flow.operate(wf, data["flow"], source=dict(
                sourceKey=key, workRow=row_key, source=dict(ref=ref, table=table, version=data["version"],
                    title=data.get("title", ""), mode=data.get("mode", "follow"), advice="已核对新原单，沿用本次交办范围。")))
        if claim := records.Desk(wf.STATE).claim(key, row_key):
            raise ValueError(f"已有委托 job:{claim['key']}，请查「进行中」，勿重复交办。")
        checks, advice = [], []
        grant, decision = None, None
        setting = night_level.load(wf.STATE)
        if project:
            commission.source.recheck(wf, contract)
            decision = commission.assess(wf, contract, entry="desk")
            if not decision["run"]:
                raise ValueError(decision["reason"])
            grant = contract["policy"]
            owner = "助理"
        elif action == "develop" and (setting.get("project") or setting.get("broken")):
            raise ValueError("原项目授权已变或记录不全，请先核对，不自动开工。")
        if local:
            state = json.loads(records.read(wf.STATE / records.label(ref) / "state.json"))
            if "commission" in state or "stage" in state:
                raise ValueError("自主交付请查原工作交接单，不重复交办。")
            if work_sources.is_trial(wf, ref, state):
                raise ValueError("本地目标演练不能从工作台另行交办，请回「目标」核对原请求和候选。")
            if state.get("phase") == "merged" or state.get("night") and state["phase"] not in wf.ENDED:
                raise ValueError("任务已交出或仍在值守，先核对原执行者与在途结果。")
        else:
            reserved = duty(wf, number, rid, checks, advice)
            existing(wf, data, number, rid, checks, advice, reserved, key)
            if checks:
                review = fingerprint([key, data.get("version"), action, checks])
                if data.get("review") != review:
                    return dict(review=review, warning="".join(message for message, _ in checks))
                advice.append("本人已核对可能重叠的工作，先查现有结果，勿重复执行。")
        if "flow" in data:
            import work_flow
            if local or project or action != "handle" or data["flow"].get("op") != "create":
                raise ValueError("仅可从当前飞书原件交办本机跟进。")
            extra = {}
            if automatic:
                offer = verify_offer(wf, data)
                if checks or advice or offer["source"] != key or offer["key"] != number or reserved:
                    raise ValueError("存在先前交办或值守记录，需手动核对。")
                goal = {"bug": "核实复现与原行为，只做本版局部可逆修复，交本机候选和回归结果。",
                        "todo": "按原单的期望交付整理本机成果，附依据与待确认部分。",
                        "question": "核实后起草给我的提问的回复，只交草稿，不发送、不置已读。"}[offer["category"]]
                data["flow"]["spec"] = dict(goal=f"{ref} {data['title']} · {goal}", responsible="assistant",
                                            boundaries="只交本机结果，不对外发送、写表、签收、推送或发布。")
                if offer["category"] == "bug":
                    data["flow"]["spec"]["template"] = "fix"
                extra["automatic"] = offer
            return work_flow.operate(wf, data["flow"], source=dict(
                **extra, sourceKey=key, workRow=row_key, compatibility=data.get("compatibility") is True,
                source=dict(ref=ref, table=table, version=data["version"],
                                                          title=data.get("title", ""), mode=data.get("mode", "follow"),
                                                          advice="".join(advice))))
        return dict(booking=records.begin(wf, key, f"{verb} · {source}", owner, "等岗位核对原单并接手",
                                          action=action, source=source, version=data.get("version", ""), row_key=row_key,
                                          project=grant, number=ref, record=rid), advice="".join(advice), project=bool(decision))


def drop(wf, name):
    path = records.regular(wf.STATE / name / "state.json")
    with records.lock(wf.STATE / "start.lock"):
        state = json.loads(records.read(path))
        if state.get("phase") not in ("stopped", "stuck", "need_human") or any(
                state.get(k) for k in ("commission", "work_candidate", "night", "goal_local", "goal_candidate", "stage")):
            raise ValueError("这条任务又动了，刷新后再看。")
        state["dropped"] = state.get("total", {}).get("restarts", 0)
        task_docs.replace_bytes(path, json.dumps(state, ensure_ascii=False, indent=1).encode())
    return {}


def handle(wf, data, *, project=False):
    if data["op"] == "reserve":
        return reserve(wf, data, project=project)
    if data["op"] == "drop":
        return drop(wf, records.label(data["key"]))
    if data["op"] == "unknown-chat":
        # No trustworthy source, so keep only an uncertainty marker. No content or deduplication.
        key = "desk-chat-" + secrets.token_hex(8)
        booking = records.begin(wf, key, "从面板开的会话 · 没确认开成", "Hive", "核对 Orca 会话，勿重复交办",
                                action="chat", source="自由交办")
        return records.receipt(wf.STATE, key, booking["rev"], "unknown", data.get("locator"))
    key = records.label(data["key"])
    if data["op"] == "receipt":
        return records.receipt(wf.STATE, key, data["rev"], data["status"], data.get("locator"),
                               checked=data.get("checked") is True)
    if data["op"] == "resumed":
        return records.resumed(wf.STATE, key, data["rev"], data.get("terminal"))
    if data["op"] == "check":
        with records.lock(wf.STATE / "start.lock"), records.lock(wf.STATE / "nightwatch.lock"):
            setting = night_level.load(wf.STATE)
            entry = records.load(wf.STATE, key) or {}
            grant = None
            if entry.get("action") == "develop" and (setting.get("project") or setting.get("broken")):
                grant = autonomy.enrolled(wf, setting)
                if not autonomy.options(dict(level=setting["level"], kind="confirmed", entry="desk", enrolled=True))["run"]:
                    raise ValueError("项目等级已改变，已停止发起。")
                import commission
                item = dict(key=key, row=entry["row_key"], ref=entry["number"], rid=entry["record"])
                commission.registry(wf, item)
                commission.source.local_check(wf, item, full=True)
            return records.launching(wf.STATE, key, data["rev"], project=grant)
    raise ValueError("工作操作不支持")
