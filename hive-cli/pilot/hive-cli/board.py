"""Project the CLI's records into views. A row can belong to several views."""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from urllib.parse import urlencode

from template.workflow.engine.tools.hive_schema import BUG, CHAIN, HANDED_IN, NEEDS, REQUIRED, SOURCES, STUDY, TALK, TITLE, TODO

DONE = {"已验收", "不做", "已完成", "已取消", "关了", "已修", "不修", "有结论", "不查了", "做成"}
# Only show these fields. Extra project columns, screenshots and user profiles stay out of the frame.
DETAILS = ("内容", "原话", "现状", "期望交付", "交付结果", "回复", "验收场景", "还差什么", "前置", "怎么做",
           "任务", "进度", "PR", "验收证据", "复核人", "复测", "处理去向", "严重度", "优先级", "模块",
           "现状与差距", "做成的样子", "材料", "结论", "备注", "来源", "代码依据", "版本", "计划开始", "计划完成", "截止日期")
REF = {"版本": r"NO\.\d+", "需求池": r"NO\.\d+", TODO: r"DB-\d+", TALK: r"R-\d+", BUG: r"\d+",
       CHAIN: r"S\d+", STUDY: r"DY-\d+"}


BUG_STATES = ("新", "已排", "待验收", "重开", "已修", "不修")
RANK = {"高": 0, "中": 1, "低": 2}
# A requirement in these is under way. The engine takes it to a later version only after it is back to 已确认.
UNDER_WAY = ("进行中", "阻塞", "待测试", "验收未过")
HALF = "从需求池挪了一半"
# What a row in 待办 or 沟通 may carry and still have nothing said in it: defaults, dates and who it is for.
CARRIES = {TODO: {"状态", "优先级", "负责人", "提出人", "截止日期", "完成日期"}, TALK: {"状态", "类型", "给谁", "提出人"}}
KEPT_BY_LARK = {"auto_number", "created_at", "updated_at", "created_by", "updated_by", "formula", "lookup", "button"}
# A 催办 names the record it is about at the start of its title.
CHASE = re.compile(r"(?:请跟进 )?(#\d+|(?:DB-|NO\.|R-)\d+)(?!\d)")


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def chain_version(raw):
    # Inserting a requirement changes the reverse link. That is not a change of identity or scope.
    return digest(*(raw.get(k) for k in ("record_id", "编号", "链路", "模块", "牵头人", "阶段")))[:20]


def row_key(base, table, rid):
    """Which record this is, whatever its cells say. What changed in it is checked when something is written."""
    return digest(base, table, rid)[:32]


def day(value, zone):
    if not value:
        return ""
    try:
        if isinstance(value, (float, int)) or str(value).isdecimal():
            return datetime.fromtimestamp(int(value) / 1000, zone).date().isoformat()
        dt = datetime.fromisoformat(str(value))
        return (dt.astimezone(zone) if dt.tzinfo else dt).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def linked(tables):
    """Every record that another one points at. Some links only show on the side they were made from."""
    return {x["id"] for rows in tables for raw in rows for cell in raw.values() if isinstance(cell, list)
            for x in cell if isinstance(x, dict) and "id" in x}


def complete(manifest):
    """Lark sent every column of every row."""
    return manifest.get("query_context") == {"field_scope": "all_fields", "record_scope": "all_records"}


def deletable(cli, table, raw, actor, manifest, tied):
    """Nobody wrote anything in this row and it is this person's alone, so deleting it loses nothing.
    Whatever is not known to be harmless keeps the row: a column of the project's own, a zero, a column that was not read."""
    columns = manifest.get("columns", {})
    if (table not in CARRIES or not complete(manifest) or raw["record_id"] in tied
            or raw.keys() - {"record_id"} != columns.keys() - {"record_id"}
            or "field_id" in columns.get("record_id", {})):  # A column of that name would hide which record this is.
        return False
    ref = cli.plain(raw.get("编号")).strip()
    names = {s.strip().casefold() for s in re.split(r"[,，、]", native_owner(cli, table, raw)) if s.strip()}
    made = cli.author(cli.plain(raw.get("提出人"))) == actor
    # A 沟通 to several people, or to nobody in particular, is everyone's.
    mine = names == {actor} or made and (table == TODO or len(names) == 1)
    said = (cell for key, cell in raw.items() if key not in CARRIES[table] | {"record_id", "编号"}
            and columns[key].get("field_type") not in KEPT_BY_LARK)
    empty = lambda cell: cell is None or cell is False or cell == [] or isinstance(cell, str) and not cell.strip()
    return (mine and cli.state(table, raw) not in DONE and (not ref or bool(re.fullmatch(REF[table], ref)))
            and all(map(empty, said)))


