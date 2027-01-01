"""项目助理的唯一授权记录。Work 保存提交时的约定，巡查每次重读当前授权。"""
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

TAKE, WAY = autonomy.TAKE, autonomy.WAY
LEVELS = [
    dict(name="按指令办", say="只做明确交办的事，有取舍先问我。", work="我点名", way="按指令"),
    dict(name="先确认方案", say="先提出方案，等我确认后再执行。", work="只在授权范围内拟方案", way="我确认"),
    dict(name="自主交付", say="在约定范围内自行选择做法，超出范围再问我。", work="只接已授权事项", way="助理决定"),
]
SCOPES = {"bug": "本版小 Bug", "todo": "目标明确的个人待办", "question": "给我的提问（只拟回复）"}
DEFAULTS = dict(scope=[], acceptance=True, discovery=False, revision="")
DONE = ("待测试", "待验收")  # 做完了还没收的：需求两个都有，bug 只有「待验收」（等复测）
FAILED = ("验收未过", "重开")  # 测过或验过，没过：需求 · bug
WAIT = "等本人合 PR"
RETURNED = "没过，退回来了。差什么看原行，接着做要本人交给开发"
PULL = "PR 合了，本地的开发分支还没跟上，拉下来才接着测"
RANK = {"高": 0, "中": 1, "低": 2}
KEEP = 30  # 改动记录留最近几条
EVERY = 15  # 没定过多久查一次表的，按这个分钟数


def parse(word):
    if not (match := re.fullmatch(r"[Ll]?([1-3])", word)):
        raise argparse.ArgumentTypeError("请写 L1 到 L3")
    return int(match[1])


def title(level):
    if type(level) is not int or not 1 <= level <= len(LEVELS):
        return "旧版授权（需重新选择）"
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
        return {**DEFAULTS, "level": None, "log": []}
    try:
        data = json.loads(task_docs.regular_path(file).read_text())
        if type(data["level"]) is int and isinstance(data["log"], list):
            if "assistant" not in data and 1 <= data["level"] <= 5:
                # Even a numeric L2 or L3 from the five-grade era meant something
                # different. Keep the audit log without importing its authority.
                return {**DEFAULTS, "level": 1, "log": data["log"], "broken": True,
                        **({"project_lost": True} if required or "project" in data else {})}
            if not 1 <= data["level"] <= len(LEVELS):
                raise ValueError
            profile = validate(data["assistant"], data["level"])
            if required and ("project" not in data or marker.is_symlink() or not marker.is_file()):
                raise ValueError
            if "project" in data:
                grant = data["project"]
                if (not isinstance(grant, dict) or not re.fullmatch("[0-9a-f]{32}", grant["revision"])
                        or not re.fullmatch("[0-9a-f]{64}", grant["binding"])):
                    raise ValueError
                return {**profile, "level": data["level"], "log": data["log"], "project": grant}
            return {**profile, "level": data["level"], "log": data["log"]}
    except (SystemExit, OSError, ValueError, KeyError, TypeError):
        pass
    return {**DEFAULTS, "level": 1, "log": [], "broken": True, **({"project_lost": True} if required else {})}


def validate(raw, level):
    if (not isinstance(raw, dict) or set(raw) != {*DEFAULTS, "every"}
            or not isinstance(raw["scope"], list) or len(raw["scope"]) != len(set(raw["scope"]))
            or not set(raw["scope"]) <= SCOPES.keys() or level == 1 and raw["scope"]
            or type(raw["discovery"]) is not bool or type(raw["acceptance"]) is not bool
            or type(raw["every"]) is not int or not 5 <= raw["every"] <= 60
            or not re.fullmatch("[0-9a-f]{32}", raw["revision"])):
        raise ValueError("请重新核对项目助理的授权范围、验收方式和巡查间隔。")
    return raw


def profile(state):
    """Expose no old quotes, project enrolment keys or credentials to the panel."""
    data = load(state)
    return {**{k: data[k] for k in DEFAULTS}, "level": data["level"] or 1,
            "every": data.get("every") or every(state) or EVERY, "broken": bool(data.get("broken")),
            "projectLost": bool(data.get("project_lost")), "projectBound": bool(data.get("project"))}


def current(state):
    return load(state)["level"]


def choose(state, level, quote, at, *, project=None, watch_only=False, settings=None, expected=None):
    """回改之前的那一级。往上调是多授权，要留下本人的原话；往下调随时可以。"""
    before = load(state)
    if type(level) is not int or not 1 <= level <= WAY:
        die("请选择 L1、L2 或 L3")
    if expected is not None and before["revision"] != expected:
        die("助理授权已变化，请刷新后重新核对。")
    if before.get("project_lost") and project is None and not watch_only:
        die("原项目设置缺失，已按 L1 暂停。核对后明确恢复项目或退回只值守。")
    if level > (before["level"] or 1) and not quote.strip():
        die("往上调等级要用 --quote 留下本人的原话")
    log = [*before["log"], dict(level=level, at=at, quote=quote.strip())][-KEEP:]
    file = path(state)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Raising a grade alone must never reactivate a former automatic scope.
    selected = dict(scope=before["scope"] if level == before["level"] else [],
                    acceptance=before["acceptance"], discovery=before["discovery"],
                    every=before.get("every") or every(state) or EVERY)
    if settings is not None:
        selected.update(settings)
    if level == 1:
        selected["scope"] = []
    if (set(selected["scope"]) - set(before["scope"]) or before["acceptance"] and not selected["acceptance"]) and not quote.strip():
        die("新增自动接单范围或免验收需要用 --quote 留下本人的原话")
    checked = validate(dict(**selected, revision=secrets.token_hex(16)), level)
    log[-1].update(scope=checked["scope"], acceptance=checked["acceptance"])
    data = dict(level=level, log=log, assistant=checked)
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
    if not value:
        current = load(state)
        if "every" in current:
            return current["every"]
    file = path(state).with_name("every.json")
    if value:
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        task_docs.replace_bytes(file, json.dumps(dict(every=value)).encode())
    try:
        return minutes(str(json.loads(task_docs.regular_path(file).read_text())["every"]))
    except (SystemExit, OSError, ValueError, KeyError, TypeError, argparse.ArgumentTypeError):
        return None


def refuse(args, level):
    """Direct delivery is a separately confirmed operation, never a side effect of a grade."""
    if (level or 1) < WAY and (args.bugs or args.needs or args.pr_action or args.replies or
                              args.assist or args.verify_delivery or getattr(args, "accept", None)):
        die(f"现在是 {title(level or 1)}，只能逐条确认。用 allow 批那一条，或请本人先调到 L3")


def limit(policy, level):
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
    """另行指定后，做完的接着安排测和验。合进来才测，测过才验，没过的退回给本人。"""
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
    """能开工的先做哪件，本人点名的最前。L3 在授权范围内按截止日期、依赖和严重度排，其余照表，先 bug，再照「优先顺序」和行序。"""
    def turn(pair):
        item, fact = pair[1], pair[1]["facts"]
        return not fact["named"], (
            (fact["due"] or "9999-12-31", -fact["waiting"], RANK.get(fact["rank"], len(RANK))) if level == WAY else
            (item["kind"] != "bug", float("inf") if fact["turn"] is None else fact["turn"]))

    if level is None:
        return []
    ready = sorted((pair for pair in work.items() if pair[1]["action"] == "verify"), key=turn)
    return [dict(key=key, why=because(item["facts"]) if level == WAY else "") for key, item in ready]
