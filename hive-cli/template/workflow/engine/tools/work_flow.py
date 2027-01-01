"""One Work, one sequence of handovers. The worker owns all external effects."""
from datetime import date, datetime, timezone
import json
import os
import re
import sys

import night_level
import work_records as records
import work_store as store
import work_links as links
import work_templates as templates
from work_plan import (LABELS, LIVE, MAX_CALLS, PHASES, decision, delivery, find, next_steps, path,
                       require, role, step, string, strings)
from work_store import append, now, token

HUMAN = {"answer", "approve", "pause", "resume", "cancel", "accept-result", "rework", "reconcile",
         "material", "start", "revise", "lower", "edit", "archive-source"}
RECEIPTS = {"launched", "declined", "uncertain", "accept", "progress", "reply", "tool-result"}


def due_date(value):
    text = string(value, 10, label="截止日期")
    try:
        require(date.fromisoformat(text).isoformat() == text, "请核对截止日期。")
    except ValueError:
        require(False, "请核对截止日期。")
    return text


def ready_goal(goal):
    require(not re.fullmatch(r"(?:待定|待补充|稍后补充|tbd|[?？]+)[。.!！ ]*", goal, re.I),
            "目标还没定，请先写清要交回的结果，或保存草稿。")


def local_original(data):
    """Take a private original as a fixed, explicit input. It has no remote actions or authority."""
    raw = data["personal"]
    require(isinstance(raw, dict) and type(raw.get("key")) is str and re.fullmatch("local:[0-9a-f]{32}", raw["key"])
            and isinstance(raw.get("fingerprint"), str) and re.fullmatch("[0-9a-f]{32}", raw["fingerprint"])
            and raw.get("kind") in ("待办", "Bug", "需求", "想法", "调研", "沟通"), "请重新选择本机事项。")
    key = raw["key"]
    return dict(key=key, ref="本机-" + key[6:14].upper(), kind=raw["kind"], fingerprint=raw["fingerprint"],
                title=string(raw.get("title"), 90), body=string(raw.get("body"), 1600),
                context=string(raw.get("context", ""), 1000, optional=True),
                state=string(raw.get("state"), 24), level=string(raw.get("level", ""), 12, optional=True),
                due=due_date(raw["due"]) if raw.get("due") else "")


def new(wf, data, roles, source=None):
    spec = data["spec"]
    require(isinstance(spec, dict), "请填写委托")
    grant = night_level.profile(wf.STATE)
    level = spec.get("level", grant["level"])
    require(type(level) is int and 1 <= level <= grant["level"], "新 Work 不能超出当前助理授权，请重新核对。")
    require(data.get("authorization", grant["revision"]) == grant["revision"], "助理授权已变化，请重新核对后交办。")
    goal = string(spec.get("goal"), 1600, label="委托目标")
    if spec.get("draft") is not True:
        ready_goal(goal)
    owner = role(spec.get("responsible", "assistant"), roles)
    work = dict(id="W-" + token()[:12], goal=goal, responsible=owner, level=level, authorization=grant["revision"], created=now(),
                home=str(wf.ROOT), revision=0, client=data["client"], steps=[], _events=[],
                doneWhen=string(spec.get("doneWhen", ""), 600, optional=True),
                boundaries=string(spec.get("boundaries", ""), 600, optional=True),
                materials=strings(spec.get("materials", []), 16, 500), calls=0,
                draft=spec.get("draft") is True, acceptance=spec.get("acceptance", grant["acceptance"]) is not False,
                requireArtifact=spec.get("requireArtifact") is True,
                **(source or {}))
    if "personal" in data:
        require(not source and not data.get("booking") and not work["draft"], "请只关联一个原件。")
        original = local_original(data)
        work.update(personal=original, workRow=original["key"])
    if spec.get("due"):
        work["due"] = due_date(spec["due"])
    plan = spec.get("steps", [])
    require(isinstance(plan, list), "请核对步骤")
    require(len(plan) <= 16, "单次最多 16 步")
    plan = templates.prepare(wf, work, spec, roles, plan)
    work["simple"] = not plan
    if not plan and level == 2:
        plan = [dict(target=owner, goal="只查证并提出可确认的执行方案，列出岗位、步骤、交件和提前要问的问题")]
        work["planning"] = True
    next_steps(work, plan or [{}], roles, questions=spec.get("decisions"))
    if "personal" in work:
        require(not links.steps(work), "接续已有执行时请先移除本机事项。")
    if level == 2 and not work.get("planning"):
        # A confirmed native launch already has its own checks. Merely observing
        # its single receipt has no new plan to approve. Additional steps do.
        receipt = len(work["steps"]) == 1 and work["steps"][0]["kind"] == "record"
        if not (receipt and (data.get("booking") or data.get("upgrade"))):
            work["review"] = True
    if work.get("planning") or not plan and level == 3:
        work["steps"][0]["canPlan"] = True
    if work.get("automatic"):
        append(work, "request", f"值守自动接单 · L{level} · " + night_level.SCOPES[work["automatic"]["category"]],
               actor="项目助理", shift=work["automatic"]["shift"], authorization=grant["revision"])
    else:
        append(work, "request", ("保存草稿" if work["draft"] else "交办") + " · " + goal, actor="本人")
    return work


