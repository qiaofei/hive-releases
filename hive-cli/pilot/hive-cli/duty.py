"""The unattended switch, how often it looks and the five levels, through the project's own `wf night`.

Everything here is on this machine. The engine holds the shift and both settings and does the
enforcing, so a click here and a sentence in a chat change the same thing. No Lark.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from template.workflow.engine.tools.hive_paths import engine as engine_path

ENGINE = engine_path()
SAID = "在 Orca 面板上点的"
OFTEN = 5  # Minutes between looks until a project has its own, as the panel before this one had it.
MONTH = timedelta(days=30)  # Engines before 15.21 need an end. The switch is what ends it.


class Refused(SystemExit):
    pass


def night(*args):
    try:
        done = subprocess.run([sys.executable, "-B", str(ENGINE / "wf"), "night", *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        raise Refused("值班命令没回话，请稍后刷新，或在项目里运行 wf night status。") from None
    if done.returncode:
        raise Refused((done.stderr.strip().splitlines() or ["值班命令没跑成，请在项目里运行 wf night status。"])[-1][:240])
    return done.stdout


def report(text):
    """The handover report, by its own headings: each stands after an empty line. What comes before is already on the strip."""
    found, before = [], None
    for line in text.splitlines():
        before, last = line, before
        if last == "" and re.fullmatch(r"\S.*：", line):
            found.append(dict(title=line[:-1], lines=[]))
        elif found and line.strip():  # Neither a bullet nor indented: older engines leave the line breaks of a question as they were.
            found[-1]["lines"].append(line.removeprefix("- ") if line.startswith(("- ", "  ")) else "  " + line)
    return found


def decisions(now):
    """Show the last verified version of each original, and what was delivered on it. Never infer pickup from eligibility."""
    if not now.get("active") or now.get("failed") or "assistance" not in now:
        return []
    labels = {"assist": "助理待判断", "assisting": "助理办理中", "delivered": "助理已交成果",
              "hold": "待核实", "verify": "待核实开工", "plan": "待出方案", "reply": "待核实回复"}
    latest = {e["key"]: e for e in now["journal"] if e.get("key") and e.get("rev") == now["seen"].get(e["key"])}
    rows = []
    for key, item in now.get("queue", {}).items():
        action = item["action"]
        reason = item["reason"]
        ticket = now["assistance"].get(key, {})
        if key in now.get("taken", {}):
            label = "你已接回"
        elif key in now.get("pending", {}):
            label = "等你决定"
        elif ticket.get("result"):  # Stays readable after the original, the mode or the level changes.
            action, label = "delivered", "助理已交成果" + ("，原单或授权后来变了" if ticket["rev"] != now["seen"].get(key) else "")
        elif action == "assist" and latest.get(key, {}).get("action") == "note":
            action, label, reason = "deferred", "暂不接手", latest[key]["evidence"]
        elif action in labels and item["kind"] in ("待办", "调研", "需求", "bug", "沟通"):
            label = labels[action]
        else:
            continue
        if action in ("verify", "reply", "plan") and key in latest:
            continue
        if action != "assisting" and not ticket.get("result"):
            ticket = {}
        rows.append(dict(key=key, title=item.get("title", ""), fingerprint=item.get("fingerprint"), label=label, action=action,
                         reason=ticket.get("basis") or reason, result=ticket.get("result", ""),
                         evidence=ticket.get("evidence", "")))
    return rows


def read():
    """What the strip shows. None: this project's Hive has no shifts at all."""
    if not (ENGINE / "tools/nightwatch.py").is_file():
        return dict(duty=None)
    leveled = (ENGINE / "tools/night_level.py").is_file()
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(night, "status"), pool.submit(night, "status", "--brief")]
        level = pool.submit(night, "level") if leveled else None
        now, brief = json.loads(jobs[0].result()), jobs[1].result()
        level = json.loads(level.result()) if level else {}
    queue = now.get("queue", {})
    sections = report(brief) if now.get("shift") else []
    until = now.get("deadline") and now["until"]
    if until and not leveled and until > (datetime.now() + MONTH / 4).timestamp():
        until = None
    return dict(duty=dict(
        assistant=(ENGINE / "tools/night_assist.py").is_file() and (not now["active"] or "assistance" in now),
        decisions=decisions(now), readonly=now.get("scope", {}).get("readonly", False),
        active=now["active"], until=until, next=now.get("next"),
        every=(now["every"] or (15 if now["active"] else OFTEN)) if leveled else None, began=now.get("started", ""), ended=now.get("ended", ""),
        why=now.get("reason", ""), mode=now.get("mode", ""), read=now.get("last_read"), failed=(now.get("failed") or "")[:240],
        level=level.get("level"), broken=level.get("broken", False), levels=level.get("levels"),
        busy=sum(task["phase"] == "running" for task in now.get("tasks", {}).values()),
        order=[dict(key=o["key"], title=queue.get(o["key"], {}).get("title", ""), why=o["why"]) for o in now.get("order", [])[:5]],
        todo=sum(not line.startswith("  ") for s in sections if s["title"] == "要你做的" for line in s["lines"]),
        report=sections))


def level(req):
    value = req.get("level")
    if type(value) is not int or not 1 <= value <= 5:
        raise Refused("请选 L1 到 L5。")
    night("level", f"L{value}", "--quote", SAID)
    return read()


def every(req):
    value = req.get("every")
    if type(value) is not int or not 5 <= value <= 60:
        raise Refused("请选多久看一次。")
    night("every", str(value))
    return read()


def end(req):
    """Stops at once. Work already sent out stops at its next checkpoint."""
    night("end")
    return read()


def begin(req):
    """The words for the chat that will hold the shift. It is the session itself that opens the shift."""
    now = read()["duty"]
    if not now:
        raise Refused("这个项目的 Hive 没有值班，请先升级。")
    if now["active"]:
        raise Refused("已经在值班了。")
    how = f"到 {(datetime.now().astimezone() + MONTH).isoformat(timespec='minutes')} 交班。范围和授权照这个项目现在的设置。"
    if now["levels"]:  # What the strip showed is what it goes by, written down. Without a level picked, the strictest.
        if now["level"] is None:
            night("level", "L1", "--quote", SAID)
        night("every", str(now["every"]))
        how = "一直值到我叫停。多久查一次表、范围、授权和等级照这个项目现在的设置。"
    if now["assistant"]:
        how += "照值守员卡逐条判断，遇到 assist 由助理核实后接手并交本地成果，需要本人决定就用 ask。"
    return dict(prompt=f"自动值班，{how}我不在电脑前，不用等我回话，直接开班。要问我的用 ask 记着，我看到了来这个会话里回。"
                       "我会在面板上关班，关了就照常写交班，不用核是谁关的。")


OPS = {"duty": lambda req: read(), "duty-level": level, "duty-every": every, "duty-end": end, "duty-begin": begin}
