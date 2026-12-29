"""普通委托的额外加派和质疑。只有实际使用才留一份本机记录。"""
import argparse
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
import task_docs

LIMIT = {"add": 2, "challenge": 1}


def scope(request):
    task = os.environ.get("WF_TASK")
    if not task:
        if not request:
            raise SystemExit("请用 --request 指定本次委托的唯一英文短名")
        # 与 wf 的 SHARED 同源。只读查余额不能借 wf docs 创建任务目录。
        common = subprocess.check_output(["git", "rev-parse", "--git-common-dir"], text=True).strip()
        main = Path(common).resolve().parent
        return main.with_name(main.name + ".tasks"), request
    if request is not None or not os.environ.get("WF_DOCS"):
        raise SystemExit("任务会话沿用队列委托号，需有 WF_DOCS，不能另指定 --request")
    work = Path(os.environ["WF_DOCS"])
    if work.name != "work" or work.parent.name != task:
        raise SystemExit("WF_DOCS 与任务不符")
    shared = work.parent.parent
    return shared, request_for(shared, task)


def request_for(shared, task):
    rows = [line for line in task_docs.regular_path(shared / "queue.md").read_text().splitlines()
            if (m := task_docs.ROW.fullmatch(line)) and m[1] == task]
    if len(rows) != 1:
        raise SystemExit(f"队列中找不到唯一的任务 {task}，请核对原委托")
    return task_docs.request_id(rows[0]) or task


def paid_handoffs(shared, key):
    """回执只证明用量下限。旧记录每个曾接手的额外事项至少扣一次，复验不重复算。"""
    path = task_docs.regular_path(shared / ".handoffs" / f"{key}.json")
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text())
        if data["request"] != key:
            raise ValueError("委托号不符")
        rows = data["items"].values()
        paid = sum(1 for row in rows if not row["planned"] and any(r.get("by") for r in [row, *row["history"]]))
        return max(paid, max((row.get("add_used", 0) for row in rows), default=0))
    except (ValueError, AttributeError, KeyError, TypeError) as exc:
        raise SystemExit(f"委托 {key} 的交接记录异常，先核对原件") from exc


def use(shared, key, action, *, before_charge=None, amount=1):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
        raise SystemExit("委托号只认英文小写、数字和中间的短横线")
    file = task_docs.regular_path(shared / ".team" / key)
    minimum = paid_handoffs(shared, key)
    if not file.exists():
        if minimum:
            raise SystemExit(f"委托 {key} 有接手回执，用量记录已丢失，先核对原件")
        if action == "status":
            return Counter(), False
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # 多个 planner 可能同时要最后一个名额。锁住同一个文件读、判、追加，不在续跑时清零。
    with file.open("r" if action == "status" else "a+") as record:
        fcntl.flock(record, fcntl.LOCK_SH if action == "status" else fcntl.LOCK_EX)
        record.seek(0)
        data = record.read()
        used = Counter(data.splitlines())
        if (data and not data.endswith("\n")) or used["add"] < minimum or any(n > LIMIT.get(k, 0) for k, n in used.items()):
            raise SystemExit(f"委托 {key} 的用量记录异常，先核对原记录")
        if action == "status":
            return used, False
        if amount <= 0 or used[action] + amount > LIMIT[action]:
            return used, True
        if before_charge:
            before_charge()
        record.write((action + "\n") * amount)
        record.flush()
        os.fsync(record.fileno())
        used[action] += amount
        return used, False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=[*LIMIT, "status"])
    parser.add_argument("--request", help="开跑前或单独受托时的委托号，任务内自动认")
    parser.add_argument("--role", help="额外咨询一个专业岗位，先核对当前项目启用的岗位 ID。只扣次，不启动会话")
    args = parser.parse_args()
    if args.role is not None:
        if args.action != "add" or os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT"):
            raise SystemExit("仅原接单人可为额外咨询指定岗位。")
        import role_skills
        import team_roles
        if not role_skills.common_dir():
            raise SystemExit("请在发起委托的项目根目录核对岗位。")
        rows = team_roles.lookup(Path(__file__).resolve().parents[1] / "cards", Path.cwd(), args.role)
        if len(rows) != 1 or rows[0]["id"] != args.role or rows[0]["coordinator"] or args.role == "approver":
            raise SystemExit("请按本项目可咨询的专业岗位 ID 指定。项目管理和 PR 审批沿用各自入口，未扣次。")
    try:
        shared, key = scope(args.request)
        used, full = use(shared, key, args.action)
    except (OSError, UnicodeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"无法核对委托余额，沿用已有分工：{exc}") from exc
    summary = f"委托号 {key} · 加派 {used['add']}/{LIMIT['add']} · 质疑 {used['challenge']}/{LIMIT['challenge']}"
    if full:
        raise SystemExit(summary + " · 本项已用完，沿用已有分工")
    print(summary + (f" · 咨询 {args.role} · 未启动会话" if args.role else ""))


if __name__ == "__main__":
    main()
