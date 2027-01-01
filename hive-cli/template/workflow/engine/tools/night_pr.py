"""把 GitHub main PR 作为项目助理的独立来源，沿用原班号、范围、请示、接管和交班。"""
import argparse
import os
import re
import subprocess
from pathlib import Path

import approver
import night_board as board
import night_choices as choices
import night_level as levels
import pr_github as github
from records_common import conf, die


def identity(wf):
    test, _, _ = conf()
    if test.get("base") and Path(test.get("tool", "")).name != "records-file.py":
        return board.identity(wf)
    actual, _ = github.fetch(identity_only=True)
    actor = actual["actor"]
    return "", actor["login"], board.digest([str(wf.MAIN), actual]), actor


def grant(args):
    if not args.pr_action:
        return {}
    if os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT"):
        die("开发副本不能设置审批授权")
    binding, _ = github.fetch(identity_only=True)
    return dict(binding=binding, actions=sorted(set(args.pr_action)), quote=args.quote)


def access_for(shift, key, level=None):
    """本人在班中点名批过这个 PR 这次提交的，用那份；否则用开班时的审批授权，L1 不认整类的。"""
    now = shift.get("queue", {}).get(key, {})
    grant = shift["policy"].get("allowed", {}).get(key) or {}
    if grant.get("reviews") and grant["record"] == now.get("record") and not outdated(shift["policy"], key, now.get("head")):
        return grant["reviews"]
    return levels.limit(shift["policy"], level).get("reviews") or {}


def outdated(policy, key, head):
    """本人点名批过这个 PR、之后又推了新提交：说明白批的是哪次，要重新问。没有给空。没记提交的旧记录也算。"""
    grant = policy.get("allowed", {}).get(key) or {}
    if not grant.get("reviews") or head and grant.get("head") == head:
        return ""
    return f"本人批的是 {grant['head'][:10]}，之后有新提交" if grant.get("head") else "本人批的时候没记是哪次提交"


def included(scope, key=None):
    if scope["only"] and "pr" not in scope["only"]:
        return False
    ids = scope["ids"]
    return not ids or (key in ids if key else any(re.fullmatch("pr:[1-9][0-9]*", i) for i in ids))


def progress(summary):
    """条件变化时只提示复核。条件没变时区分建议、待办和已收到的回执。"""
    if summary["mode"] != "unchanged":
        return {"full": "首审", "delta": "增量复审", "recheck": "复核条件"}[summary["mode"]]
    previous = summary["previous"]
    if sent := previous.get("sent"):
        return {"approve": "已批准", "request_changes": "已要求修改", "comment": "已评论"}[sent["action"]]
    if previous.get("rejected"):
        return "提交被拒，待核实"
    return {"pass": "建议批准，尚未提交", "fix": "建议退回，尚未提交",
            "wait": "等待补证或检查", "decide": "待本人决定"}[previous["verdict"]]