def live(work):
    return next((s for s in work["steps"] if s["phase"] in LIVE), None)


def executable(work):
    # Include the unstarted part of a withdrawn plan in the trail. A closed Work is never dispatched.
    return [s for s in work["steps"] if s["kind"] != "decision"]


def open_questions(work):
    return [s for s in work["steps"] if s["kind"] == "decision" and s["phase"] == "waiting"]


def hold(work):
    return (work.get("end") or work.get("paused") or work["draft"] or
            work.get("review") or work.get("result") or work.get("sourceIssue"))


def result_of(wf, work):
    """A final summary cannot silently waive an earlier exception. Keep the original receipts intact."""
    final = find(work, work["final"])
    result = final["output"].copy()
    steps = [s for s in executable(work) if not s.get("proposal") and s.get("output")]
    gaps = [gap for s in steps for gap in s["output"]["gaps"]]
    proof = result["verification"]
    if work.get("doneWhen") and not (proof["summary"] or proof["evidence"]):
        gaps.append("交付要求还没有核验依据")
    if work.get("requireArtifact") and not result["artifacts"]:
        gaps.append("约定的交付物还没附上")
    for s in steps:
        if s.get("doneWhen") and s["doneWhen"] != work.get("doneWhen"):
            evidence = s["output"]["verification"]
            if not (evidence["summary"] or evidence["evidence"]):
                gaps.append(s["id"] + " · 这一步的交付条件还没有核验依据")
    if result["artifacts"]:
        import work_tools
        work_tools.check_delivery(wf, work, final, result, gaps)
    result["gaps"] = list(dict.fromkeys(gaps))
    return result


def advance(wf, work, *, checked=False):
    if work.get("end"):
        return
    for s in executable(work):
        if s["phase"] not in ("waiting", "ready"):
            continue
        ready = all(find(work, key)["phase"] == "returned" for key in s["requires"])
        s["phase"] = "ready" if ready and not s.get("wait") else "waiting"
    if hold(work):
        return
    steps = executable(work)
    if all(s["phase"] == "returned" for s in steps) and not open_questions(work):
        require(not work.get("planning"), "方案尚未确认")
        # A passive receipt, a paused handoff or a local tool can finish long
        # after the last source read. Check once on completion, never per poll.
        if work.get("source") and not checked:
            return
        work["result"] = result_of(wf, work)
        gaps = work["result"]["gaps"]
        if not work["acceptance"] and not gaps:
            work["end"] = "delivered"
        append(work, "delivery", "交件有缺口，等本人核实" if gaps else
               "已交回，等本人验收" if work["acceptance"] else "已按约交回")
    elif (not live(work) and work["calls"] >= MAX_CALLS and
          any(s["kind"] == "agent" and s["phase"] == "ready" for s in steps)):
        work["paused"] = "已达本轮会话上限，请核对交件后决定是否继续"
        append(work, "limit", work["paused"])


def state(work):
    active, questions = live(work), open_questions(work)
    if work.get("end") == "archived":
        return "archived", "原版本留档", "仅保留旧原单交件，未验收新范围"
    if work.get("end"):
        return work["end"], ("已交付" if work["end"] == "delivered" else "已撤回"), ""
    if active and active["phase"] == "uncertain":
        return "uncertain", "结果待核", active["issue"]
    if work.get("sourceIssue"):
        return "source", "核对原单", work["sourceIssue"]
    if work.get("paused"):
        return "paused", "已暂停", work["paused"]
    if work["draft"]:
        return "draft", "草稿", "补充约定或确认交办"
    if work.get("review"):
        return "review", "等确认方案", "核对执行范围、分工和问题"
    if work.get("result"):
        if gaps := work["result"]["gaps"]:
            return "acceptance", "交件待补", gaps[0]
        return "acceptance", "待验收", "核对成果后验收或退回"
    if questions:
        return "decision", ("等我决定" if len(questions) == 1 else f"{len(questions)} 个问题"), questions[0]["goal"]
    if active:
        if active["phase"] == "reserved":
            return "dispatch", "待接手", "正在核对接手回执"
        return "doing", "进行中", active["goal"]
    linked = [s for s in links.steps(work) if s["phase"] == "ready"]
    attention = next((s["observed"] for s in linked if s.get("observed", {}).get("attention")), None)
    if attention:
        return "external", attention["status"], attention["next"] or "请核对原执行记录"
    if linked:
        item = linked[0].get("observed", {})
        return "tracking", item.get("status", "等执行回执"), item.get("next", "") or "在原记录中继续办理"
    ready = next((s for s in executable(work) if s["phase"] == "ready"), None)
    if ready:
        answered = any(find(work, key)["kind"] == "decision" for key in ready["requires"])
        return "ready", ("已答，待接续" if answered else "待接手"), ready["goal"]
    if work.get("source") and all(s["phase"] == "returned" for s in executable(work)):
        return "waiting", "核对原单中", "交件已收到，正在确认原范围"
    waiting = next((s["wait"]["message"] for s in executable(work) if s.get("wait")), "等待前置交件")
    return "waiting", "等条件", waiting


