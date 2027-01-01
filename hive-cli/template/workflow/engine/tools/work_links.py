"""Existing execution receipts as read-only Work steps. Never start or resume a provider here."""
import re

import work_records as records
import work_sources as sources
from work_plan import delivery, require, string
from work_store import append


def steps(work):
    return [s for s in work["steps"] if s["kind"] == "record"]


def snapshot(wf, extra=None, linked=()):
    cycles = {s["record"]: s.get("cycle", "") for s in linked}
    kinds = {key.partition(":")[0] for key in cycles} if linked else None
    rows, _ = sources.collect(wf, with_duty=True, cycles=cycles, kinds=kinds)
    result = {row["id"]: row for row in rows}
    # Upgrade receipts live in the plugin. Only the worker can provide them.
    if extra and isinstance(extra, dict) and str(extra.get("id", "")).startswith("upgrade:"):
        result[extra["id"]] = extra
    return result


def generation(row):
    # A later booking on the same original may reuse its job key. QA's "latest"
    # moves to another run. Never sign the new run as if it were the old one.
    return row.get("cycle") or row.get("rev", "").partition(".")[0]


def group(rows):
    """One CLI entry per Work. Keep any action needed on the original visible."""
    owned = {}
    for w in rows:
        if not w.get("flow") or w["phase"] in ("cancelled", "archived"):
            continue
        for key in w.get("records", []):
            ref = (key, w.get("cycles", {}).get(key, ""))
            if ref not in owned or not w["closed"]:
                owned[ref] = w
    visible = []
    for row in rows:
        owner = owned.get((row["id"], generation(row)))
        if not owner or owner["closed"] and (row["attention"] or not row["closed"]):
            visible.append(row)
        elif row["attention"] and not owner["attention"]:
            owner.update(attention=True, next=(row["id"] + " · " + (row.get("ask") or row["next"] or row["status"]))[:360])
    return visible


def bind(wf, db, work, data):
    linked = steps(work)
    if not linked:
        return
    rows = snapshot(wf, data.get("upgrade"))
    seen = set()
    for s in linked:
        key = s["record"]
        require(key not in seen, "同一份执行记录只需关联一次")
        seen.add(key)
        row = require(rows.get(key), "找不到原执行记录，请刷新并核对编号")
        require(not s.get("cycle") or s["cycle"] == generation(row), "执行轮次已变，请刷新核对，未关联其他轮次")
        require(not row.get("home") or row["home"] == str(wf.ROOT), "请回到原工作区关联执行记录")
        require(not row.get("staged"), "请关联该阶段的原委托")
        require(not key.startswith("qa:") or row.get("cycle"), "尚未取得本轮质检编号")
        s.update(cycle=generation(row), label=row["kind"], owner=row.get("handler") or row.get("owner") or row["kind"])
        if not s["goal"]:
            s["goal"] = row["title"]
        if re.fullmatch(r"job:desk-[0-9a-f]{20}", key):
            if data.get("booking"):
                require(data["booking"] == dict(key=key[4:], rev=row["rev"]) and row["phase"] == "dispatch",
                        "执行委托已变化，请查看原记录")
            # An active booking already has a single stable original. Retain its
            # claim while the provider hands back and the person checks the result.
            if not work.get("sourceKey") and not row["closed"]:
                work.update(sourceKey=key[4:], workRow=row.get("workRow", ""))
        if key.startswith("dev:") and row.get("workId") and not work.get("sourceKey") and not row["closed"]:
            work["sourceKey"] = row["workId"].removeprefix("job:")
        append(work, "link", "关联原执行记录 · " + key, step=s, actor="本人")
    # The writer transaction serializes competing links across Orca workspaces.
    for ref, owner in db.execute("""SELECT json_extract(s.body,'$.record'),w.id FROM step AS s
                                JOIN work AS w ON s.work=w.id WHERE w.closed=0 AND w.id<>?""", (work["id"],)):
        require(ref not in seen, f"这份执行记录已有 Work {owner} 跟进，请查看原进展。")


def describe(s, row):
    if not row or generation(row) != s.get("cycle"):
        return dict(status="原记录待核", summary="未找到同一轮执行记录", next="查看原执行记录，不能以其他轮次代替。",
                    attention=True, closed=False)
    text = row.get("summary") or row["status"]
    state = dict(status=row["status"][:96], summary=text[:480], next=(row.get("next") or "")[:360],
                 owner=row.get("handler") or row.get("owner") or s["owner"],
                 attention=bool(row.get("attention")), closed=bool(row["closed"]))
    if row.get("phase") in ("stopped", "stuck", "blocked", "uncertain", "decision", "need_human"):
        state["attention"] = True
    if row["id"].startswith("goal:"):
        if row.get("phase") == "met" and not row["attention"]:
            state["closed"] = True  # Capture a verified milestone, never stop the observer.
        if row.get("phase") == "exhausted":
            state["attention"] = True
    if row.get("answer"):
        state["next"] = (row.get("ask") or state["next"])[:360]
    return state


def observe(wf, work, data, complete):
    waiting = [s for s in steps(work) if s["phase"] == "ready"]
    if not waiting:
        return
    rows = snapshot(wf, data.get("upgrade"), waiting)
    for s in waiting:
        key = s["record"]
        row = rows.get(key)
        # Queued development has no seq until first start. A resume preserves
        # seq while a newly created task reusing the name has a different one.
        if row and key.startswith("dev:") and not s.get("cycle") and generation(row):
            s["cycle"] = generation(row)
            append(work, "link", "已核对开工轮次 · " + key, step=s)
        value = describe(s, row)
        if value == s.get("observed"):
            continue
        s.update(observed=value, progress=value["summary"])
        msg = value["status"] + " · " + value["summary"]
        append(work, "observe", msg, step=s, actor=s["label"])
        if not value["closed"]:
            continue
        if row.get("phase") in ("cancelled", "dropped", "withdrawn", "refused", "reclaimed"):
            # A provider cancellation cannot be repackaged as successful evidence
            # or trigger a downstream step. A confirmed reclaim releases the source.
            work.update(end="cancelled", cancelReason=msg)
            for step in work["steps"]:
                if step["phase"] != "returned":
                    step["phase"] = "void"
            append(work, "cancel", msg, step=s, actor=s["label"])
            break
        failed = row.get("phase") == "closed"
        evidence = row.get("evidence") or key
        if isinstance(evidence, str):
            evidence = string(evidence[:500], 500)
        gap = value["next"] or "请核对原件和处置结果"
        output = delivery(dict(summary=msg, verification=dict(summary="已核对原记录状态 · " + key, evidence=evidence),
                               gaps=[gap] if value["attention"] or failed else []))
        complete(work, s, output, s["label"])