def tested(cli, raw):
    """Somebody other than the one who did it has tested it, so it waits for a person's word."""
    step = cli.phase(raw)
    # Engines before 15.17 only trust a line they wrote themselves, and call evidence a person filled in 待核对.
    return step == "等人收" or (step == "待核对" and not hasattr(cli, "turn")
                              and all(cli.plain(raw.get(c)).strip() for c in ("验收证据", "复核人")))


def need_states(state, cell, own, this, past, passed):
    """A requirement's own part of next_states(). passed: it has been tested."""
    if not cell("负责人") and not passed:
        return {"已确认": False}  # Anyone may take it.
    if not own:
        return {"已验收": False, **({} if past else {"验收未过": True})} if passed else {}
    if state in DONE:  # The engine takes a closed one back into work, never straight to 待验收.
        return {"进行中" if state == "已验收" else "已确认": False}
    to = {}
    if not past and state in ("", "待确认", "进行中", "阻塞"):
        to["已确认"] = False
    if state == "已确认":
        to["待确认"] = False
    if this:
        if state in ("已确认", "阻塞", "待测试", "验收未过"):
            to["进行中"] = False
        if state in ("已确认", "进行中", "验收未过"):
            to["阻塞"] = True
        if state in ("待测试", "待验收"):
            to["验收未过"] = True
    # The owner's word is enough at any point, with a line on what was made unless a tester has left one.
    return {**to, "已验收": not cell("验收证据"), "不做": True}


def next_states(table, state, cell, own, made):
    """The states this person may change the record to, in the words of the table: {state: whether it needs a reason}.
    own: it is theirs to do. made: they asked for it. The engine checks each change again."""
    to = {}
    if table == TODO and state in DONE:
        to["进行中"] = False  # Reopening a closed item is different from rejecting a delivery.
    elif table == TODO and (own or made):
        if state in HANDED_IN:
            to["进行中"] = not own
        elif own:
            to["进行中" if state == "待办" else "待办"] = False
            if not made:
                to["待确认"] = not cell("交付结果")
        if made:  # The one who asked decides that it is done, whatever the other side has filled in.
            to["已完成"] = False
        to["已取消"] = False
    elif table == TALK:
        if own and cell("类型") == "提问" and state == "开着":  # also when it was reopened after a reply
            to["已回"] = True
        if made and state == "已回":
            to["开着"] = True
        if made or own and cell("类型") != "提问":
            to["关了"] = False
    elif table == BUG and state in DONE:
        to["重开"] = False
    elif table == BUG:
        # The one who fixed it does not call it fixed. The one who reported it may.
        if state in ("新", "重开"):
            to["已排"] = False
        if state != "待验收":
            to["待验收"] = False
        else:
            to["重开"] = True
        if made:
            to["已修"] = False
        to["不修"] = True
    elif table == CHAIN and own:
        to = {"线索": False, "待排": False, "在做": False, "做成": False, "搁置": True}
    elif table == STUDY and own:
        to = {"有结论": True, "不查了": True}  # 结论 also takes notes on the way, so it may already hold some.
    to.pop(state, None)
    return to


def chase(cli, raw):
    """(the record a 催办 is about, whom it asks), or None. Whoever has the record now may not be the one asked then."""
    about = CHASE.match(cli.plain(raw.get("标题")))
    if about and cli.one(raw.get("类型")) == "催办" and cli.state(TALK, raw) == "开着":
        return about[1], cli.plain(raw.get("给谁")).strip().casefold()


def owner_field(table):
    return {TALK: "给谁", CHAIN: "牵头人", BUG: "归属"}.get(table, "负责人")


def native_owner(cli, table, raw):
    return cli.plain(raw.get(owner_field(table))).strip()


