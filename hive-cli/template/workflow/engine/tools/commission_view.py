"""Cross-check durable originals for read-only work list, detail and candidate handback."""
import hashlib
import json
import re
import time

import autonomy
import commission_ai
import commission_gate
import work_process
import work_records as records


def complete(wf, name, st):
    """Check every call/receipt and every test log. A green note is not evidence."""
    folder = wf.STATE / name
    proof = st["work_candidate"]
    contract = st["commission"]
    original = contract["source"]
    if (st["phase"] != "need_human" or proof["base"] != contract["base"]
            or not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", proof["head"])
            or proof["head"] != st["tested_head"] or st["base"] != proof["base"]
            or wf.git("rev-list", "--parents", "-1", proof["head"]).split() != [proof["head"], proof["base"]]
            or (folder / "stop").exists()
            or (wf.SHARED / name / "work" / "report.md").exists()):
        raise ValueError("候选已退回或记录不全。")
    for attr, key in (("ref", "key"), ("row", "row")):
        ref = "refs/hive-work/" + original[key]
        if (not re.fullmatch(r"refs/hive-work/desk-[0-9a-f]{20}", ref)
                or proof[attr] != ref or wf.git("symbolic-ref", "-q", ref, check=False)
                or wf.git("show-ref", "--verify", "--hash", ref, check=False) != proof["head"]):
            raise ValueError("候选引用与原记录不符。")
    calls, checks = list(st["calls"]), list(st["checks"])
    if (not 4 <= len(calls) <= 7 or not 2 <= len(checks) <= 4
            or st["attempt"] > 1 + contract["profile"].get("rework", 1)):
        raise ValueError("验收次数不符。")

    def receipt(role, head=None):
        item = calls.pop(0)
        path = f"{len(st['calls'])-len(calls)}-{role}.json"
        raw = records.read(folder / path)
        data = json.loads(raw)
        if (item["role"] != role or item["log"] != path or item["digest"] != autonomy.digest(raw)
                or item["input"] != data["input"] or item["decision"] != data["reply"]["decision"]):
            raise ValueError("缺岗位回执。")
        reply = data["reply"]
        commission_ai.validate(role, reply, head or reply.get("head"))
        return reply

    if receipt("plan")["decision"] != "proceed":
        raise ValueError("无方案。")
    for attempt in (1, 2):
        if receipt("develop")["decision"] != "deliver":
            break
        review = receipt("review")
        head = review["head"]
        if review["decision"] == "revise":
            continue
        if review["decision"] != "pass":
            break
        for stage in ("gate", "accept"):
            test = checks.pop(0)
            path = f"{stage}-{attempt}.log"
            raw = records.read(folder / path)
            if (test["log"] != path or test["head"] != head or not raw.startswith("HEAD=" + head + "\n")
                    or test["digest"] != autonomy.digest(raw) or stage == "gate" and test["exit"] != 0):
                raise ValueError("缺独立测试原件。")
        verdict, result = commission_gate.verdict(head, test["exit"], raw)
        if verdict == "revise":
            continue
        final = receipt("accept", head)
        if final["decision"] == "revise":
            continue
        if (final["decision"] == "pass" and not calls and not checks and head == proof["head"]
                and st["attempt"] == attempt):
            preview = None
            if "preview" in test or "preview" in proof:
                preview = commission_gate.preview_path(folder, head)
                if (test["preview"] != proof["preview"]
                        or hashlib.sha256(commission_gate.read_preview(preview)).hexdigest() != test["preview"]):
                    raise ValueError("本机预览与受测版本不符。")
            return result, final["summary"], preview
        break
    raise ValueError("独立验收链不完整。")


def inspect(name, job, st):
    info = job["commission"]
    contract = st["commission"]
    if (info["hash"] != autonomy.digest(contract) or job["key"] != contract["source"]["key"]
            or job["row_key"] != contract["source"]["row"] or st["work"]["key"] != job["key"]
            or info["base"] != contract["base"] or info["ref"] != contract["source"]["ref"]
            or info["task"] != name or job["home"] != contract["owner"] or job["branch"] != contract["branch"]
            or job["action"] != "develop" or job["version"] != contract["source"].get("fingerprint" if "project" in job else "version")
            or "project" in job and (job["project"] != contract["policy"] or job["record"] != contract["source"]["rid"]
                                     or job["number"] != contract["source"]["ref"] or job["receipt"].get("status") != "sent")):
        raise ValueError("交接原件不符。")