def snapshot(wf, binding, policy, scope, *, cached=False):
    """返回表上和 PR 的待办、版本、提示，和没列出的 PR 条数（没点名给本人的；不进提示，免得别人开 PR 也叫醒 wait）。"""
    only = scope["only"] == ["pr"]
    if only:
        if identity(wf)[2] != binding:
            die("值班身份已变，交班后重核")
        work, version, notes = {}, "", []
    else:
        work, version, notes = board.snapshot(wf, binding, policy, scope, cached=cached)
    others = 0
    if not included(scope):
        return work, version, notes, others
    access = levels.limit(policy, levels.current(wf.STATE)).get("reviews") or {}
    # 默认在 github.com 查，其他主机显式指定 pr 或授过权才查。普通本地仓继续只看表。
    if not scope["only"] and not scope["ids"] and not access:
        origin = wf.git("remote", "get-url", "origin", check=False)
        if not github.repo_selector(origin).lower().startswith("github.com/"):
            return work, version, notes, others
    try:
        actual, prs = github.fetch()
        if access and access["binding"] != actual:
            die("审批授权对应的仓库、账号或权限已变，先交班重核")
        local = approver.local_work(wf.STATE)
        # 点了编号的照点名看；默认只列点名给本人的，本人开的也不列。
        mine = None if scope["ids"] else github.named(actual)
        for number, item in prs.items():
            key = f"pr:{number}"
            if not included(scope, key):
                continue
            if mine is not None and (number not in mine or item["own"]):
                others += not item["own"]  # 本人开的不算「漏看别人的」
                continue
            if key in work:
                die(f"{key} 与表格编号重复，暂停本项")
            summary = approver.summary(wf.STATE, item, local)
            reasons = summary["stop"]
            action = "hold" if reasons else "follow" if summary["mode"] == "unchanged" else "review"
            row = {"record_id": f"pr:{actual['repository']}:{number}", "标题": item["title"]}
            reason = "、".join(reasons) or progress(summary) + " · " + item["head"][:10]
            # 开班或长期授权已经放行的动作不用再问；没审完的先审，审出结论才来问。
            asked = (policy.get("allowed", {}).get(key) or {}).get("reviews", {}).get("actions", [])
            settled = action == "follow" and summary["previous"].get("sent")  # 这次提交已经提交过 Review，不用再批
            if not reasons and not settled and not set(asked) <= set(access.get("actions", [])) and (old := outdated(policy, key, item["head"])):
                ready = action == "follow" and summary["previous"]["verdict"] in ("pass", "fix")
                # 登记审查不改 rev，wait 不会为它返回，所以写明审完先扫描、当场问。
                reason += f"。{old}，" + ("要提交先请本人批" if ready else "审完先 scan，再当场问本人重新批")
            work[key] = dict(kind="pr", rev=item["rev"], action=action, row=row, pr=summary, reason=reason)
    except (SystemExit, OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
        if only:
            die(f"未读全 main PR。{exc}")
        # 不把未读完的列表当成可审批的版本。其他已核实来源独立继续。
        work, others = {k: v for k, v in work.items() if v["kind"] != "pr"}, 0
        notes.append(f"未读全 main PR，暂停审批。{exc}")
    return work, version, notes, others


def journal(root, shift):
    """回执可能在断网恢复或交班后才由 reconcile 补齐，按原班原审查码显示。"""
    events = []
    for event in shift["journal"]:
        if event["action"] == "review":
            number = int(event["key"][3:])
            try:
                # 记账时存了 binding 的照它；旧记录回退到当班授权。PR 合了、关了或没读全掉出队列也不能崩。
                item = dict(**(event.get("binding") or access_for(shift, event["key"])["binding"]), number=number)
                history = approver.read(approver.ledger(root, item), [])
                row = next((r for r in reversed(history) if r["token"] == event["token"]), {})
            except (SystemExit, OSError, ValueError, KeyError, TypeError):
                row = {}  # 本机会话记录暂不可用也必须能撤权和交班，保留待核提示。
            if sent := row.get("sent"):
                event = dict(event, result=f"{sent['action']} · {row['item']['head'][:10]} · {sent['url']}")
            elif row.get("rejected"):
                event = dict(event, result="GitHub 已明确拒绝本次 Review，核实后再审")
        events.append(event)
    return events


def review(watch, args):
    """GitHub 读操作不持班锁。锁内再次核准，随即登记在途，不以旧授权补发。"""
    if os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT"):
        die("开发副本不能审批")
    if not re.fullmatch("pr:[1-9][0-9]*", args.key):
        die("审批编号用 pr:17")
    number = int(args.key[3:])
    before = watch.reload(args.shift)
    access = access_for(before, args.key, levels.current(watch.wf.STATE))
    if (before["scope"]["readonly"] or not included(before["scope"], args.key)
            or args.action not in access.get("actions", [])):
        head = before.get("queue", {}).get(args.key, {}).get("head")
        old = head and outdated(before["policy"], args.key, head)
        die(f"{old}，重审后要本人重新批" if old else "本班未授权这个 PR 或动作，或它不在最近一次扫描里。先重新扫描")
    if identity(watch.wf)[2] != before["binding"]:
        die("值班身份已变")
    if why := choices.barrier(before, args.key):
        die(why)

    def authorize(item):
        with watch.lock():
            shift = watch.reload(args.shift)
            rid = f"pr:{item['repository']}:{number}"
            if why := choices.barrier(shift, args.key, rid):
                die(why)
            if (shift.get("failed") or shift["seen"].get(args.key) != item["rev"]
                    or shift["queue"][args.key]["record"] != rid or shift["scope"] != before["scope"]
                    or access_for(shift, args.key, levels.current(watch.wf.STATE)) != access
                    or shift["binding"] != before["binding"]
                    or any(item[k] != v for k, v in access["binding"].items())):
                die("PR、授权或身份已变，请先重新扫描")
            shift["journal"].append(dict(at=approver.stamp(), action="review", key=args.key,
                                         rev=item["rev"], token=args.token, binding=access["binding"],
                                         result=f"{args.action} 在途，待查回执"))
            approver.save(watch.file, shift)

    request = argparse.Namespace(cmd="submit", token=args.token, shift=args.shift,
                                 action=args.action, quote=access["quote"])
    return approver.execute(watch.wf.STATE, number, request, authorize)