def summary(work):
    phase, status, todo = state(work)
    steps, active = executable(work), live(work)
    current = active or next((s for s in steps if s["phase"] == "ready"), None)
    handler = (current.get("observed", {}).get("owner") or current.get("owner") or
               LABELS.get(current["target"], current["target"])) if current else ""
    finished = [s for s in steps if s["phase"] == "returned"]
    last = max(finished, key=lambda s: s["returned"])["output"] if finished else {}
    result = work.get("result") or last
    brief = work.get("cancelReason") or (current or {}).get("progress") or result.get("summary") or todo
    owner = LABELS.get(work["responsible"], work["responsible"])
    return dict(id=work["id"], flow=True, kind="Work", phase=phase, title=" ".join(work["goal"].split())[:130],
                status=status, summary=" ".join(brief.split())[:320], next=todo[:360],
                owner=owner, responsible=owner, handler=handler, updated=work["updated"],
                records=[s["record"] for s in links.steps(work)],
                cycles={s["record"]: s["cycle"] for s in links.steps(work) if s.get("cycle")},
                workRow=work.get("workRow", ""), sourceId="job:" + work["sourceKey"] if work.get("sourceKey") else "",
                due=work.get("due", ""), automated=bool(work.get("automatic")), sourceRef=work.get("source", {}).get("ref", ""),
                level=work["level"], revision=work["revision"], done=len(finished), count=len(steps),
                questions=len(open_questions(work)), inFlight=bool(active), closed=bool(work.get("end")),
                attention=phase in ("draft", "paused", "review", "decision", "uncertain", "acceptance", "source", "external"),
                signed=bool(work.get("signed")), gaps=len(result.get("gaps", [])),
                artifacts=len(result.get("artifacts", [])))


def full(wf, db, work):
    if not work.get("end") and work.get("result") and work["home"] == str(wf.ROOT):
        work["result"] = result_of(wf, work)
    item = summary(work)
    history = store.events(db, work["id"])
    details = ["目标 · " + work["goal"], "负责 · " + item["owner"] + f" · L{work['level']}"]
    if original := work.get("personal"):
        details.append(f"本机事项 · {original['ref']} · {original['title']}（交办时版本）")
    if work.get("due"):
        details.append("截止 · " + work["due"])
    if work["doneWhen"]:
        details.append("交付条件 · " + work["doneWhen"])
    if work["boundaries"]:
        details.append("边界 · " + work["boundaries"])
    if work.get("requireArtifact"):
        details.append("最终交件需附交付物")
    if work.get("result"):
        details.extend("交件待核 · " + gap for gap in work["result"]["gaps"])
    details.extend("材料 · " + ref for ref in work["materials"])
    for s in work["steps"]:
        out = s.get("output") or {}
        label = LABELS.get(s["target"], s["target"])
        details.append(f"{s['id']} · {label} · {PHASES[s['phase']]} · {s['goal']}")
        if s.get("record"):
            details.append("  原执行 · " + s["record"] + " · " + s.get("progress", "待核对"))
        if out:
            details.append("  " + out.get("answer", out.get("summary", "")))
            details.extend("  " + a["title"] + " · " + a["ref"] for a in out.get("artifacts", []))
            if proof := out.get("verification", {}).get("summary"):
                details.append("  核验 · " + proof)
            details.extend("  缺口 · " + gap for gap in out.get("gaps", []))
    details.extend(f"{e['at']} · {e['actor']} · {e['message']}" for e in history["events"][-20:])
    ticket = {k: v for k, v in work.items() if k not in ("_events", "client", "steps", "sourceKey", "workRow")}
    ticket.update(steps=executable(work), decisions=[s for s in work["steps"] if s["kind"] == "decision"],
                  **history, remaining=max(0, MAX_CALLS - work["calls"]))
    return dict(item, ticket=ticket, details=details)


def rows(wf, detail=None):
    if detail and not detail.startswith("W-"):
        return []
    with store.connect(wf.STATE) as db:
        if db is None:
            return []
        store.check(db, store.identity(wf))
        if detail:
            return [full(wf, db, store.get(db, detail))]
        return [json.loads(row[0]) for row in db.execute("SELECT summary FROM work ORDER BY updated DESC")]


def retry(s, reason):
    s.update(attempt=s["attempt"]+1, request=token(), phase="waiting", feedback=reason)
    for k in ("chat", "operation", "reservedAt", "progress", "issue", "output", "returned", "wait", "acceptedAt", "model", "observed"):
        s.pop(k, None)