def project_rows(project, tables, warnings):
    cli, actor = project.cli, project.actor.casefold()
    versions = cli.thisver(tables.get("版本", []))
    version = versions[0] if len(versions) == 1 else ""
    if "版本" in tables and not version:
        warnings.append("版本表没有唯一本版，请核对排期。")
    current = {r["record_id"] for r in tables.get("版本", [])
               if version and cli.one(r.get("排期")) == "本版" and cli.one(r.get("版本")) == version}
    counts = Counter(("需求" if t in NEEDS else t, cli.plain(r.get("编号")))
                     for t, rows in tables.items() for r in rows if not r.get("节点"))
    needs = [r for t in NEEDS for r in tables.get(t, []) if not r.get("节点")]
    # Moving one into a version builds the new row before it deletes the old. Where that stopped in between, the same
    # move again finishes it.
    twice = {ref: {t: r for t in NEEDS for r in tables.get(t, []) if not r.get("节点") and cli.plain(r.get("编号")) == ref}
             for (kind, ref), n in counts.items() if kind == "需求" and ref and n == 2}
    halves = {ref for ref, pair in twice.items() if len(pair) == 2 and cli.way(pair) == "版本"}
    unfinished = {cli.plain(r.get("编号")).strip() for r in needs if cli.state("版本", r) not in DONE}
    # The engine takes 已确认 as "ready to start", so it comes with 验收场景 here even on engines that do not ask for one yet.
    scened = {"已确认", *(new for new, cells in cli.NEEDS.items() if "验收场景" in cells)}
    later = sorted({cli.plain(r.get("版本")).strip() for r in tables.get("版本", [])
                    if cli.plain(r.get("排期")).strip() == "后续"} - {"", version})
    homes = {r["record_id"]: cli.plain(r.get("版本")).strip() for r in tables.get("版本", [])}
    members = {name.casefold() for name in project.owners or project.people}
    state_of = lambda table, raw: (cli.plain(raw.get("处理状态")).strip() or "新") if table == BUG else cli.state(table, raw)
    number = lambda table, raw: ("#" if table == BUG else "") + cli.plain(raw.get("编号")).strip()
    settled = {number(t, r): state_of(t, r) in DONE or t == TALK and state_of(t, r) == "已回"
               for t in (*NEEDS, TODO, BUG, TALK) for r in tables.get(t, [])}
    chased = {}  # What this person has asked others to move on, and the last day they did.
    for raw in tables.get(TALK, []):
        if (asked := chase(cli, raw)) and cli.author(cli.plain(raw.get("提出人"))) == actor:
            chased[asked] = max([chased.get(asked, ""), day(raw.get("日期"), project.zone),
                                 *re.findall(r"\d{4}-\d{2}-\d{2}", cli.plain(raw.get("备注")))])
    rows, history, tied = [], [], linked(tables.values())
    for table, records in tables.items():
        # The requester determines whether the same delivery button closes a todo or asks for confirmation.
        basis = ("提出人", "交付结果") if table == TODO else ("验收场景", "交付结果", "验收证据", "回复")
        for raw in records:
            def cell(key):
                return cli.plain(raw.get(key)).strip()

            ref = cell("编号")
            node = table == "版本" and bool(raw.get("节点"))
            kind = "节点" if node else "需求" if table in NEEDS else "Bug" if table == BUG else table
            state = state_of(table, raw)
            if node:
                state = "版本节点"
            owner = native_owner(cli, table, raw)
            names = {s.strip().casefold() for s in re.split(r"[,，、]", owner) if s.strip()}
            last = chased.get((number(table, raw), owner.casefold()), "")
            own = actor in names
            author = cli.author(cell("提出人"))
            made = author == actor
            title = cell(TITLE[table]) or cell("内容") or cell("期望交付") or "未填标题"
            blank = table in (TODO, TALK) and not any(cell(key) for key in ("标题", "内容", "期望交付", "交付结果", "回复"))
            missing_delivery = table == TODO and state in HANDED_IN and not cell("交付结果")
            rid = raw["record_id"]
            known = bool(re.fullmatch(REF[table], ref) and counts[("需求" if table in NEEDS else table, ref)] == 1)
            this = (table == "版本" and rid in current or
                    table == BUG and bool(version and cell("所属版本") == version) or
                    table == TODO and any(isinstance(x, dict) and x.get("id") in current
                                          for x in raw.get("版本里的需求") or []))
            category = "想法" if table == STUDY and cell("类型") == "提案" else kind
            if state in DONE and (own or made) and not node and table != CHAIN:
                # A receipt is read-only. It must never put an old action back on the live board.
                history.append(dict(key=row_key(project.base, table, rid), ref=("#" if table == BUG else "") + ref,
                                    kind=kind, category=category, state=state, title=title[:180], owner=owner, history=True,
                                    url=project.url + "?" + urlencode({"table": project.ids[table], "record": rid})))
            if not this and (node or state in DONE):
                continue
            past = table == "版本" and cell("排期") == "往期"
            # Which version it is in, for a requirement that is not in this one.
            place = "" if this or table not in NEEDS else "需求池" if table == "需求池" else cell("版本") or "没排版本"

            due = day(raw.get("截止日期") or raw.get("计划完成"), project.zone)
            late = bool(due and due < project.due_today and state not in DONE and not node and not place)
            groups = {}
            actions, intents, states, moves = [], [], {}, []
            role = cell("轮到谁") if table in (*NEEDS, TODO, BUG) and not node else ""
            note, asker, hint = "", "", ""
            if this:
                groups["version"] = "版本节点" if node else "关联待办" if table == TODO else "本版 Bug" if table == BUG else state or "未定状态"
            passed = table in NEEDS and not node and state == "待验收" and tested(cli, raw)
            if table in (*NEEDS, BUG, TODO) and hasattr(cli, "turn") and not node:
                role = cli.turn(table, state, state != "待验收" or table not in NEEDS or passed)
            if missing_delivery:
                role = ""  # It waits for the delivery, not for whoever checks it.
            if state not in DONE and not node:
                if blank:
                    title, note = "空行", "没写内容"
                    if own:
                        groups["mine"] = "待补内容"
                    if made and not own:
                        groups["sent"] = "待补内容"
                elif table == TALK:
                    typ = cell("类型")
                    about = CHASE.match(title) if typ == "催办" else None
                    if about and settled.get(about[1]):
                        continue  # What it asks for is done.
                    if cli.inbox(raw, actor) and (own or not made or state == "已回"):  # their own notice is not news to them
                        groups["mine"] = "等我看回复" if state == "已回" else "有人在催" if typ == "催办" else "等我回复" if typ == "提问" else "知会"
                        asker = author if state == "开着" else ""
                        if state == "已回" and made:
                            actions += ["close", "ask"]
                        elif names != {actor}:
                            hint = "这条不只发给你，关掉后别人也看不到，所以这里不给关。" if not made else ""
                        elif typ == "提问" and state == "开着":
                            actions.append("reply")
                        elif typ in ("催办", "知会"):
                            actions.append("close")
                    if made and not own and state == "开着":
                        groups["sent"] = "等对方回复" if typ == "提问" else "已发出"
                elif table == TODO:
                    pending = state in HANDED_IN
                    if made and not own:
                        groups["sent"] = ("待补交付" if missing_delivery else "等我确认" if pending
                                          else "待接手" if state == "待办" else "对方在办")
                    if missing_delivery:
                        note = "缺交付结果"
                        if own or made:
                            groups["mine"] = "待补交付"
                        if own:
                            actions.append("deliver")
                    elif pending and made:
                        groups["mine"] = "等我验收"
                        actions.append("accept")
                        if "备注" in raw:
                            actions.append("return")
                    elif pending and own:
                        groups["work"] = "等对方确认"
                    elif own and state in ("待办", "进行中"):
                        if state == "待办":
                            groups["mine"] = "我的待办"
                            actions.append("start")
                        else:
                            groups["work"] = "待办"
                            actions.append("deliver")
                        if late or due == project.due_today:
                            groups["mine"] = "到期和逾期"
                elif table == BUG:
                    fixed = state == "待验收"
                    if made and fixed:
                        groups["mine"], role = "修好了，等你看", ""
                        actions += ["accept", "return"]
                    elif own and state == "已排":
                        groups["work"] = "Bug"
                    elif own or not names and not fixed:  # Nobody has it yet, so it stays in view even when marked 已排.
                        groups["mine"] = "待复测" if fixed else "待处理 Bug"
                    elif made:
                        groups["sent"] = "我提的 Bug"
                    if (own or not names) and not fixed and cell("处理去向") in ("", "AI直接修"):
                        intents.append("fix")
                    if fixed and (own or made or not names):
                        intents.append("test")
                elif table in NEEDS:
                    if not past and (own and state in ("", "待确认") or known and not names and state in ("", "待确认", "已确认")):
                        actions.append("confirm")
                        if not cell("验收场景"):
                            note = "待补验收场景"
                    if past:
                        groups["version"] = "往期待验收"
                        if own:
                            groups["mine"] = "往期等我验收"
                    elif place and (own or known and not names and (table == "需求池" or cell("排期") == "后续")):
                        groups["mine"] = "以后的需求"
                    if this and state in ("进行中", "阻塞", "待测试", "待验收", "验收未过"):
                        groups["work"] = "受阻和退回" if state in ("阻塞", "验收未过") else "需求"
                    # Confirmed, but something it builds on is not finished yet.
                    before = [x for x in dict.fromkeys(re.findall(r"NO\.\d+", cell("前置"))) if x in unfinished and x != ref]
                    if this and state == "已确认" and before:
                        note = "等 " + "、".join(before)
                    if this and own:
                        if state in ("阻塞", "验收未过"):
                            groups["mine"] = "受阻和退回"
                        elif state == "已确认" and before:
                            groups["work"] = "等前置"
                        elif state in ("", "待确认", "已确认"):
                            groups["mine"] = ("到期和逾期" if late or due == project.due_today else
                                              "可开工" if state == "已确认" else "待确认需求")
                        if state in ("已确认", "验收未过"):
                            intents.append("develop")
                    if passed:
                        # The settings do not say who the product manager is, so it waits for everyone who can accept it.
                        if this:
                            groups["mine"] = "等我验收"
                        actions.extend(["accept"] if past else ["accept", "return"])
                    elif state in ("待测试", "待验收"):
                        phase = cli.phase(raw)
                        # 等装入 is how the engine checks a delivery, and its 状态 already says that it waits to be tested.
                        untested = phase in ("待测试", "等验收", "等测试") or state == "待测试" and phase == "等装入"
                        note = ("" if state == "待测试" else "待验收，还没测") if untested else phase
                        if this and (own or cell("复核人").casefold() == actor):
                            groups["mine"] = "待测试"
                            intents.append("test")
                elif table == CHAIN:
                    # What a user gets done end to end: where the project is heading, not a job on someone's list.
                    if cell("链路"):
                        groups["version"] = "链路"
                    if own:
                        intents.append("explore")
                elif own:
                    groups["mine"] = "调研"
                    intents.append("explore")

                if (not blank and len(names) == 1 and TALK in tables
                        and ("sent" in groups and groups["sent"] != "等我确认" and (table != TALK or typ == "提问")
                             # A colleague's requirement stays where it is. It can be nudged once it is late and theirs to move.
                             or table in NEEDS and late and not passed and not own)):
                    if not names <= members:
                        hint = f"{owner} 不在项目成员里，这里催不了，去飞书找本人。"
                    elif last != project.today:
                        actions.append("nudge")
                if late and groups.get("sent") in ("待接手", "对方在办", "待补交付"):
                    groups["sent"] = "逾期"
                alone = names == {actor} if table == TALK else own or table == BUG and not names
                if table in NEEDS:
                    states = need_states(state, cell, own, this, past, passed)
                    # The engine moves a tested or returned one into this version, but not out of it.
                    if own:
                        moves = ([version] if place and version else []) + [
                            v for v in later if v != place and state in ("", "待确认", "已确认", *UNDER_WAY)]
                    elif past and passed:
                        hint = "没过就去飞书排回本版。"  # Only its owner moves it.
                elif alone or made:
                    states = next_states(table, state, cell, alone, made)
                if states and (own or table not in NEEDS):
                    actions.append("state")
                if moves:
                    actions.append("later")
                if ("备注" in raw and table in (*NEEDS, TODO, TALK, BUG) and (own or made or table == BUG and not names)
                        and not missing_delivery):
                    actions.append("note")
            elif own and state in DONE and table in NEEDS and not node:
                states = need_states(state, cell, own, this, past, passed)
                actions.append("state")
            elif own and node:
                actions.append("state")  # Only its date.
            elif table in (TODO, BUG) and (own or made or table == BUG and not names):
                states = next_states(table, state, cell, own, made)
                actions.append("state")
            if not groups:
                continue
            handling = ""
            if not node:
                if table in NEEDS and ref in halves:
                    note, intents = HALF, []
                    actions, states, moves = (["later"], {}, [cell("版本")]) if own and table == "版本" else ([], {}, [])
                    hint = "" if actions else "点版本里那一行的「接着挪完」。" if own else f"要 {owner or '负责人'} 接着挪完。"
                elif blank:
                    # It has no words to go by, only its record id, so a missing number does not matter.
                    bare = deletable(cli, table, raw, actor, project.manifests.get(table, {}), tied)
                    actions, intents, states = ["delete"] if bare else [], [], {}
                    hint = "" if state in DONE else "要用就去飞书补上内容。" if bare else "去飞书补上内容，或在那边删掉。"
                elif not known or table in NEEDS and not set(NEEDS) <= tables.keys():
                    note, actions, intents = "编号缺失、重复或未核全", [], []
                elif "Hive 跨人交办" in cell("内容") or re.search(r"(?m)^Hive [0-9a-f]{16}\b", cell("交付结果") + "\n" + cell("验收证据")):
                    note, actions, intents = "旧插件交办", [], ["discuss", "inspect"]
                else:
                    # The same record can appear in multiple tabs. Its delegation scope follows
                    # the actual owner and stage, never the tab from which it was opened.
                    if state in DONE or "accept" in actions:
                        handling = "review"
                    elif names == {actor}:
                        handling = "work"
                    elif table == BUG and not names:
                        handling = "open"  # Theirs once they say that it is to be fixed.
                    else:
                        handling = "follow"
                    intents = ["discuss", "handle", "inspect", *intents]
            # A requirement of a later version is folded away, once it is known which one is the current. A 待办 never is:
            # most are due well before the version they prepare.
            shelf = place if version and groups.get("mine") == "以后的需求" and note != HALF else ""
            serves = "、".join(sorted({homes.get(x.get("id")) for x in raw.get("版本里的需求") or [] if isinstance(x, dict)}
                                     - {None, ""})) if table == TODO else ""
            fields = []
            for label in DETAILS:
                if label == "还差什么" and state == "已验收":
                    continue
                value = day(raw.get(label), project.zone) if label in ("计划开始", "计划完成", "截止日期") else cell(label)
                if value and (label != "原话" or len(title) > 120):
                    fields.append([label, value[:6000] + ("…（详见原单）" if len(value) > 6000 else "")])
            order = BUG_STATES if table == BUG else () if node else cli.STATUS["需求" if table in NEEDS else table]
            live = state not in DONE and bool(states)
            dated = ("计划完成" if table in NEEDS else "截止日期" if table == TODO else "") if live or node else ""
            # What is still open behind this one, shown before it is put off, dropped or called done: the requirements
            # that name it in 前置, or for a chain the ones that belong to it.
            behind = re.compile(re.escape(ref) + r"(?!\d)")
            waiting = [cli.plain(r.get("编号")) for r in needs if states and cli.state("版本", r) not in DONE and (
                       table in NEEDS and behind.search(cli.plain(r.get("前置"))) or
                       table == CHAIN and any(isinstance(x, dict) and x.get("id") == rid for x in r.get("链路") or []))]
            if not actions:
                states, moves = {}, []
            scene = [x for x in states if x in scened] if table in NEEDS and not cell("验收场景") else []
            rows.append(dict(key=row_key(project.base, table, rid), kind=kind, title=title[:180], category=category,
                             fingerprint=digest(raw)[:20], chainVersion=chain_version(raw) if table == CHAIN else "", linked=bool(cell("任务")),
                             # What a person goes by when they sign off, answer or send back.
                             basis=digest(*map(cell, basis))[:12],
                             ref=("#" if table == BUG else "") + ref, state=state, owner=owner, by=cell("提出人"),
                             due=due, late=late, role=role, note=note, groups=groups, actions=actions, intents=intents, handling=handling,
                             url=project.url + "?" + urlencode({"table": project.ids[table], "record": rid}),
                             fields=fields, table=table, rid=rid,
                             states=[x for x in dict.fromkeys([*([] if state in order else [state]), *order])
                                     if x == state or x in states] if states else [],
                             must=[x for x, reason in states.items() if reason or x in scene], scene=scene,
                             dated=dated, waiting=waiting, place=place, shelf=shelf, serves=serves, moves=moves,
                             assign=live and table in (*NEEDS, TODO, BUG), asker=asker, hint=hint, level=cell("优先级") or cell("严重度"),
                             since=day(raw.get("日期"), project.zone) if table == TALK else "", chased=last,
                             optionalDelivery="deliver" in actions and (made or bool(cell("交付结果"))),
                             given=table == TODO and state == "进行中" and bool(cell("交付结果"))))
    rows.sort(key=lambda r: (not r["late"], r["due"] or r["since"] or "9999", RANK.get(r["level"], len(RANK)),
                             int(re.sub(r"\D", "", r["ref"]) or 0)))
    return dict(version=version, later=later, rows=rows, history=history[::-1])
