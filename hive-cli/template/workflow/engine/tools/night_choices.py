"""值守员的请示与交接。决定和接管只能收窄当班权限。"""
import secrets

import night_assist
from records_common import die

MODES = {"autonomous": "自动值班", "assisted": "协同值班"}
CONTACTS = {"batch": "集中问", "immediate": "随时问", "handoff": "要问的先记着"}


def arguments(cmds, begin, scan):
    status = cmds.add_parser("status")
    status.add_argument("--brief", action="store_true", help="直接读本机交接摘要")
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
                           ("takeover", "本人单独接回一项"), ("release", "本人明确交回，重新核权"),
                           ("resume", "按本班答复续原任务，不接管旧班任务")):
        sub = cmds.add_parser(cmd, help=help_text)
        sub.add_argument("shift")
        sub.add_argument("key")
        if cmd in ("ask", "release"):
            sub.add_argument("rev")
        if cmd == "ask":
            sub.add_argument("--question", required=True)
        if cmd in ("answer", "resume"):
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
    if key in pending:
        if pending[key]["question"] != question:
            die("已有待答问题，不能覆盖。先核对原决定")
        return
    pending[key] = dict(question=question, id=secrets.token_hex(8), rev=shift["seen"].get(key),
                        record=shift.get("queue", {}).get(key, {}).get("record"))


def refresh(shift, items):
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
                return f"{original} {message}" + (f" · {item['question']}" if status == "pending" else "")
    return ""


def visible(shift, items):
    """仅改变展示。保留表上原 rev，写入前另核最新决定。"""
    result = {}
    for key, item in items.items():
        rid = item.get("record") or item.get("row", {}).get("record_id")
        if why := barrier(shift, key, rid):
            item = {**item, "action": "hold", "reason": why}
        elif shift.get("mode") == "assisted" and item.get("kind") == "bug" and item["action"] == "verify":
            item = {**item, "reason": item["reason"] + "。影响小、改法明确就直接修并报结果，有取舍先问本人"}
        result[key] = night_assist.visible(shift, key, item)
    return result