def return_step(work, s, output, actor):
    s.update(output=output, phase="returned", returned=now())
    append(work, "return", output["summary"], step=s, actor=actor, receipt=s["request"], output=output)


def invalidate(work, target, message):
    require(target["kind"] != "decision" and not target.get("proposal"), "请选择需要调整的执行步骤")
    affected = {target["id"]}
    for s in executable(work):
        if s["id"] in affected or affected.intersection(s["requires"]):
            affected.add(s["id"])
            retry(s, message)
    work.pop("result", None)


def source_issue(work, message):
    require(work.get("source") and not work.get("end"), "请核实原单关联")
    message = string(message, 400)
    if work.get("sourceIssue") != message:
        work["sourceIssue"] = message
        append(work, "source-check", message)


def refresh_source(work, data, new):
    old = work.get("source")
    require(new and old and not work.get("end") and not live(work) and data["revision"] == work["revision"],
            "原单或在途步骤已变化，请重新核实")
    require(new["sourceKey"] == work["sourceKey"] and new["workRow"] == work.get("workRow", "")
            and old["table"] == new["source"]["table"] and old["ref"] == new["source"]["ref"],
            "原件身份不符，不能转移委托")
    mode = new["source"]["mode"]
    require(mode == "follow" or old.get("mode", "follow") == mode, "不可扩大原委托权限")
    changed = old["version"] != new["source"]["version"] or mode != old.get("mode", "follow")
    require(changed or work.get("sourceIssue"), "原单没有变化")
    before = old["version"]
    if changed:
        message = "本人已核对原单变化，请按新原单继续。沿用已确认的分工与授权，发现冲突先问本人。"
        completed = [s for s in executable(work) if s["phase"] == "returned" and not s.get("proposal")]
        if completed:
            target = find(work, data.get("step") or completed[0]["id"])
            require(target in completed, "请选择受变化影响的已交件步骤")
            invalidate(work, target, message)
        work["source"] = new["source"]
    work.pop("sourceIssue", None)
    append(work, "refresh-source", "本人核对原单并继续" + (" · 只读跟进" if mode == "follow" else ""),
           actor="本人", previous=before, version=new["source"]["version"])


