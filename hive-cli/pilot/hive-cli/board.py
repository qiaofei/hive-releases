"""Project the CLI's records into views. A row can belong to several views."""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from urllib.parse import urlencode

from template.workflow.engine.tools.hive_schema import BUG, CHAIN, NEEDS, REQUIRED, SOURCES, STUDY, TALK, TITLE, TODO

DONE = {"已验收", "不做", "已完成", "已取消", "关了", "已修", "不修", "有结论", "不查了", "做成", "搁置"}
# Only show these fields. Extra project columns, screenshots and user profiles stay out of the frame.
DETAILS = ("内容", "原话", "现状", "期望交付", "交付结果", "回复", "验收场景", "还差什么", "前置", "怎么做",
           "任务", "进度", "PR", "验收证据", "复核人", "复测", "处理去向", "严重度", "优先级", "模块",
           "现状与差距", "做成的样子", "材料", "结论", "备注", "来源", "代码依据", "计划开始", "计划完成", "截止日期")
REF = {"版本": r"NO\.\d+", "需求池": r"NO\.\d+", TODO: r"DB-\d+", TALK: r"R-\d+", BUG: r"\d+",
       CHAIN: r"S\d+", STUDY: r"DY-\d+"}


BUG_STATES = ("新", "已排", "待验收", "重开", "已修", "不修")


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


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


def next_states(table, state, cell, own, made, this, ready, needs):
    """The states this person may change the record to, in the words of the table: {state: whether it needs a reason}.
    own: it is theirs to do. made: they asked for it. needs: the engine's list of what a state must have first.
    The engine checks each change again."""
    to = {}
    # 任务 is the name of a Hive task. Work a person does by hand has none.
    filled = lambda new: all(cell(c) for c in needs.get(new, ()) if c != "任务")
    if table in NEEDS and own:
        # Work done through Hive (it has a 任务) is finished by its own tests, so only work done by hand skips them.
        if (state == "待确认" and cell("验收场景")
                or state in ("进行中", "阻塞") and not cell("任务") and filled("已确认")):
            to["已确认"] = False
        if this:
            if state in ("已确认", "阻塞", "待测试", "验收未过") and filled("进行中"):
                to["进行中"] = False
            if state in ("已确认", "进行中", "验收未过"):
                to["阻塞"] = True
            if ready:
                to.update({"已验收": False, "验收未过": True})
            elif state in ("已确认", "进行中", "阻塞") and not any(map(cell, ("任务", "PR", "验收证据", "复核人"))):
                to["已验收"] = True
        to["不做"] = True
    elif table == TODO and (own or made):
        given = bool(cell("交付结果"))
        if state == "待确认":
            to["进行中"] = not own
            if made and given:
                to["已完成"] = False
        elif own:
            to["进行中" if state == "待办" else "待办"] = False
            to["已完成" if made else "待确认"] = not given
        to["已取消"] = True
    elif table == TALK:
        if own and cell("类型") == "提问" and state == "开着":  # also when it was reopened after a reply
            to["已回"] = True
        if made and state == "已回":
            to["开着"] = True
        if made or own and cell("类型") != "提问":
            to["关了"] = False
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
        to = {"有结论": not cell("结论"), "不查了": True}
    to.pop(state, None)
    return to


