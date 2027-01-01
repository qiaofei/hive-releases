"""助理只在新开的自动班里接本人的待办和调研。接手和本地交付各核一次原单。"""
import re

import night_level as levels
from lark_common import plain
from needs_identity import state
from records_common import die

FIELDS = {"待办": {"标题", "内容", "期望交付", "交付结果"}, "调研": {"题目", "结论"}}
LIMIT = "只交本地成果和依据，不写表、不代签、不对外发送。需本人决定用 ask 停这一项。"


def policy(shift):
    # 升级前已开的班没有接手记录，仍照旧值守。
    return {**shift["policy"], "assist": "assistance" in shift and shift.get("mode") == "autonomous",
            "auto": shift.get("mode") == "autonomous" and shift["policy"].get("auto", False)}


def screen(kind, row, key, unique, columns):
    todo = kind == "待办"
    if not unique or not re.fullmatch(r"DB-\d+" if todo else r"DY-\d+", key):
        return "hold", "编号不规范或重复，先核对原单"
    if not FIELDS[kind] <= columns:
        return "hold", "缺少核对交付所需的列，先核对原表"
    if state(kind, row) != ("待办" if todo else "待调研") or row.get("交付结果" if todo else "结论"):
        return "follow", "已在办或有结果，只核进度，不重复接手或代签"
    if "Hive 跨人交办" in plain(row.get("内容")) or re.search(r"(?m)^Hive [0-9a-f]{16}\b", plain(row.get("验收证据"))):
        return "follow", "已有跨人交办，沿原委托查进度"
    for field in (("标题", "期望交付") if todo else ("题目",)):
        if plain(row.get(field)).strip().casefold() in ("", "-", "待定", "待确认", "无", "tbd", "todo"):
            return "hold", f"{field}不明确，待本人补充"
    return "assist", "助理先核目标、前置和在途工作，能独立完成再接手。" + LIMIT


def visible(shift, key, item):
    if item["action"] != "assist":
        return item
    if shift.get("mode") != "autonomous" or (shift.get("level") or 0) < levels.WAY or shift.get("failed"):
        return {**item, "action": "prepare", "reason": "暂停自动接手，等待重新查表核权"}
    ticket = shift.get("assistance", {}).get(key)
    if not ticket:
        rid = item.get("record") or item.get("row", {}).get("record_id")
        if any(t["record"] == rid for t in shift.get("assistance", {}).values()):
            return {**item, "action": "hold", "reason": "接手后原单改了编号，先核对原委托"}
        return item
    if ticket["rev"] != (item.get("rev") or shift["seen"].get(key)):
        return {**item, "action": "hold", "reason": "接手后原单变了，核对已有成果，需要重办请本人接回再交回"}
    if ticket.get("result"):
        return {**item, "action": "delivered", "reason": "助理已交本地成果，勿重复办理"}
    return {**item, "action": "assisting", "reason": "助理已接手，核对进度后沿原委托接续。" + LIMIT}


def record(shift, args, current, level, at):
    """在班次锁内核对最新授权和接手记录。原行版本已含 record_id 和办理范围。"""
    key, rev = args.key, args.rev
    if (shift.get("failed") or shift["seen"].get(key) != rev or key in shift["uncertain"]
            or shift["queue"][key]["action"] != "assist" or not policy(shift)["assist"]
            or (level or 0) < levels.WAY or shift["scope"]["readonly"]):
        die("本班授权或原单已变化，先重新查表")
    tickets = shift["assistance"]
    rid = current["row"]["record_id"]
    if any(other != key and old["record"] == rid for other, old in tickets.items()):
        die("原单改了编号，先核对助理已有的委托")
    ticket = tickets.get(key)
    event = dict(at=at, key=key, rev=rev, action=args.cmd, evidence=args.evidence.strip())
    if args.cmd == "assist":
        if ticket:
            die("助理已接手过此项，核对原委托，不重复接手")
        tickets[key] = dict(rev=rev, record=rid, shift=shift["shift"], at=at, basis=event["evidence"])
    else:
        if not ticket or ticket["rev"] != rev or ticket.get("result") or not args.text.strip():
            die("需要同一版未交付的接手记录和非空成果")
        ticket.update(result=args.text.strip(), evidence=event["evidence"], delivered=at)
        event.update(result=ticket["result"])
    shift["journal"].append(event)
    return dict(key=key, action=args.cmd, limit=LIMIT, ticket=tickets[key])