def human(wf, work, verb, data, roles):
    require(work["revision"] == data.get("revision"), "Work 已有新进展，请刷新后再操作。输入会保留。")
    require(not work.get("end"), "这份 Work 已结束")
    active = live(work)
    note = lambda: string(data.get("note"), 500, label="说明")
    target = None
    if verb == "pause":
        require(not work.get("paused") and not work["draft"], "这份工作尚未启动或已经暂停")
        work["paused"] = "本人暂停了后续安排。已启动的会话仍可能交回结果。"
        message = "暂停后续安排"
    elif verb == "resume":
        require(work.get("paused") and not (active and active["phase"] == "uncertain"), "请先核对在途结果")
        del work["paused"]
        if work["calls"] >= MAX_CALLS:
            work["calls"] = 0
        message = "恢复原委托"
    elif verb == "start":
        require(work["draft"], "已经交办")
        ready_goal(work["goal"])
        # Drafts confer no authority. Re-evaluate before dispatch, never on resume.
        grant = night_level.profile(wf.STATE)
        require(data.get("authorization", grant["revision"]) == grant["revision"], "授权已变化，请刷新后交办。")
        if work.get("authorization") != grant["revision"] or work["level"] != grant["level"]:
            work.update(authorization=grant["revision"], level=grant["level"], acceptance=grant["acceptance"])
            first = executable(work)[0]
            work.pop("planning", None)
            work.pop("review", None)
            first.pop("canPlan", None)
            if work.get("simple"):
                first["goal"] = work["goal"]
                if work["level"] == 2:
                    work["planning"] = True
                    first["goal"] = "只查证并提出可确认的执行方案，列出岗位、步骤、交件和提前要问的问题"
                if work["level"] >= 2:
                    first["canPlan"] = True
            elif work["level"] == 2:
                work["review"] = True
        work["draft"] = False
        message = "确认交办"
    elif verb == "edit":
        require(work["draft"] and not active, "只有草稿可以更改委托约定")
        spec = data["spec"]
        changes = dict(goal=string(spec.get("goal"), 1600, label="委托目标"),
                       responsible=role(spec.get("responsible"), roles),
                       doneWhen=string(spec.get("doneWhen", ""), 600, optional=True),
                       boundaries=string(spec.get("boundaries", ""), 600, optional=True),
                       requireArtifact=spec.get("requireArtifact") is True,
                       acceptance=spec.get("acceptance") is not False)
        if "due" in spec:
            changes["due"] = due_date(spec["due"]) if spec["due"] else ""
        for s in executable(work):
            for field, key in (("goal", "goal"), ("target", "responsible"), ("doneWhen", "doneWhen")):
                if field in s.get("inherit", []):
                    s[field] = changes[key]
        work.update(changes)
        message = "更新委托约定 · " + work["goal"]
    elif verb == "material":
        message = note()
        require(len(work["materials"]) < 16, "材料引用过多，请用一份索引文档归纳")
        work["materials"].append(message)
        message = "补充材料 · " + message
    elif verb == "lower":
        value = data.get("level")
        require(type(value) is int and 1 <= value < work["level"] and not work.get("result"), "本单只支持调低当前档位")
        work.update(level=value, review=not work.get("planning"))
        message = f"后续降至 L{value}，重新核对方案"
    elif verb == "approve":
        require(work.get("review") and not work["draft"] and not work.get("paused"), "当前无需确认方案")
        work["review"] = False
        message = "确认按此方案执行"
    elif verb == "answer":
        target = find(work, data.get("step"))
        require(target in open_questions(work) and target["request"] == data.get("request"), "问题已变化，请核对最新答复")
        answer = string(data.get("answer"), 800, label="答复")
        target.update(phase="returned", output=dict(answer=answer, by="human"), returned=now())
        message = "答复 · " + answer
    elif verb == "cancel":
        require(not active, "还有在途请求，请先核实执行者和交件。撤回不会停止已运行的会话。")
        work.update(end="cancelled", cancelReason=note())
        for s in work["steps"]:
            if s["phase"] != "returned":
                s["phase"] = "void"
        message = "撤回 · " + work["cancelReason"]
    elif verb == "archive-source":
        require(work.get("source") and work.get("sourceIssue") and not active and not open_questions(work)
                and not work.get("planning") and all(s["phase"] == "returned" for s in executable(work)),
                "还有未完成的步骤，不能存作旧版交件")
        work.update(end="archived", result=result_of(wf, work))
        message = "已按旧原单留档，未验收新范围"
    elif verb == "accept-result":
        require(work.get("result") and not active and not work.get("sourceIssue"), "请先核实当前交件与原单")
        previous = work["result"]["gaps"]
        work["result"] = result_of(wf, work)
        if work["result"]["gaps"]:
            require(data.get("seenGaps", previous) == work["result"]["gaps"], "交付物或缺口有变化，请刷新后再核对。")
            require(data.get("acceptGaps") is True, "交件仍有缺口。请退回补充，或核实后明确接受现状。")
        work.update(end="delivered", signed=now())
        message = "本人已核对缺口并接受现状" if work["result"]["gaps"] else "本人已验收本机交件"
    elif verb == "rework":
        require(work.get("result") and not active, "还没有可退回的交件")
        target = find(work, data.get("step") or work["final"])
        message = "退回 · " + note()
        if target["kind"] == "record":
            # Reading the same terminal receipt again would 'finish' immediately.
            # Preserve it and assign a bounded, explicit check of that original.
            key = "check-" + token()[:8]
            message = "补核原执行 · " + note()
            next_steps(work, [dict(id=key, goal=message, requires=list(dict.fromkeys([target["id"], work["final"]])),
                                   inputs=[target["record"]])], roles)
            find(work, key)["checkOnly"] = True
            work.pop("result")
        else:
            invalidate(work, target, message)
    elif verb == "reconcile":
        require(active and active["request"] == data.get("request") and data.get("stopped") is True,
                "需要确认原执行者已停止，并核清在途结果")
        evidence = note()
        target = active
        if data.get("delivered") is True:
            require(not work.get("planning"), "方案需要重新交回")
            return_step(work, active, delivery(data), "本人核实")
            message = "补登记已交件 · " + evidence
        else:
            append(work, "reclaim", "核实已停 · " + evidence, step=active, actor="本人")
            retry(active, "原轮已核实停止 · " + evidence)
            work["paused"] = "已接回。核对后恢复才会重新安排。"
            message = "已接回，等待确认"
    elif verb == "revise":
        require((work["draft"] or work.get("review")) and not active, "只可在草稿或确认方案时调整")
        require(not links.steps(work), "请在原执行记录中处理，不可替换已关联的执行步骤")
        require(not any(s["phase"] == "returned" and not s.get("proposal") for s in executable(work)),
                "已有交件，请保留已完成步骤")
        old = [s for s in work["steps"] if s.get("proposal") or s["kind"] == "decision" and s["phase"] == "returned"]
        work["steps"] = old
        proposal = next((s["id"] for s in old if s.get("proposal")), "")
        templates.revise(work, data["steps"], roles)
        next_steps(work, data["steps"], roles, after=proposal, questions=data.get("decisions"))
        work["planning"] = False
        work["simple"] = False
        work["review"] = bool(work.get("review") or work["level"] == 2)
        message = "更新分工和问题"
    else:
        raise ValueError("未知操作")
    append(work, verb, message, actor="本人", step=target)