def display(wf, job, row):
    try:
        name = records.label(job["commission"]["task"])
        folder = wf.STATE / name
        st = json.loads(records.read(folder / "state.json"))
        inspect(name, job, st)
        c = st["commission"]
        budget = c["profile"].get("rework", 1)
        info = [f"原单 {c['source']['ref']} · 只交本地候选",
                "文件范围 · " + "、".join(c["profile"]["files"]),
                f"调用 {len(st['calls'])}/{4 + budget*3} · 返工 {max(0, st.get('attempt', 1)-1)}/{budget} · 上限 {c['profile']['minutes']} 分钟",
                "原件与检查日志 · " + str(folder)]
        if row["phase"] == "delivered":
            if row["rev"] != st["work"]["rev"]:
                raise ValueError
            result, summary, preview = complete(wf, name, st)
            if preview:
                info.insert(1, "本机预览 · " + str(preview))
            info.extend(["独立测试 · " + " ".join(result.split()), "产品验收 · " + " ".join(summary.split())])
            row.update(status="已交候选", summary=" ".join(summary.split())[:300])
        elif row["phase"] == "doing":
            if (row["rev"] != st["work"]["rev"] or st["phase"] in wf.ENDED
                    or work_process.supervisor(name, st) is not True or (folder / "stop").exists()):
                raise ValueError
            info.append("停止本次委托 · wf stop " + name)
        # Only this bounded contract assigns handback to the assistant. Its
        # 'owner' field is a checkout path, never a role or a grant.
        if row["phase"] in ("doing", "blocked", "delivered") and row["rev"] == st["work"]["rev"]:
            row["responsible"] = "助理"
        # The shift revision also covers dependencies and policy. Compare like with
        # like in the panel, without changing the recorded revision or receipt.
        row.update(commissionTask=name, version=c["source"].get("fingerprint", row["version"]))
        row["details"].extend(info)
    except (*records.ERRORS, IndexError):
        row.update(status="结果待核", phase="uncertain", attention=True, closed=False, responsible="",
                   summary="原委托与进程、候选或回执不一致。", next="检查原件，不重派或据此签收。",
                   details=["历史记录仅供核对，原始交接单保留在 " + str(records.file(wf.STATE, job["key"]))])
    return row


def message(wf, name, st):
    """Status and wait must not replay a stale success string from state.json."""
    try:
        job = records.load(wf.STATE, st["work"]["key"])
        inspect(name, job, st)
        last = job["events"][-1]
        caption = f"{name} · job:{job['key']} · "
        if last["phase"] == "delivered":
            if last["rev"] != st["work"]["rev"]:
                raise ValueError
            _, summary, preview = complete(wf, name, st)
            message = caption + "已交本机候选 " + st["tested_head"] + " · " + " ".join(summary.split())[:300]
            return message + ("\n本机预览 · " + str(preview) if preview else "")
        if last["phase"] == "doing" and (st["phase"] in wf.ENDED or last["rev"] != st["work"]["rev"]
                or work_process.supervisor(name, st) is not True or (wf.STATE / name / "stop").exists()):
            raise ValueError
        return caption + " · ".join([records.PHASES[last["phase"]], last["owner"], last["summary"], last["next"]])
    except (*records.ERRORS, IndexError):
        return f"{name} · 结果待核，检查原委托、进程、候选与验收原件，不重派或据此签收。"


def wait(wf, name):
    """Let a single caller follow a whole commission without relaying every stage."""
    while True:
        with wf.lock("start", create=False):
            st = wf.load(name)
            if st.get("phase") in wf.ENDED or work_process.supervisor(name, st) is not True:
                print(message(wf, name, st))
                return
        time.sleep(wf.POLL)