def native_owner(cli, table, raw):
    field = {TALK: "给谁", CHAIN: "牵头人", BUG: "归属"}.get(table, "负责人")
    return cli.plain(raw.get(field)).strip()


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
    unfinished = {cli.plain(r.get("编号")).strip() for r in needs if cli.state("版本", r) not in DONE}
    later = sorted({cli.plain(r.get("版本")).strip() for r in tables.get("版本", [])
                    if cli.plain(r.get("排期")).strip() == "后续"} - {"", version})
    chains, rows = [], []
    for table, records in tables.items():
        for raw in records:
            def cell(key):
                return cli.plain(raw.get(key)).strip()

            ref = cell("编号")
            node = table == "版本" and bool(raw.get("节点"))
            kind = "节点" if node else "需求" if table in NEEDS else "Bug" if table == BUG else table
            state = (cell("处理状态") or "新") if table == BUG else cli.state(table, raw)
            if node:
                state = "版本节点"
            owner = native_owner(cli, table, raw)
            names = {s.strip().casefold() for s in re.split(r"[,，、]", owner) if s.strip()}
            own = actor in names
            author = cli.author(cell("提出人"))
            made = author == actor
            title = cell(TITLE[table]) or cell("内容") or cell("期望交付") or "未填标题"
            empty_todo = table == TODO and not any(cell(key) for key in ("标题", "内容", "期望交付", "交付结果"))
            missing_delivery = table == TODO and state == "待确认" and not cell("交付结果")
            rid = raw["record_id"]
            known = bool(re.fullmatch(REF[table], ref) and counts[("需求" if table in NEEDS else table, ref)] == 1)
            this = (table == "版本" and rid in current or
                    table == BUG and bool(version and cell("所属版本") == version) or
                    table == TODO and any(isinstance(x, dict) and x.get("id") in current
                                          for x in raw.get("版本里的需求") or []))
            if table == CHAIN and known:
                chains.append([ref, title[:60]])
            if not this and (node or state in DONE or table == "版本" and cell("排期") == "往期"):
                continue

            due = day(raw.get("截止日期") or raw.get("计划完成"), project.zone)
            late = bool(due and due < project.today and state not in DONE)
            groups = {}
            actions, intents, states = [], [], {}
            role = cell("轮到谁") if table in (*NEEDS, TODO, BUG) and not node else ""
            note = ""
            if this:
                groups["version"] = "版本节点" if node else "关联待办" if table == TODO else "本版 Bug" if table == BUG else state or "未定状态"
            if table in (*NEEDS, BUG, TODO) and hasattr(cli, "turn") and not node:
                role = cli.turn(table, state, state != "待验收" or table not in NEEDS or cli.phase(raw) == "等人收")
            if state not in DONE and not node:
                if table == TALK:
                    typ = cell("类型")
                    if cli.inbox(raw, actor):
                        groups["mine"] = "等我看回复" if state == "已回" else "有人在催" if typ == "催办" else "等我回复" if typ == "提问" else "知会"
                        if state == "已回" and made:
                            actions.append("close")
                        elif own and names == {actor} and typ == "提问" and state == "开着":
                            actions.append("reply")
                        elif own and names == {actor} and typ in ("催办", "知会"):
                            actions.append("close")
                    if made and not own and state == "开着":
                        groups["sent"] = "等对方回复" if typ == "提问" else "已发出"
                elif table == TODO:
                    pending = state == "待确认"
                    if made and not own:
                        groups["sent"] = "待补交付" if missing_delivery else {"待办": "待接手", "待确认": "等我确认"}.get(state, "对方在办")
                    if empty_todo:
                        title, note = "待补充待办内容", "仅查看"
                        if own:
                            groups["mine"] = "待补内容"
                        if "sent" in groups:
                            groups["sent"] = "待补内容"
                    elif missing_delivery:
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
                        if late or due == project.today:
                            groups["mine"] = "到期和逾期"
                elif table == BUG:
                    if made and not own:
                        groups["sent"] = "我提的 Bug"
                    if own or not names:
                        if state in ("新", "重开", "待验收"):
                            groups["mine"] = "待复测" if state == "待验收" else "待处理 Bug"
                        if own and state == "已排":
                            groups["work"] = "Bug"
                        if own and state in ("新", "重开", "已排") and cell("处理去向") in ("", "AI直接修"):
                            intents.append("fix")
                        if state == "待验收":
                            intents.append("test")
                elif table in NEEDS:
                    if own and (table == "需求池" or state == "待确认"):
                        groups["mine"] = "待确认需求" if state == "待确认" else "需求池"
                        if state == "待确认" and cell("验收场景"):
                            actions.append("confirm")
                        elif state == "待确认":
                            note = "待补验收场景"
                    if this and state in ("进行中", "阻塞", "待测试", "待验收", "验收未过"):
                        groups["work"] = "受阻和退回" if state in ("阻塞", "验收未过") else "需求"
                    # Confirmed, but something it builds on is not finished yet.
                    before = [x for x in dict.fromkeys(re.findall(r"NO\.\d+", cell("前置"))) if x in unfinished and x != ref]
                    if this and state == "已确认" and before:
                        note = "等 " + "、".join(before)
                    if this and own:
                        if state in ("阻塞", "验收未过"):
                            groups["mine"] = "受阻和退回"
                        elif state == "已确认":
                            groups.update({"work": "等前置"} if before else {"mine": "可开工"})
                        if state in ("已确认", "验收未过") and cell("验收场景"):
                            intents.append("develop")
                    if this and state in ("待测试", "待验收"):
                        phase = cli.phase(raw)
                        review = cell("复核人").casefold() == actor
                        if state == "待验收" and phase == "等人收" and cell("验收场景"):
                            if own:
                                groups["mine"] = "等我验收"
                                actions.extend(["accept", "return"])
                        else:
                            note = phase if phase not in ("待测试", "等验收") else "待测试"
                            if review or own:
                                groups["mine"] = "待复测"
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

                if ("sent" in groups and len(names) == 1 and names != {actor} and TALK in tables
                        and (state != "待确认" or groups["sent"] == "待补交付") and cell("类型") != "催办"):
                    actions.append("nudge")
                ready = state == "待验收" and table in NEEDS and cli.phase(raw) == "等人收" and bool(cell("验收场景"))
                alone = names == {actor} if table == TALK else own or table == BUG and not names
                if alone or made:
                    states = next_states(table, state, cell, alone, made, this, ready, cli.NEEDS)
                if states:
                    actions.append("state")
                    if table in NEEDS and this and later and state in ("待确认", "已确认"):
                        actions.append("later")
                if ("备注" in raw and table in (*NEEDS, TODO, TALK) and (own or made)
                        and not missing_delivery):
                    actions.append("note")
            if not groups:
                continue
            handling = ""
            if not node:
                if not known or table in NEEDS and not set(NEEDS) <= tables.keys():
                    note, actions, intents = "编号缺失、重复或未核全", [], []
                elif empty_todo:
                    actions, intents = [], []
                elif "Hive 跨人交办" in cell("内容") or re.search(r"(?m)^Hive [0-9a-f]{16}\b", cell("交付结果") + "\n" + cell("验收证据")):
                    note, actions, intents = "旧插件交办", [], ["discuss", "inspect"]
                else:
                    # The same record can appear in multiple tabs. Its delegation scope follows
                    # the actual owner and stage, never the tab from which it was opened.
                    if state in DONE or "accept" in actions:
                        handling = "review"
                    elif names != {actor}:
                        handling = "follow"
                    else:
                        handling = "work"
                    intents = ["discuss", "handle", "inspect", *intents]
            fields = []
            for label in DETAILS:
                value = day(raw.get(label), project.zone) if label in ("计划开始", "计划完成", "截止日期") else cell(label)
                if value and (label != "原话" or len(title) > 120):
                    fields.append([label, value[:6000] + ("…（详见原单）" if len(value) > 6000 else "")])
            order = BUG_STATES if table == BUG else () if node else cli.STATUS["需求" if table in NEEDS else table]
            dated = "计划完成" if table in NEEDS else "截止日期" if table == TODO and own else ""
            # Who is waiting for this one: shown before it is put off or dropped.
            waiting = [cli.plain(r.get("编号")) for r in needs if states and table in NEEDS and cli.state("版本", r) not in DONE
                       and re.search(re.escape(ref) + r"(?!\d)", cli.plain(r.get("前置")))]
            rows.append(dict(key=digest(project.scope, table, raw)[:32], kind=kind, title=title[:180],
                             fingerprint=digest(raw)[:20], linked=bool(cell("任务")),
                             ref=("#" if table == BUG else "") + ref, state=state, owner=owner, by=cell("提出人"),
                             due=due, late=late, role=role, note=note, groups=groups, actions=actions, intents=intents, handling=handling,
                             url=project.url + "?" + urlencode({"table": project.ids[table], "record": rid}),
                             fields=fields, table=table, rid=rid,
                             states=[x for x in dict.fromkeys([*([] if state in order else [state]), *order])
                                     if x == state or x in states] if "state" in actions else [],
                             must=[x for x, reason in states.items() if reason], dated=dated, waiting=waiting))
    rows.sort(key=lambda r: (not r["late"], r["due"] or "9999", r["ref"]))
    return dict(version=version, later=later, rows=rows, chains=chains)
