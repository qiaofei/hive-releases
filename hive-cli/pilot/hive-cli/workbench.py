"""Local continuity operations. Use only the plugin bundle for recording and reading."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from board import BUG, DONE, TITLE
from template.workflow.engine.tools.work_records import identity, row_identity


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
                and any(call in files[0].read_text() for call in ("work.command(", "work.before_config("))
                and re.search(r"^SCHEMA = 1$", files[1].read_text(), re.M) is not None)
    except (OSError, UnicodeError):
        return False


def command():
    return "workflow/engine/wf work" if supported() else f"python3 -IB {shlex.quote(str(BUNDLED))} work"


def flow_command():
    # W- tickets also work before a pinned checkout learns the new commands.
    return f"{shlex.quote(sys.executable)} -IB {shlex.quote(str(BUNDLED))} work"


def task_names(text):
    """The short names in a 任务 cell. A Bug may write <who>/<name> · PR #7."""
    words = (word.rpartition("/")[2] for word in re.split(r"[\s,，、;；·]+", text))
    return [w for w in words if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", w) and not w.isdecimal()]


def link_rows(rows, base):
    for row in rows:
        if row.get("intents"):
            row["workId"] = "job:" + identity(base, row["table"], row["ref"], row["rid"])
            row["workRow"] = row_identity(base, row["table"], row["rid"])
        if tasks := task_names(dict(row["fields"]).get("任务", "")):
            row["tasks"] = tasks


def originals(project, tables, work):
    """What the original behind each piece of local work says now. The board leaves finished ones out."""
    cli, found = project.cli, {}
    ids = {row["id"]: row["id"] for row in work}
    keys = {row["workRow"]: row["id"] for row in work if row.get("workRow")}
    for table, records in tables.items():
        for raw in records:
            ref = cli.plain(raw.get("编号")).strip()
            if not ref or raw.get("节点"):
                continue
            job = ids.get("job:" + identity(project.base, table, ref, raw["record_id"])) or keys.get(
                row_identity(project.base, table, raw["record_id"]))
            tasks = ["dev:" + name for name in task_names(cli.plain(raw.get("任务")))]
            for key in filter(None, [job, *(ids.get(name) for name in tasks)]):
                state = (cli.plain(raw.get("处理状态")).strip() or "新") if table == BUG else cli.state(table, raw)
                title = cli.plain(raw.get(TITLE[table])).strip() or cli.plain(raw.get("内容")).strip()
                found[key] = dict(ref=("#" if table == BUG else "") + ref, title=title[:180], state=state, done=state in DONE,
                                  tasks=[name[4:] for name in tasks])
    return found


def overview():
    try:
        reply = invoke("list", "--json", "--desk", "--limit", "80")
        return dict(reply, legacy=not supported(), command=command(), flowCommand=flow_command())
    except Problem as error:
        return dict(rows=[], total=0, warnings=[str(error)], unavailable=True)


def book(result, *, action, table, ref, **fields):
    tool = command()
    current = (ENGINE / "tools/commission.py").is_file() and supported()
    data = invoke("_panel", payload=dict(op="reserve", action=action, table=table, ref=ref, supports_project=current, **fields))
    if "review" in data:
        return dict(ok=False, error=data["warning"], review=data["review"])
    booking = data["booking"]
    key, rev = "job:" + booking["key"], booking["rev"]
    lead = f"\n\n工作台委托 {key}，本轮 {rev}。{data['advice']}先运行 {tool} show {key}，"
    if supported():
        lead += "照 workflow/engine/tools/work.md 接手和登记。"
    else:  # An older engine has no work.md to point at.
        lead += ("核对本轮、原授权、原单和在途工作。"
                 "若已接回、过期、另有人在办或原单有变，停下核对，不重复开工。"
                 f"接手时先用 {tool} note {key} --rev {rev} --state doing --summary '已接手' "
                 "--next '下一步' --evidence '本会话的接手依据'，把示例换成简短事实。"
                 "每次按返回的新修订续记，重要进展、等决定、卡住、结果不明、交回分别用 doing、decision、blocked、uncertain、delivered。"
                 "交回附 --evidence 原件位置，结果不明先查证，带 --reconcile 和依据解除。仅主接单人维护，子任务只读。"
                 "若因升级路径失效，查「助理在办」的交接单获取当前命令。未记成要明说「没登记」，先核实本轮再行动。"
                 "记录只写可共享的摘要，不写密钥、聊天正文或样本。记录不增加授权。")
    lead += ("我交代的做完就记 delivered，不为等别人留着。这件事本身还差我一句话才算完，就先记 decision，我答完再记 delivered，顺带问的小事不算。"
             "要我接着做什么，写我点得到的按钮名：要测，需求是「请 Hive 测试」，Bug 是「请 Hive 复测」；"
             "待办待确认、需求待验收，写「确认通过」或「退回」；需求待确认写「认下需求」；"
             "Bug 待验收只有提出人是我才写「确认通过」，不是就让我回一句话，由你改；别的是「改状态」。"
             "要我看页面就开好给地址，别让我打命令。停进程只按自己起的进程号，不用 pkill -f。")
    if data.get("project"):
        lead = (f"\n\n本次按项目自主等级办理。原委托 {key}，修订 {rev}。"
                f"先在发起工作区读 {tool} show {key}，核实本轮、原件、已发送回执和授权。"
                f"接手用 {tool} note {key} --rev {rev} --state doing --summary '已接手' "
                "--next '核对交付范围' --evidence '本会话已核原单及启动回执' --json。"
                f"按返回的修订用 {tool} options {ref} --job {key} --rev <当前修订> --json。"
                "原单及授权一致且 run 为真才执行返回的 start 参数列表一次。"
                "按 workflow/engine/tools/work.md 等到结果，向本人报告。只交本机候选。"
                "引擎接手后自动记进展。勿另开委托、建普通任务或手填通过。回执不明先核原件，勿重发。")
    return dict(prompt=result["prompt"] + lead, booking=booking, project=bool(data.get("project")), track=True)


def answer(name, ask, words):
    """Hands the person's reply to the task that stopped for it. The engine makes every check it makes in a terminal."""
    item = invoke("show", "dev:" + name, "--json")["item"]
    if not item.get("answer"):
        raise Problem("它已经不在等你回话了，刷新看看。")
    if item.get("ask") != ask:
        raise Problem("它刚换了一个问题，看过再答。")
    home = Path(item["home"])  # Only the checkout that started a task may go on with it.
    try:
        reply = subprocess.run([sys.executable, "-B", str(home / "workflow/engine/wf"), "start", name, words], cwd=home,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except OSError:
        raise Problem("没接上，起它的那份代码不在了 · " + str(home)) from None
    if reply.returncode:
        raise Problem("没接上。" + (reply.stderr.strip()[-240:] or "在项目里运行 wf status 核对。"))
    return dict(message="告诉它了，正接着做。")


def operation(req):
    op = req["op"]
    if op == "work-answer":
        return answer(req["name"], req.get("ask"), req["text"].strip())
    if op == "work-drop":
        invoke("_panel", payload=dict(op="drop", key=req["name"]))
        return dict(message="不做了，已收起。分支和文件都还在。")
    if op == "work":
        return dict(work=overview())
    if op == "work-detail":
        reply = invoke("show", req["workId"], "--json")
        entry = reply["item"]
        if entry.get("flow"):
            reply["document"] += f"\n    当前查阅命令 · {flow_command()} show {entry['id']}\n"
        elif entry.get("rev") and not entry["closed"]:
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
