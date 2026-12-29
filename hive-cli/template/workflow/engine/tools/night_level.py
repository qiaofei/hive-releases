"""值守员放手到哪一级，多久查一次表。本机一个项目存一份，只有本人能改，随时能切，马上生效。等级读不出一律按最严的 L1。

没选过的照原来的授权办，升级不替人多放，也不少放。选过的以等级为准，每升一级只多放开一件事。
"""
import argparse
from datetime import datetime, timezone
import json
import re
import secrets

import autonomy

import pm_delivery
import task_docs
from lark_common import plain
from needs_identity import one
from records_common import die

TAKE, WAY, SPLIT, ORDER = autonomy.TAKE, autonomy.WAY, autonomy.SPLIT, autonomy.ORDER
LEVELS = [dict(zip(("name", "say", "work", "way"), row)) for row in (  # 名字 · 一句话 · 谁找活 · 怎么做谁定。面板照这份显示
    ("我点名才做", "你点名才接单，做法也先问你。", "你点名", "问你"),
    ("小 bug AI 接", "小 bug 它自己修，认下的需求它先出方案，做完的它自己测和验，要选的仍问你。",
     "小 bug 和认下的需求它自己接，做完的它测和验", "问你"),
    ("做法 AI 定", "你定做什么，怎么做它定，事后告诉你。", "自动班还接目标明确的待办和调研", "它定，事后告诉你"),
    ("拆活 AI 定", "你给目标，缺的活它自己补。", "目标内缺的活它自己补", "同 L3"),
    ("先后 AI 定", "你划范围，先做哪件它定。", "再加上还没开工的先后它排", "同 L3"),
)]
DONE = ("待测试", "待验收")  # 做完了还没收的：需求两个都有，bug 只有「待验收」（等复测）
FAILED = ("验收未过", "重开")  # 测过或验过，没过：需求 · bug
WAIT = "等本人合 PR"
RETURNED = "没过，退回来了。差什么看原行，接着做要本人交给开发"
PULL = "PR 合了，本地的开发分支还没跟上，拉下来才接着测"
RANK = {"高": 0, "中": 1, "低": 2}
KEEP = 30  # 改动记录留最近几条
EVERY = 15  # 没定过多久查一次表的，按这个分钟数


def parse(word):
    if not (match := re.fullmatch(r"[Ll]?([1-5])", word)):
        raise argparse.ArgumentTypeError("请写 L1 到 L5")
    return int(match[1])


def title(level):
    return f"L{level} {LEVELS[level - 1]['name']}"


def path(state):
    return state / ".nightwatch" / "level.json"


def load(state):
    """没选过给空的。文件在却读不出、值不对，按 L1 办，并标明是读坏了，不是本人选的。"""
    file = path(state)
    # A legacy client may rewrite level.json without understanding a project
    # grant. An empty marker can only veto, never confer authority or mean a grade.
    marker = file.with_suffix(".project")
    required = marker.exists() or marker.is_symlink()
    if not file.exists() and not file.is_symlink() and not required:
        return {"level": None, "log": []}
    try:
        data = json.loads(task_docs.regular_path(file).read_text())
        if type(data["level"]) is int and 1 <= data["level"] <= len(LEVELS) and isinstance(data["log"], list):
            if required and ("project" not in data or marker.is_symlink() or not marker.is_file()):
                raise ValueError
            if "project" in data:
                grant = data["project"]
                if (not isinstance(grant, dict) or not re.fullmatch("[0-9a-f]{32}", grant["revision"])
                        or not re.fullmatch("[0-9a-f]{64}", grant["binding"])):
                    raise ValueError
                return {"level": data["level"], "log": data["log"], "project": grant}
            return {"level": data["level"], "log": data["log"]}
    except (SystemExit, OSError, ValueError, KeyError, TypeError):
        pass
    return {"level": 1, "log": [], "broken": True, **({"project_lost": True} if required else {})}


def current(state):
    return load(state)["level"]


def choose(state, level, quote, at, *, project=None, watch_only=False):
    """回改之前的那一级。往上调是多授权，要留下本人的原话；往下调随时可以。"""
    before = load(state)
    if before.get("project_lost") and project is None and not watch_only:
        die("原项目设置缺失，已按 L1 暂停。核对后明确恢复项目或退回只值守。")
    if level > (before["level"] or 1) and not quote.strip():
        die("往上调等级要用 --quote 留下本人的原话")
    log = [*before["log"], dict(level=level, at=at, quote=quote.strip())][-KEEP:]
    file = path(state)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = dict(level=level, log=log)
    binding = project if project is not None else before.get("project", {}).get("binding")
    marker = file.with_suffix(".project")
    if binding and not watch_only:
        task_docs.replace_bytes(marker, b"")
        if project is None and level == before["level"]:
            data["project"] = before["project"]
        else:
            data["project"] = dict(binding=binding, revision=secrets.token_hex(16))
    task_docs.replace_bytes(file, json.dumps(data, ensure_ascii=False, indent=2).encode())
    if watch_only:
        marker.unlink(missing_ok=True)
    return before["level"]


def minutes(word):
    if not (word.isdecimal() and 5 <= int(word) <= 60):
        raise argparse.ArgumentTypeError("请写 5 到 60 的分钟数")
    return int(word)


