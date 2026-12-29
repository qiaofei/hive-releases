"""一次只派一个请求。写前留号，写后凭原回执推进。"""
import csv
import os
import re
import secrets
import time

import goal_inputs
from goal_store import LIVE, changed, last_pending, now, restore_questions, set_phase


def finish(g, turn, phase, reason, state="blocked"):
    turn.update(state=state, reason=reason)
    set_phase(g, phase, reason)


def cites(evidence, sources):
    """只认完整出处，不能借另一个目录、同名前缀或补充材料 10 证明补充材料 1。"""
    return any(re.search(rf"(?<![\w./\\-]){re.escape(name)}(?![\w/\\-]|\.\w)", evidence)
               for name in sources)


def review(g, turn):
    """复核不认可时只交回同一批原件一次。脚本判据高于作者和复核者的自述。"""
    calls = turn["calls"]
    draft, check = calls[-2]["reply"], calls[-1]["reply"]
    outcome, metric = draft["outcome"], turn["signal"].get("status")
    reason = check["reason"]
    if check["verdict"] == "blocked":
        finish(g, turn, "blocked", reason)
        return
    mismatch = ""
    if outcome == "met" and (metric in ("wait", "continue") or not turn["sources"] and not metric):
        mismatch = "原件或固定指标不支持达标，请区分交件和实际效果。"
    elif metric == "met" and (outcome != "met" or not check["met"]):
        mismatch = "固定指标已过线，但效果结论不一致。请核对证据，仍有冲突则停止。"
    elif outcome == "met" and not (metric or g["criteria"]):
        mismatch = "未指定效果判据，只能交待验证结论。"
    elif (outcome == "met") != check["met"]:
        mismatch = "复核人与作者对是否达标意见不同。"
    elif "responsibility" in g and not cites(draft["evidence"], turn["fresh"]):
        mismatch = "依据须引用本批至少一处新增证据的原件名，核实新事实及其对原判断的影响。"
    if mismatch or check["verdict"] == "revise":
        turn["feedback"] = (mismatch + reason)[:2000]
        if len(calls) >= 4:
            finish(g, turn, "blocked", "已按原范围返工一次，仍未通过。" + turn["feedback"])
        else:
            set_phase(g, "working", "独立复核退回，按原范围修正一次。")
        return
    phase, reason = {
        "stop": ("stopped", "团队建议停止，已停止投入。"),
        "met": ("met", "原判据和独立复核均通过，已停止投入。"),
        "wait": ("waiting", "已交本轮结果，等待补足证据。"),
        "continue": ("waiting", "已交本轮结果，有新材料时继续。"),
    }[outcome]
    if phase == "waiting" and len(g["rounds"]) >= g["budget"]:
        phase, reason = "exhausted", "已交本轮结果，本次轮数用完。"
    finish(g, turn, phase, reason, "accepted")
    restore_questions(g)


def payload(g, turn, previous, previous_signal):
    calls = turn["calls"]
    # 起草时尚无待审稿。返工和复验共用被退的首稿，复核人也要能核对修订前后的原文。
    returned = calls[0]["reply"] if len(calls) >= 2 else {}
    draft = calls[-1]["reply"] if calls and calls[-1]["role"] == "author" else {}
    data = dict(goal=g["text"], criteria=g["criteria"], sources=turn["sources"],
                previous=previous["calls"][-2]["reply"] if previous else {}, previous_signal=previous_signal,
                signal=turn["signal"], returned=returned, draft=draft, feedback=turn.get("feedback", ""))
    if "responsibility" in g:
        data["responsibility"] = dict(g["responsibility"], fresh=turn["fresh"], rows=turn["rows"])
    return data


def guard(store, g, token):
    if not owns(g, token) or g["phase"] not in LIVE:
        return False
    if now() >= g["until"]:
        set_phase(g, "exhausted", "本次授权已到期。")
    elif changed(store.wf, g):
        set_phase(g, "paused", "检出、分支、配置或岗位已变化。请先核对原件。")
    return g["phase"] in LIVE


