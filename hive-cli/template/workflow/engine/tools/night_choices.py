"""项目助理的请示与交接。决定和接管只能收窄当班权限。"""
import secrets

import night_assist
from records_common import die

MODES = {"autonomous": "自动值班", "assisted": "协同值班"}
CONTACTS = {"batch": "集中问", "immediate": "随时问", "handoff": "要问的先记着"}


def arguments(cmds, begin, scan):
    status = cmds.add_parser("status")
    output = status.add_mutually_exclusive_group()
    output.add_argument("--brief", action="store_true", help="直接读本机交接摘要")
    output.add_argument("--with-brief", action="store_true", help="在同一次状态读取中附上交接摘要")
    status.add_argument("--shift", help="按班号查看已归档的交接记录")
    for parser in (begin, scan):
        parser.add_argument("--mode", choices=MODES, help="assisted 协同值班，小修直接做，遇取舍先问。autonomous 自动值班，按授权修到 PR")
    begin.add_argument("--reserve", nargs=2, action="append", metavar=("编号", "待决定的问题"))
    mode = cmds.add_parser("mode", help="切换请示方式，保留原权限、待定事项和交班时间")
    mode.add_argument("shift")
    mode.add_argument("mode", choices=MODES)
    for parser in (begin, mode):
        parser.add_argument("--contact", choices=["batch", "immediate"], help="协同值班有取舍就问（immediate），约好集中问用 batch")
    for cmd, help_text in (("ask", "该事项等待决定"), ("answer", "按问题号记录本人决定"),
                           ("restore-advice", "仅本人亲自操作，答复并重扫后单独恢复本次合并提示"),
                           ("takeover", "本人单独接回一项"), ("release", "本人明确交回，重新核权"),
                           ("resume", "按本班答复续原任务，不接管旧班任务")):
        sub = cmds.add_parser(cmd, help=help_text)
        sub.add_argument("shift")
        sub.add_argument("key")
        if cmd in ("ask", "release", "restore-advice"):
            sub.add_argument("rev")
        if cmd == "ask":
            sub.add_argument("--question", required=True)
        if cmd == "answer":
            sub.add_argument("--resume-merge-advice", metavar="HEAD", help="兼容旧参数，只核对并记录提交号。恢复提示需本人另行执行 restore-advice")
        if cmd == "restore-advice":
            sub.add_argument("--head", required=True, help="原交件的完整提交号")
        if cmd in ("answer", "resume", "restore-advice"):
            sub.add_argument("decision", help="本班问题号")
        if cmd in ("answer", "release"):
            sub.add_argument("--quote", required=True, help="本人的原话")


def preference(args):
    mode = args.mode or "autonomous"
    if mode == "autonomous" and args.contact:
        die("自动值班要问的先记着。随时问或集中问请用 assisted")
    return dict(mode=mode, contact=args.contact or ("immediate" if mode == "assisted" else "handoff"))


def ask(shift, key, question):
    question = question.strip()
    if not key.strip() or not question:
        die("编号和问题都要写清楚")
    if key in shift.get("taken", {}):
        die("本人已接回此项")
    pending = shift.setdefault("pending", {})
    old, record = pending.get(key, {}), shift.get("queue", {}).get(key, {}).get("record")
    if old.get("question") == question:
        return
    if old.get("record") not in (None, record):
        die("编号与原行不符，先核对原表，不能换掉原来的问题")
    pending[key] = dict(question=question, id=secrets.token_hex(8), rev=shift["seen"].get(key), record=record,
                        **{k: old[k] for k in ("recheck",) if k in old})


def carry(shift):
    """待答原件跨班，随问题保留同一原行上已核实的否决，不继承交件或合并建议。"""
    pending = dict(shift.get("pending", {}))
    for name, decision in shift.get("deliveries", {}).items():
        if not decision.get("expired"):
            continue
        job = shift["tasks"][name]
        key = job["key"]
        entry = pending.get(key)
        if entry and entry.get("record") and entry["record"] == job.get("record"):
            cause = dict(code=decision["code"], reason=decision["reason"], expired=True)
            pending[key] = dict(entry, recheck=cause)
    return {**shift, "pending": pending}


def settle(shift, busy):
    """本人答的时候那件还在跑的，停下来才算销掉。"""
    for key in [k for k, e in shift.get("pending", {}).items() if e.get("said") and k not in busy]:
        del shift["pending"][key]


def refresh(shift, items, whole=lambda key: False):
    # 查的是全部，原行却不在清单里：本人自己收了、回了、作废了或改派了，没什么可再问。编号换了行的照旧留着核对。
    rows = {item["row"]["record_id"] for item in items.values()}
    for key in [k for k, e in shift.get("pending", {}).items()
                if e.get("record") and e["record"] not in rows and k not in items and whole(k)]:
        del shift["pending"][key]
    # 新班预留项首次扫描才有原行。旧版队列没有 record，只能按原 rev 补认一次。
    for status in ("pending", "taken"):
        for key, entry in shift.get(status, {}).items():
            item = items.get(key)
            rid = item["row"]["record_id"] if item else None
            if not entry.get("record") and rid:
                if entry.get("rev") and entry["rev"] != item["rev"]:
                    continue
                entry["record"] = rid
            # 改号或复用时保留原行的阻塞，不把替换行的版本绑给原问题。
            rev = item["rev"] if rid and entry.get("record") == rid else None
            if status == "pending" and entry["rev"] != rev:
                entry.update(id=secrets.token_hex(8), rev=rev)


def barrier(shift, key, record=None):
    for status, message in (("taken", "本人已接回，核对在途结果，不再派工"), ("pending", "待本人决定")):
        for original, item in shift.get(status, {}).items():
            if original == key or record and record == item.get("record"):
                if original != key or record and item.get("record") and record != item["record"]:
                    return f"{original} 编号与原行不符，保留阻塞，先核对原表"
                if status == "pending" and item.get("recheck"):
                    message = "原问题待重核"
                return f"{original} {message}" + (f" · {item['question']}" if status == "pending" else "")
    return ""


def visible(shift, items):
    """仅改变展示。保留表上原 rev，写入前另核最新决定。"""
    result = {}
    for key, item in items.items():
        rid = item.get("record") or item.get("row", {}).get("record_id")
        if why := barrier(shift, key, rid):
            item = {**item, "action": "hold", "reason": why}
            pending = shift.get("pending", {}).get(key, {})
            if rid and pending.get("record") == rid and (cause := pending.get("recheck")):
                others = [b for b in item.get("blockers", []) if b["code"] != cause["code"]]
                item.update(reason=cause["reason"], blockers=[cause, *others])
        elif shift.get("mode") == "assisted" and item.get("kind") == "bug" and item["action"] == "verify":
            item = {**item, "reason": item["reason"] + "。影响小、改法明确就直接修并报结果，有取舍先问本人"}
        result[key] = night_assist.visible(shift, key, item)
    return result