def every(state, value=None):
    """多久查一次表，分钟。给了数就存下。没定过、读不出都给 None，照 EVERY 办。"""
    file = path(state).with_name("every.json")
    if value:
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        task_docs.replace_bytes(file, json.dumps(dict(every=value)).encode())
    try:
        return minutes(str(json.loads(task_docs.regular_path(file).read_text())["every"]))
    except (SystemExit, OSError, ValueError, KeyError, TypeError, argparse.ArgumentTypeError):
        return None


def refuse(args, level):
    """这一级用不上的整类授权当面拒，免得以为放开了。没选过的不拦。"""
    if level is None:
        return
    if level < TAKE and (args.bugs or args.pr_action or getattr(args, "accept", None)):
        die(f"现在是 {title(level)}，只认逐条批的。用 allow 批那一条，或请本人先调到 L2")
    if level < WAY and args.needs:
        die(f"现在是 {title(level)}，需求要一条条点头。用 allow 批那一条，或请本人先调到 L3")


def limit(policy, level):
    """这一级当下能用的授权。L1 只认逐条批的，长期授权先放着不用；「需求开不开工」只看等级，本人另外收紧的照旧。"""
    return autonomy.shift_policy(policy, level)


def tasks(row):
    """「任务」里写的短名。bug 写成 <名>/<短名> · PR #7，只认短名。"""
    names = [word.rpartition("/")[2] for word in re.split(r"[\s,，、;；·]+", plain(row.get("任务")).strip())]
    return [name for name in names if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and not name.isdecimal()]


def landing(wf, names, tip, remote):
    """这些交付进来没有：here 在开发起点里了，away 远端合了、本地还没跟上，空的是还没合。取不到开发起点算这轮没查成，不当没合。"""
    if not tip:
        die("没取到远端的开发起点，合没合核不了")

    def has(sha):
        return bool(sha) and all(wf.repo.contains_task(sha, name, preview=True, later=True) for name in names)
    return "here" if has(tip) else "away" if has(remote()) else ""


def check(wf, kind, row, tip, remote, blockers):
    """L2 起，做完的接着安排测和验。合进来才测，测过才验，没过的退回给本人。"""
    state = one(row.get("状态" if kind == "需求" else "处理状态"))
    if state in FAILED and plain(row.get("任务")).strip():
        blockers.append(dict(code="returned", reason=RETURNED))
        return "hold", RETURNED
    if state not in DONE:
        return None
    if not (names := tasks(row)):
        return "hold", "没写任务名，核不了合没合。合了就说一声，再安排测和收"
    where = landing(wf, names, tip, remote)
    if where == "away":
        return "follow", PULL
    if not where:
        # 表上的链接和任务名不能证明当前 PR 仍是原交件。由扫描另核本班交付。
        pr = re.findall(r"https://[^\s，。、；]+|PR #\d+", plain(row.get("PR")) or plain(row.get("任务")))[-1:]
        reason = " ".join([*pr, "还没合，合之前先看一眼"])
        blockers.append(dict(code="unverified", reason=reason))
        return "follow", reason
    if kind == "需求" and state == "待验收" and pm_delivery.tested(row):
        return "signoff", "测过了。请没做也没测过这条的产品经理，对照本人原话收或退"
    return "test", "合进来还没测。请没做过这条的测试负责人，在装好的那版上实测"


def day(value, zone):
    """表里的日期，毫秒或带时区的串。只写日期的存成 UTC 零点，人在界面上点的照团队时区。"""
    if not value:
        return ""
    try:
        at = (datetime.fromtimestamp(value / 1000, timezone.utc) if isinstance(value, (int, float))
              else datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (ValueError, OverflowError, OSError):
        return ""
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return (at if (at.hour, at.minute) == (0, 0) else at.astimezone(zone)).date().isoformat()


def facts(row, waiting, zone, named):
    """排先后要看的：本人点没点名 · 截止日期 · 几件在等它 · 严重度 · 本人在表里写的「优先顺序」。"""
    turn = row.get("优先顺序")
    return dict(named=named, due=day(row.get("计划完成"), zone), waiting=waiting, rank=one(row.get("严重度")),
                turn=turn if isinstance(turn, (int, float)) else None)


def because(fact):
    if fact["named"]:
        return "本人点名"
    due = fact["due"]
    return "，".join(filter(None, (due and f"{int(due[5:7])} 月 {int(due[8:])} 日到期",
                                  fact["waiting"] and f"做完能让 {fact['waiting']} 件继续",
                                  fact["rank"] in RANK and "严重度" + fact["rank"]))) or "没写截止和分级，按表上先后"


def order(work, level):
    """能开工的先做哪件，本人点名的最前。L5 照截止日期、放行几件、严重度排，写出理由；以下照表，先 bug，再照「优先顺序」和行序。"""
    def turn(pair):
        item, fact = pair[1], pair[1]["facts"]
        return not fact["named"], (
            (fact["due"] or "9999-12-31", -fact["waiting"], RANK.get(fact["rank"], len(RANK))) if level >= ORDER else
            (item["kind"] != "bug", float("inf") if fact["turn"] is None else fact["turn"]))

    if level is None:
        return []
    ready = sorted((pair for pair in work.items() if pair[1]["action"] == "verify"), key=turn)
    return [dict(key=key, why=because(item["facts"]) if level >= ORDER else "") for key, item in ready]