def prepare(store, g, token):
    """持锁认领。掉线后若已有原回执，只续缺的步骤。"""
    if not guard(store, g, token):
        return
    turns = g["rounds"]
    if not store.intact(g):
        set_phase(g, "blocked", "原回执缺失或与记录不符，请按原请求核对。")
        return
    turn = turns[-1] if turns and turns[-1]["state"] == "working" else None
    pending = last_pending(g)
    if pending and not store.receive(pending):
        # 迟到回执仍能按这个号核对，永远不以超时作为重新派工的依据。
        set_phase(g, "uncertain", "原请求回执不明，不能重派。")
        return
    if pending and pending.get("error"):
        finish(g, turn, "blocked", pending["error"])
        return
    previous = next((t for t in reversed(turns[g["retired"]:]) if t["state"] == "accepted"), None)
    try:
        evidence, previous_signal = goal_inputs.collect_with_previous(store.wf.ROOT, g, previous)
    except (OSError, ValueError, csv.Error):
        set_phase(g, "paused", "材料缺失、超限或格式有误，请核对原件后恢复。")
        return
    stamp = evidence["stamp"]
    if turn and turn["stamp"] != stamp:
        turn.update(state="superseded", reason="原件已变化，旧结果只留档。")
        turn = None
    if not turn:
        if len(turns) >= g["budget"]:
            set_phase(g, "exhausted", "本次轮数用完。")
            return
        if any(t["stamp"] == stamp for t in turns):
            if g["phase"] != "waiting":
                set_phase(g, "waiting", "这批材料已处理，等待新证据。")
            return
        if "responsibility" in g:
            fresh = goal_inputs.additions(g, evidence)
            if not fresh:
                set_phase(g, "waiting", "等待指定材料出现新证据。")
                return
            evidence.update(fresh=list(fresh), rows={name: rows for name, rows in fresh.items() if rows})
        turn = dict(evidence, state="working", calls=[])
        turns.append(turn)
        if turn["signal"].get("status") == "stop":
            finish(g, turn, "stopped", "保护条件恶化，立即停止，核查受影响的路径。", "stopped")
            return
    elif not store.intact(g):
        set_phase(g, "blocked", "原回执缺失或与记录不符，已停止本轮核对。")
        return
    calls = turn["calls"]
    if calls and calls[-1]["role"] == "reviewer":
        review(g, turn)
        if turn["state"] != "working":
            return
    role = "reviewer" if len(calls) % 2 else "author"
    data = payload(g, turn, previous, previous_signal)
    call = dict(id=secrets.token_hex(16), role=role, started=now())
    calls.append(call)
    if role == "reviewer":
        set_phase(g, "working", "正在用原目标和原件独立复核。")
    elif len(calls) == 1:
        set_phase(g, "working", "正在查找反例、选择方向和起草交件。")
    return call, data


def dispatch(store, g, token, call, data):
    import goal_ai
    checked = 0

    def active():
        nonlocal checked
        current = store.read()
        if (current.get("id") != g["id"] or current.get("runner", {}).get("token") != token
                or current["phase"] not in LIVE or now() >= current["until"]):
            return False
        if time.monotonic() - checked > 2:
            if changed(store.wf, current) or last_pending(current) != call or not store.intact(current):
                return False
            checked = time.monotonic()
        return True

    if not active():
        return
    checked = float("-inf")  # 预登记后要组装命令。拉起 CLI 前重新查原回执，不能沿用轮询缓存。
    try:
        reply, usage = goal_ai.invoke(store.wf.CFG, call["role"], data, active, min(300, g["until"] - time.time()))
        result = dict(reply=goal_ai.validate(call["role"], reply), usage=usage)
    except ValueError as e:
        result = dict(error=str(e)[:500] or "模型没有交回有效回执。")
    # 即使恰在此刻撤权，也只会保存这个请求的历史回执。
    store.record(call, dict(result, finished=now()))


def owns(g, token):
    owner = g.get("runner", {})
    return owner.get("pid") == os.getpid() and owner.get("token") == token


def run(store, goal_id, token):
    # 启动方已建锁。观察期间本人可能已结束目标并移走目录，醒来和退出都不能重建它。
    try:
        while True:
            with store.update(goal_id, create=False) as g:
                job = prepare(store, g, token)
                watching = g["phase"] == "waiting" and g["watch"] and g.get("runner", {}).get("token") == token
                if not job and not watching and owns(g, token):
                    # 认定无事可做和交还执行权须是同一笔，不能让刚到的新材料托给将退出的进程。
                    del g["runner"]
            if job:
                dispatch(store, g, token, *job)
            elif watching:
                time.sleep(min(5, max(0, g["until"] - time.time())))
            else:
                return
    finally:
        if store.path.exists():
            with store.update(create=False) as g:
                if owns(g, token):
                    del g["runner"]
