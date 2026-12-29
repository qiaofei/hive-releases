"""Local continuity operations. Use only the plugin bundle for recording and reading."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from template.workflow.engine.tools.work_records import identity


from template.workflow.engine.tools.hive_paths import engine as engine_path

ENGINE = engine_path()
BUNDLED = Path(__file__).resolve().parents[2] / "template/workflow/engine/wf"
MISSING = "未找到兼容的工作记录工具，请从模板仓根目录安装新版 Hive CLI。"
UNKNOWN = "无法核实工作记录。请检查本机 Git 仓库、原件和目录权限，避免重复交办。"


class Problem(Exception):
    pass


def invoke(*args, payload=None):
    if not BUNDLED.is_file():
        raise Problem(MISSING)
    try:
        result = subprocess.run([sys.executable, "-IB", str(BUNDLED), "work", *args], timeout=22,
                                capture_output=True, text=True, input=json.dumps(payload))
        if result.returncode:
            reason = result.stderr.strip()
            if reason and "\n" not in reason and not reason.startswith("✗"):
                raise Problem(reason[:240])
            raise Problem(UNKNOWN)
        reply = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise Problem(UNKNOWN) from exc
    if not isinstance(reply, dict) or type(reply.get("schema")) is not int or reply["schema"] != 1:
        raise Problem(MISSING)
    return reply


def supported():
    # Never probe an unknown wf by exit code: old versions print usage and succeed.
    try:
        files = [ENGINE / "wf", ENGINE / "tools/work_records.py", ENGINE / "tools/work.py", ENGINE / "tools/work_sources.py"]
        return (all(p.resolve() == p and p.is_file() for p in files)
                and "work.command(" in files[0].read_text()
                and re.search(r"^SCHEMA = 1$", files[1].read_text(), re.M) is not None)
    except (OSError, UnicodeError):
        return False


def command():
    return "workflow/engine/wf work" if supported() else f"python3 -IB {shlex.quote(str(BUNDLED))} work"


def link_rows(rows, base):
    for row in rows:
        if row.get("intents"):
            row["workId"] = "job:" + identity(base, row["table"], row["ref"], row["rid"])


def overview():
    try:
        reply = invoke("list", "--json", "--limit", "80")
        return dict(reply, legacy=not supported(), command=command())
    except Problem as error:
        return dict(rows=[], total=0, warnings=[str(error)], unavailable=True)


def book(result, *, action, table, ref, **fields):
    tool = command()
    data = invoke("_panel", payload=dict(op="reserve", action=action, table=table, ref=ref, **fields))
    if "review" in data:
        return dict(ok=False, error=data["warning"], review=data["review"])
    booking = data["booking"]
    key, rev = "job:" + booking["key"], booking["rev"]
    lead = (f"\n\n工作台委托 {key}，本轮 {rev}。{data['advice']}"
            f"主接单人在发起工作区先读 {tool} show {key}。核对本轮、原授权、原单和在途工作。"
            "若已接回、过期、另有人在办或原单有变，停下核对，不重复开工。"
            f"接手时先用 {tool} note {key} --rev {rev} --state doing --summary '已接手' "
            "--next '下一步' --evidence '本会话的接手依据'，把示例换成简短事实。"
            "每次按返回的新修订续记，重要进展、等决定、卡住、结果不明、交回分别用 doing、decision、blocked、uncertain、delivered。"
            "交回附 --evidence 原件位置，结果不明先查证，带 --reconcile 和依据解除。仅主接单人维护，子任务只读。"
            "若因升级路径失效，查「进行中」的交接单获取当前命令。未记成要明说「没登记」，先核实本轮再行动。"
            "记录只写可共享的摘要，不写密钥、聊天正文或样本。记录不增加授权。")
    return dict(prompt=result["prompt"] + lead, booking=booking)


def operation(req):
    op = req["op"]
    if op == "work":
        return dict(work=overview())
    if op == "work-detail":
        reply = invoke("show", req["workId"], "--json")
        entry = reply["item"]
        if entry.get("rev") and not entry["closed"]:
            # Read from the selected checkout of the same repo. A bundle path can change on upgrade.
            reply["document"] += f"\n    当前查阅命令 · {command()} show {entry['id']}\n"
        return reply
    if op == "work-reclaim":
        if req.get("confirm") is not True or not req["workId"].startswith("job:"):
            raise Problem("先核实原执行者已停和在途结果。")
        return invoke("reclaim", req["workId"], "--rev", req["rev"], "--confirmed-stopped",
                      "--evidence", req["evidence"], "--seen", req["seen"], "--json")
    if op == "work-resumed":
        return invoke("_panel", payload=dict(op="resumed", key=req["workId"].removeprefix("job:"), rev=req["rev"],
                                             terminal=req["terminal"]))
    if op == "work-unknown":
        return invoke("_panel", payload=dict(op="unknown-chat", locator=req.get("locator")))
    if op in ("work-receipt", "work-check"):
        return invoke("_panel", payload=dict(op=op[5:], key=req["booking"]["key"], rev=req["booking"]["rev"],
                                             status=req.get("status"), locator=req.get("locator"),
                                             checked=req.get("checked") is True))
    raise Problem("不支持这项工作操作。")