def wait_for(data):
    if "path" in data:
        ref = path(data["path"])
        return dict(path=ref, message="等文件 · " + ref)
    value = datetime.fromisoformat(string(data.get("at"), 48))
    require(value.tzinfo, "等待时间要带时区")
    return dict(at=value.astimezone(timezone.utc).isoformat(timespec="seconds"),
                message="等到 " + value.astimezone().isoformat(timespec="minutes"))


def agent_reply(work, s, reply, roles):
    require(isinstance(reply, dict) and reply.get("request") == s["request"], "本轮交件编号不符")
    actor, kind = s["target"], reply.get("kind")
    if not s.get("acceptedAt"):
        require(reply.get("accepted") is True, "缺少本轮接手回执")
        s.update(acceptedAt=now(), phase="running")
        append(work, "accept", "已接手", step=s, actor=actor)
    if kind == "plan":
        require(s.get("canPlan") and (work["level"] > 1 or work.get("planning")), "本步不能自行调整编排")
        output = delivery(reply)
        s["proposal"] = True
        s.pop("canPlan")
        return_step(work, s, output, actor)
        next_steps(work, reply["steps"], roles, after=s["id"], questions=reply.get("decisions"))
        require(not links.steps(work), "原执行记录只能由本人确认关联")
        work.update(planning=False, review=work["level"] < 3)
        append(work, "plan", "已列分工，等本人确认" if work["review"] else "已按委托编排后续分工", actor=actor)
    elif kind == "ask":
        progress = string(reply.get("summary", ""), 500, optional=True)
        append(work, "ask", "提出问题 · " + string(reply.get("question")), step=s, actor=actor, receipt=s["request"])
        retry(s, progress or "已提出问题，按原委托和本人答复继续")
        decision(work, reply, [s["id"]])
    elif kind == "wait":
        condition = wait_for(reply)
        append(work, "wait", condition["message"], step=s, actor=actor, receipt=s["request"])
        retry(s, string(reply.get("summary"), 500))
        s["wait"] = condition
    elif kind == "uncertain":
        issue = string(reply.get("summary"), 500)
        s.update(phase="uncertain", issue=issue)
        append(work, "uncertain", issue, step=s, actor=actor)
    elif kind == "return":
        require(not work.get("planning"), "2 档需要先确认分工方案")
        choices = reply.get("decisions", [])
        require(isinstance(choices, list) and len(choices) <= 6 and (work["level"] >= 2 or not choices),
                "请本人决定或核对本轮授权")
        for q in choices:
            require(isinstance(q, dict) and q.get("withinScope") is True and not q.get("reserved"),
                    "保留问题只能由本人答复")
            answer = string(q.get("answer"), 800)
            record = decision(work, q, [s["id"]], answer=answer, actor=actor)
            append(work, "decide", record["goal"] + " · " + answer, step=record, actor=actor)
        return_step(work, s, delivery(reply), actor)
    else:
        raise ValueError("不支持这种交件")


def matching(work, data):
    s = live(work)
    require(s and s["request"] == data.get("request"), "这不是当前在途请求，请核对回执")
    return s


def same_chat(s, chat):
    return chat and s.get("chat") and chat.removeprefix("orca_session_id:") == s["chat"].removeprefix("orca_session_id:")


def record(work, verb, data, roles):
    s = matching(work, data)
    require(s["phase"] != "uncertain", "结果待核实，不能覆盖")
    if verb == "launched":
        require(s["phase"] == "reserved" and not s.get("chat") and s["kind"] == "agent", "已登记启动")
        require(records.LOCATOR.fullmatch(data["chat"]), "未取得有效会话编号")
        s.update(chat=data["chat"], model=string(data.get("model", ""), 160, optional=True))
        append(work, "launch", "已发给 " + LABELS.get(s["target"], s["target"]) + "，等接手",
               step=s, chat=s["chat"], model=s["model"])
    elif verb == "declined":
        require(s["phase"] == "reserved" and not s.get("chat"), "请先核实启动结果")
        work["paused"] = string(data["note"], 500)
        append(work, "declined", work["paused"], step=s)
        retry(s, work["paused"])
    elif verb == "uncertain":
        s.update(phase="uncertain", issue=string(data["note"], 500))
        if not s.get("chat") and records.LOCATOR.fullmatch(data.get("chat", "")):
            s["chat"] = data["chat"]
        append(work, "uncertain", s["issue"], step=s)
    elif verb == "tool-result":
        require(s["kind"] == "tool" and s["phase"] == "reserved", "工具请求已变化")
        return_step(work, s, delivery(data["result"]), s["target"])
    else:
        require(s["kind"] == "agent" and same_chat(s, data.get("chat")), "只能由本轮的原 Orca 会话接手和交回")
        if verb == "reply":
            agent_reply(work, s, data["reply"], roles)
        elif verb == "accept":
            require(not work.get("paused"), "后续安排已暂停，勿再开工")
            if not s.get("acceptedAt"):
                s.update(phase="running", acceptedAt=now())
                append(work, "accept", "已接手", step=s, actor=s["target"])
        elif verb == "progress":
            require(s.get("acceptedAt"), "请先接手本轮")
            message = string(data["note"], 400)
            if s.get("progress") != message:
                s["progress"] = message
                append(work, "progress", message, step=s, actor=s["target"])


