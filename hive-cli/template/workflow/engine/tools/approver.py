"""main PR 审批。AI 负责查证，工具负责定位、留审查基线和按原决定提交一次。"""
import argparse
import fcntl
import json
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
import pr_github as github
import task_docs


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read(file, default):
    path = task_docs.regular_path(file)
    return json.loads(path.read_text()) if path.exists() else default


def save(file, data):
    task_docs.replace_bytes(file, json.dumps(data, ensure_ascii=False, indent=2).encode())


def state():
    common = Path(github.call("git", "rev-parse", "--git-common-dir")).resolve()
    main = common.parent
    return main.with_name(main.name + ".wt") / ".state"


def ledger(root, item):
    key = github.digest([item["host"], item["repository"], item["actor"]["id"]])
    return root / ".approver" / key / f"{item['number']}.json"


@contextmanager
def locked(file):
    task_docs.regular_path(file.parent).mkdir(mode=0o700, parents=True, exist_ok=True)
    with task_docs.regular_path(file.with_suffix(".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield read(file, [])


def local_work(root):
    """扫描一批 PR 时，本机任务只读一遍。提交时再读。"""
    urls, heads, branches = set(), set(), set()
    for file in root.glob("*/state.json"):
        job = read(file, {})
        if job.get("night_pr"):
            urls.add(job["night_pr"].casefold())
        if job.get("pushed"):
            heads.add(job["pushed"])
        if job.get("night") or job.get("night_history"):
            branches.add(job.get("branch"))
    return urls, heads, branches


def restrictions(work, item):
    """先列所有写入限制，再列仅阻止批准的条件。审查意见和实际合入分开。"""
    stop, hold = [], []
    if item["draft"]:
        stop.append("草稿")
    urls, heads, branches = work
    if item["own"] or not item["author"] or item["author"].casefold() == item["actor"]["login"].casefold():
        stop.append("本人或作者不明")
    if item["url"].casefold() in urls or item["head"] in heads or item["branch"] in branches:
        stop.append("本机开发或项目助理代开发的 PR")
    if item["permission"] not in ("ADMIN", "MAINTAIN", "WRITE"):
        stop.append("未核实写权限")
    if item["pending"]:
        stop.append("已有未发出的 Review")
    if item["auto"]:
        hold.append("已启用自动合并或在合并队列")
    if item["mergeable"] != "MERGEABLE" or item["mergeState"] in ("DIRTY", "BEHIND", "UNKNOWN", "DRAFT"):
        hold.append("冲突、落后或合并条件未知")
    if item["checks"] not in (None, "SUCCESS"):
        hold.append("检查未通过或仍在运行")
    if item["incomplete"] or item["unresolved"]:
        hold.append("审查记录不全或讨论未解决")
    mine = item["mine"] or {}
    if item["other_block"] or (item["decision"] == "CHANGES_REQUESTED" and mine.get("state") != "CHANGES_REQUESTED"):
        hold.append("仍有其他审查人要求修改")
    if mine.get("state") == "APPROVED" and (mine.get("commit") or {}).get("oid") == item["head"]:
        hold.append("此提交本人已批准")
    return stop, hold


def summary(root, item, work):
    history = read(ledger(root, item), [])
    last = history[-1] if history else {}
    old = last.get("item", {})
    if not old:
        mode = "full"
    elif old["head"] != item["head"]:
        mode = "delta"
    elif old["base"] != item["base"] or old["rev"] != item["rev"]:
        mode = "recheck"
    else:
        mode = "unchanged"
    stop, hold = restrictions(work, item)
    if last.get("sending"):
        stop.append("上次提交结果未核实，先 reconcile")
    previous = {k: old[k] for k in ("base", "head") if k in old}
    previous.update({k: last[k] for k in ("token", "verdict", "at") if k in last})
    if last.get("sent"):
        previous["sent"] = public_receipt(last)
    if last.get("rejected"):
        previous["rejected"] = True
    return dict(**item, mode=mode, previous=previous, stop=stop, hold=hold)


def valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def public_receipt(row):
    return dict(head=row["item"]["head"], **{k: row["sent"][k] for k in ("action", "url", "at", "id")})


def validate(report, *, submitting=False):
    if not isinstance(report, dict) or report.get("verdict") not in ("pass", "fix", "decide", "wait"):
        raise SystemExit("结论只用 pass、fix、decide、wait")
    if not valid_text(report.get("evidence")):
        raise SystemExit("缺少审查证据")
    # 请示、等待可以只留本机记录。授权评论也不能把内部依据当成对外草稿。
    if submitting or report["verdict"] in ("pass", "fix") or "body" in report or report.get("comments"):
        if not valid_text(report.get("body")):
            raise SystemExit("缺少可公开的总评草稿，不能用内部记录代替")
    if report["verdict"] == "pass":
        if not valid_text(report.get("gates")) or report.get("independent") is not True:
            raise SystemExit("不能登记通过，请核独立性、检查与项目门槛")
    comments = report.get("comments", [])
    if not isinstance(comments, list):
        raise SystemExit("行内评论应为数组")
    for c in comments:
        if (not isinstance(c, dict) or set(c) != {"path", "side", "line", "body"}
                or not valid_text(c["path"]) or not valid_text(c["body"])
                or c["side"] not in ("LEFT", "RIGHT") or type(c["line"]) is not int or c["line"] < 1):
            raise SystemExit("行内评论需要 path、side (LEFT/RIGHT)、正整数 line 和 body")


def record(root, file, item, history, report, rev, shift=None):
    if shift is not None:
        active = read(root / ".nightwatch/shift.json", {})
        key = f"pr:{item['number']}"
        if (not shift or active.get("shift") != shift or active.get("ended") or active["until"] <= time.time()
                or active.get("failed") or active["seen"].get(key) != rev or key in active.get("taken", {})):
            raise SystemExit("本班未覆盖该 PR 版本或已经接管，先核对值班记录")
    if history and history[-1].get("sending"):
        raise SystemExit("上次结果不明，先 reconcile")
    if item["rev"] != rev:
        raise SystemExit("审查期间版本、账号或条件已变，重新 scan 补核")
    validate(report)
    if report["verdict"] == "pass":
        stop, hold = restrictions(local_work(root), item)
        if stop or hold:
            raise SystemExit("不能登记通过。" + "、".join(stop + hold))
    if history:
        last = history[-1]
        if (last.get("shift") == shift and last["item"] == item and last["report"] == report
                and not (last.get("rejected") or last.get("sent"))):
            return dict(number=item["number"], token=last["token"], verdict=last["verdict"], head=item["head"])
    token = github.digest([item, report, len(history), shift])
    row = dict(item=item, report=report, verdict=report["verdict"], at=stamp(), token=token, shift=shift)
    save(file, history + [row])
    return dict(number=item["number"], token=token, verdict=row["verdict"], head=item["head"])


def check_submit(root, history, item, args):
    if not history or history[-1]["token"] != args.token:
        raise SystemExit("审批记录不匹配，请核账号、仓库和最后一轮记录")
    row = history[-1]
    if row.get("shift") != getattr(args, "shift", None):
        raise SystemExit("审查记录不属于本次委托，不能跨班使用")
    if args.token != github.digest([row["item"], row["report"], len(history) - 1, row.get("shift")]):
        raise SystemExit("本机审查记录或草稿发生变化，请重新核对")
    if row.get("sending") or row.get("sent") or row.get("rejected"):
        raise SystemExit("已经请求过该动作，不重复提交。明确被拒后请修正并重新记录")
    if row["item"]["rev"] != item["rev"]:
        raise SystemExit("PR、主线、账号、权限或检查已变，重新 scan 补核")
    stop, hold = restrictions(local_work(root), item)
    if args.action == "approve":
        stop += hold
    if stop:
        raise SystemExit("暂停提交。" + "、".join(stop))
    report = row["report"]
    validate(report, submitting=True)
    mine = item["mine"] or {}
    if (mine.get("state") == github.STATES[args.action] and (mine.get("commit") or {}).get("oid") == item["head"]):
        raise SystemExit("GitHub 已有本人对相同提交的同一决定，不重复提交")
    if args.action != "comment" and (report.get("independent") is not True or
            report["verdict"] != {"approve": "pass", "request_changes": "fix"}[args.action]):
        raise SystemExit("审批动作与独立审查结论不符")
    for old in history:
        if (old.get("sent", {}).get("action") == args.action and old["item"]["head"] == item["head"]
                and (args.action != "comment" or old["report"]["body"] == report["body"])):
            raise SystemExit("同一提交已执行过此动作，不重复提交")
    if not valid_text(args.quote):
        raise SystemExit("缺少本人对此动作的明确授权原话")
    if not row.get("shift"):
        import nightwatch  # 它也要用这份脚本，用到再加载
        if nightwatch.active(read(root / ".nightwatch/shift.json", {})):
            raise SystemExit("值班期间不能用手动入口代批，请先交班")


def reconcile(file, history):
    if not history or "sending" not in history[-1]:
        raise SystemExit("没有在途审批")
    row = history[-1]
    sent = github.receipt(row["item"], row["sending"])
    row["sent"] = {**row.pop("sending"), **sent}
    save(file, history)
    return public_receipt(row)


def submit(root, file, history, item, args, authorize):
    check_submit(root, history, item, args)
    row = history[-1]
    if row.get("shift"):
        if not authorize:
            raise SystemExit("值班提交必须复核本班授权")
        authorize(item)
    row["sending"] = dict(action=args.action, quote=args.quote, at=stamp(),
                          marker=f"<!-- wf-approver:{secrets.token_hex(16)} -->")
    save(file, history)
    try:
        github.post(item, args.action, row["report"], row["sending"]["marker"])
    except github.Rejected as exc:
        row["rejected"] = {**row.pop("sending"), "reason": str(exc)}
        save(file, history)
        raise SystemExit(f"GitHub 拒绝本次 Review，请修正后重新核对。{exc}")
    except (SystemExit, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"提交结果不明，尝试查回执。{exc}", file=sys.stderr)
    return reconcile(file, history)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("scan", help="只查 main PR，省略编号查全部").add_argument("pr", nargs="?")
    for cmd in ("history", "record", "submit", "reconcile"):
        sub = commands.add_parser(cmd)
        sub.add_argument("pr")
        if cmd == "record":
            sub.add_argument("rev", help="scan 给出的版本码，从标准输入读审查 JSON")
            sub.add_argument("--shift", help="值班审查绑定当班班号")
        if cmd == "submit":
            sub.add_argument("token", help="record 返回的本轮审查码")
            sub.add_argument("action", choices=github.STATES)
            sub.add_argument("--quote", required=True)
    args = parser.parse_args()
    if os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT"):
        raise SystemExit("开发副本不操作 PR 审批")
    return execute(state(), github.number(args.pr), args)


def execute(root, number, args, authorize=None):
    if args.cmd == "scan":
        binding, items = github.fetch(number)
        work = local_work(root)
        return dict(**binding, items=[summary(root, item, work) for item in items.values()])
    report = json.load(sys.stdin) if args.cmd == "record" else None
    binding, _ = github.fetch(number, identity_only=True)
    file = ledger(root, dict(**binding, number=number))
    if args.cmd == "history":
        return read(file, [])
    with locked(file) as history:
        if args.cmd == "reconcile":
            return reconcile(file, history)
        if args.cmd == "submit" and history and history[-1]["token"] == args.token:
            reviewed = history[-1]["item"]
            if any(reviewed[k] != v for k, v in binding.items()) or reviewed["number"] != number:
                raise SystemExit("仓库、PR、权限或账号已变")
            github.check_authors(reviewed)
        current, items = github.fetch(number)
        if binding != current:
            raise SystemExit("GitHub 身份或权限变化")
        if args.cmd == "record":
            return record(root, file, items[number], history, report, args.rev, args.shift)
        return submit(root, file, history, items[number], args, authorize)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as error:
        sys.exit(f"审批数据未核实。如已发请求请先 reconcile。{error}")
