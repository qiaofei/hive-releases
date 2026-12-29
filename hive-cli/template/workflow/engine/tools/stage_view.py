"""Join only explicitly bound local records. Preserve native detail queries and the original evidence."""
import argparse

import handoff
import stage_checks as checks
import work_process
import work_records as records
import work_stage as stage


def display(wf, job, row):
    entry = job["stage"]
    plan, attempts = entry["plan"], entry["attempts"]
    number = len(attempts)
    attempt, name = attempts[-1], plan["task"]
    lead = "技术负责人协调依赖" if plan["lead"] else "接单人直派"
    lines = [f"产品定案 · {attempts[0]['evidence']}", f"实现 · {lead} · planner 串行调度"]
    if plan["auto"]:
        lines.append("预授权一次修复 · 仅限同版实测明确定位的原实例")
    parts = []
    for part in plan["parts"]:
        role = plan["roles"][part["role"]]
        parts.append(dict(part, version=role["version"]))
        lines.append(f"{role['name']} {part['id']} · {', '.join(part['scope'])} · {role['card']}@{role['version'][:10]}")
    for item in attempts:
        if item.get("fix"):
            lines.append(f"第 {item['round']} 轮 · 按预授权退给 {item['fix']} · {item['evidence']}")
        if "head" in item:
            lines.append(f"第 {item['round']} 轮本机候选 · {item['head']} · {item['log']}")
            for instance, ids in item["changes"].items():
                lines.append(f"{instance} · " + "、".join(ids))
    detail = dict(task=name, lead=plan["lead"], dispatcher=plan["dispatcher"], parts=parts, round=number,
                  roles=plan["roles"], autoRepair=plan["auto"],
                  candidate=attempt.get("head", ""), lines=lines, links=[])
    row.update(responsible=plan["responsible"], stage=detail, stageLabel=f"实现 · 第 {number} 轮")
    try:
        st = checks.state(wf, name)
        stage.linked(wf, job, st)
        row["stageTask"] = name
        detail["links"].append("dev:" + name)
        checks_now = {}
        for key, item in checks.read(wf, job).items():
            if not checks.matching(job, item):
                continue
            ref = f"team:{job['key']}/{key}"
            detail["links"].append(ref)
            for event in [*item["history"], item]:
                handoff.check_round(event)
                stage.require(checks.matching(job, event))
                version = event["version"]
                n = version["attempt"]
                stage.require(1 <= n <= number and version["head"] == attempts[n-1]["head"])
                reply = event.get("reply") or {}
                label = checks.LABEL.get(event.get("role"), key)
                if event["round"] > 1:
                    label += f" · 第 {event['round']} 次查证"
                lines.append(f"第 {n} 轮 · {label} · {handoff.PHASES[event['phase']]} · {ref} · "
                             + " · ".join(filter(None, [event.get("by"), reply.get("result"), reply.get("evidence")])))
                if rid := reply.get("run"):
                    stage.require(checks.test_index(wf, rid, version["head"], event["phase"]) == reply["proof"])
                    detail["links"].append("test:" + rid)
            if item.get("role") and item["version"]["attempt"] == number:
                checks_now[item["role"]] = item
        if row["closed"]:
            if row["phase"] == "delivered":
                stage.require(checks_now.keys() == checks.LABEL.keys()
                              and all(v["phase"] == "verified" for v in checks_now.values()))
            row.update(stageLabel="已接回" if row["phase"] == "reclaimed" else "已交本机候选")
        elif st["runtime_id"] != wf.task_runtime(st):
            row.update(status="沿用开工版本", handler="", attention=True, next="回原委托的开工版本核实进展，勿重派。")
            row["details"][:0] = lines
            return
        else:
            stage.current(wf, job, st)
        if row["phase"] == "doing":
            if st["phase"] in wf.ENDED or work_process.supervisor(name, st) is not True:
                row.update(status="分工已停，待核对", handler="", attention=True, next="查原开发副本和执行者，勿重派。",
                           summary=" ".join((st.get("said") or row["summary"]).split())[:240])
        elif row["phase"] == "waiting":
            checks.candidate(wf, job, st)
            row.update(stageLabel=f"验证 · 第 {number} 轮", status="候选待验证")
            row["handler"] = "、".join(plan["roles"][role]["name"] for role, v in checks_now.items()
                                      if v["phase"] == "taken")
            bad = next((v for v in checks_now.values() if v["phase"] == "failed"), None)
            if bad:
                repair = number <= plan["rework"]
                row.update(status="验证未通过", attention=True, summary=bad["reply"]["result"],
                           next="建议退回原实现，需明确授权，不自动返工。" if repair else "返工额度已用完，交回原负责人决定。")
            elif any(v["phase"] in ("missing", "withdrawn", "charging") for v in checks_now.values()):
                row.update(status="验证缺证", attention=True, next="核实原件和在途回执，勿重派。")
            elif all(checks_now.get(r, {}).get("phase") == "verified" for r in checks.LABEL):
                checks.accept(wf, job, st, original=False)
                row.update(status="待交回", handler=plan["responsible"], next="交回本机候选，保留本人签收。")
    except (*records.ERRORS, argparse.ArgumentTypeError, IndexError):
        detail["links"].clear()
        row.pop("stageTask", None)
        row.update(status="分工待核", attention=True, handler="", next="核对原委托、受测提交和在途回执，勿重派。")
    row["details"][:0] = lines


def connect(rows):
    by_id = {r["id"]: r for r in rows}
    for job in rows:
        for ref in job.get("stage", {}).get("links", ()):
            if item := by_id.get(ref):
                item["stageJob"] = job["id"]