def handoff(work, s):
    """Only the inputs relevant to this round. No full history, chat, storage key or caller-supplied path."""
    outputs = {t["id"]: t["output"] for t in work["steps"] if t["kind"] != "decision" and
               t["phase"] == "returned" and t["id"] in s["requires"]}
    decisions = [dict(question=q["goal"], answer=q["output"]["answer"]) for q in work["steps"]
                 if q["kind"] == "decision" and q["phase"] == "returned"]
    spec = {k: work[k] for k in ("id", "responsible", "goal", "doneWhen", "boundaries", "materials", "level")}
    if "personal" in work:
        spec["personal"] = work["personal"]
    return dict(**spec, step=s, decisions=decisions, inputs=outputs, planning=bool(work.get("planning")),
                due=work.get("due", ""), template=work.get("template"),
                requireArtifact=bool(work.get("requireArtifact") and s["id"] == work["final"]),
                source=work.get("source"), roles=work.get("roles", []))


def instructions(work):
    """Pure description. The worker must reserve the exact request before any action."""
    active = live(work)
    if active:
        if active["phase"] == "uncertain":
            return None
        return dict(action="watch", request=active["request"], chat=active.get("chat", ""),
                    reservedAt=active["reservedAt"], step=active["id"])
    if hold(work):
        return None
    waiting = []
    for s in executable(work):
        if s["kind"] == "record" and s["phase"] == "ready":
            waiting.append(dict(request=s["request"], record=s["record"]))
        elif s.get("wait"):
            waiting.append(dict(request=s["request"], **s["wait"]))
        elif s["phase"] == "ready":
            return dict(action="prepare", request=s["request"], target=s["target"], kind=s["kind"])
    if waiting:
        return dict(action="wait", conditions=waiting)
    if work.get("source") and not open_questions(work) and all(s["phase"] == "returned" for s in executable(work)):
        return dict(action="verify-source")
    return None


def reserve(work, data, roles):
    task = instructions(work)
    require(task and task["action"] == "prepare" and task["request"] == data.get("request") and
            work["revision"] == data.get("revision"), "下一步已变化，请刷新核对")
    s = next(t for t in work["steps"] if t["request"] == task["request"])
    if s["kind"] == "agent":
        role(s["target"], roles)
        require(work["calls"] < MAX_CALLS, "请核对会话预算")
        work["calls"] += 1
    s.update(phase="reserved", reservedAt=now())
    append(work, "reserve", "安排 · " + s["goal"], step=s)
    return handoff(work, s)


def guard(wf):
    require(not os.environ.get("WF_TASK") and not os.environ.get("WF_NIGHT") and wf.ROOT.parent != wf.WT.resolve(),
            "任务副本与后台成员不能另行安排 Work，请回到发起检出。")


def operate(wf, data, *, source=None):
    verb = data.get("op")
    if verb == "policy":
        return dict(policy=night_level.profile(wf.STATE))
    guard(wf)
    if verb in ("templates", "template-save"):
        return templates.catalog(wf, data)
    if verb == "candidates":
        import work_dispatch
        return work_dispatch.queue(wf)
    # Reserving an original already holds start.lock and nightwatch.lock, in that order.
    if verb == "start" or verb == "create" and not (source or {}).get("sourceKey"):
        with records.lock(wf.STATE / "nightwatch.lock"):
            return transact(wf, data, source)
    return transact(wf, data, source)


def transact(wf, data, source):
    verb = data.get("op")
    if verb == "protect":
        with records.lock(wf.STATE / "start.lock"), records.lock(wf.STATE / "nightwatch.lock"):
            return operate(wf, dict(data, op="protect-locked"), source={"locked": True})
    roles = strings(data.get("roles", []), 96, 40)
    project = store.identity(wf)
    readonly = verb in ("inspect", "check", "lookup")
    if verb != "create":
        require((wf.STATE / "work.sqlite3").exists(), "尚未在这份项目中创建 Work")
    with store.connect(wf.STATE, write=not readonly) as db:
        require(db is not None, "尚未在这份项目中创建 Work")
        store.check(db, project)
        if verb in ("create", "lookup"):
            client = string(data.get("client"), 80, label="委托请求号")
            require(re.fullmatch(r"[a-zA-Z0-9-]{12,80}", client), "无效的委托请求号")
            seen = db.execute("SELECT id FROM work WHERE request=?", (client,)).fetchone()
            require(seen or verb == "create", "找不到这次委托")
            if not seen and (source or {}).get("automatic"):
                # The same original must not be picked up again after rejection, withdrawal,
                # acceptance, another shift or reinstalling the plugin with empty storage.
                require(not db.execute("SELECT 1 FROM work WHERE source=?", (source["sourceKey"],)).fetchone(),
                        "已有交办记录，请核对原 Work 后手动交办。")
            work = store.get(db, seen[0]) if seen else new(wf, data, roles, source)
            if not seen:
                if original := work.get("personal"):
                    require(not db.execute("SELECT 1 FROM work WHERE row_key=? AND closed=0",
                                           (original["key"],)).fetchone(), "这条本机事项已有委托，请刷新查看。")
                work["roles"] = roles
        else:
            work = store.get(db, data.get("workId"))
        require(work["home"] == str(wf.ROOT), "请从原发起工作区操作这份 Work")
        if verb == "adopt":
            require(work.get("cliDraft") and work["draft"] and not work.get("end") and not live(work)
                    and data.get("revision") == work["revision"], "草稿已变化或已由工作台接管，请刷新核对。")
            client = string(data.get("client"), 80, label="工作台请求号")
            require(re.fullmatch(r"[a-zA-Z0-9-]{12,80}", client), "无效的工作台请求号")
            role(work["responsible"], roles)
            work.update(client=client, roles=roles)
            del work["cliDraft"]
            append(work, "adopt", "已在原工作台接入命令行草稿，尚未交办", actor="本人")
        roles = [r for r in roles if r in work["roles"]]
        if verb not in ("create", "lookup", "accept", "progress"):
            require(data.get("client") == work["client"], "委托登记不符，请回到原工作台核实")
        result = {}
        if verb == "check":
            s = matching(work, data)
            require(s["phase"] == "reserved" and not s.get("chat") and not hold(work)
                    and data.get("revision") == work["revision"], "安排已变化，勿启动新动作")
        elif verb in HUMAN:
            human(wf, work, verb, data, roles)
        elif verb in RECEIPTS:
            if verb == "reply" and data.get("sourceIssue"):
                source_issue(work, data["sourceIssue"])
            record(work, verb, data, roles)
        elif verb == "source-check":
            require(work["revision"] == data.get("revision"), "工作有进展，请刷新")
            source_issue(work, data["note"])
        elif verb == "source-verified":
            require(work["revision"] == data.get("revision") and instructions(work) == dict(action="verify-source"),
                    "交件或原单已变化，请重新核对")
        elif verb == "refresh-source":
            refresh_source(work, data, source)
        elif verb == "protect-locked":
            require(source and source.get("locked") and work.get("source"), "请从原项目核实来源")
            if not work.get("compatibility") and not work.get("end"):
                work["compatibility"] = True
                append(work, "protect", "已为旧值守登记原单占用，未重新派工")
        elif verb == "observe":
            require(not hold(work) and not live(work) and work["revision"] == data.get("revision"),
                    "这份委托有更新，请刷新进展")
            links.observe(wf, work, data, return_step)
        elif verb == "reserve":
            result["handoff"] = reserve(work, data, roles)
            # Agents can have a different PATH from the Orca worker on macOS.
            result["handoff"]["interpreter"] = sys.executable
        elif verb == "wait":
            s = matching(work, data)
            require(s["kind"] == "tool" and s["target"] in ("file", "timer"), "此步不能等待")
            condition = wait_for(s)
            s.update(wait=condition, phase="waiting")
            append(work, "wait", condition["message"], step=s)
        elif verb == "wake":
            s = next((v for v in work["steps"] if v["request"] == data.get("request")), None)
            require(s and s.get("wait") and not hold(work), "等待条件已变")
            del s["wait"]
            append(work, "wake", "条件已满足，待接续", step=s)
        elif verb not in ("create", "adopt", "lookup", "inspect"):
            raise ValueError("未知 Work 操作")
        if not readonly:
            if (verb == "create" and not seen) or verb == "revise":
                links.bind(wf, db, work, data)
            advance(wf, work, checked=verb in ("source-verified", "reply", "refresh-source"))
            store.save(db, project, work, summary)
            if work.get("compatibility") and not work.get("end") and verb in ("create", "protect-locked"):
                records.compatibility_claim(wf, work)
        result.update(item=summary(work), next=instructions(work))
        if work.get("source"):
            result["binding"] = dict(version=work["source"]["version"], mode=work["source"].get("mode", "follow"))
        if data.get("detail") is True:
            result["item"] = full(wf, db, work)
    # Only release the old-reader pointer after SQLite commits closure. A failed
    # commit must leave the source occupied. Recovery can safely repeat this.
    if work.get("compatibility") and work.get("end"):
        records.compatibility_claim(wf, work, release=True)
    return result


def cli(wf, args):
    chat = records.holder().get("chat", "")
    require(chat, "仅本轮 Orca 会话可登记接手和进度。查交接用 wf work show 编号。")
    return operate(wf, dict(op=args.verb, workId=args.id, request=args.request, chat=chat, note=args.note))
