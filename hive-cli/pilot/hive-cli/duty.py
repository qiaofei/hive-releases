"""The unattended switch, how often it looks and the shared three levels, through the project's own `wf night`.

Everything here is on this machine. The engine holds the shift and both settings and does the
enforcing, so a click here and a sentence in a chat change the same thing. No Lark.
"""
import contextlib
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
ANSWERED = "在 Orca 面板上答的："  # The words that open the shift tell the chat to take an answer marked so as the person's own.
OFTEN = 15  # Same default as wf night.
MONTH = timedelta(days=30)  # Engines before 15.21 need an end. The switch is what ends it.
WORKING = ("starting", "setup", "slot", "running", "gating", "queued", "quota", "after")
KINDS = {"NO.": "需求", "bug:": "bug", "DB-": "待办", "R-": "沟通", "DY-": "调研", "pr:": "pr"}
NUMBER = re.compile(r"(?:[^·]{1,12} · )??((?:NO\.|bug:|DB-|R-|DY-|pr:)\d+)(?!\w)")
WROTE = re.compile(r"写进\S{0,4}原[行单]|[并已]读回")  # What the shift changed in Lark on the person's word.
ENTRY = re.compile(r"\d{4}-\d\d-\d\dT\S+ · (?:.*? · )??(项目助理\S*|审批人|助理\S*|本人\S*)(?: · |$)")
# Documents only: what the panel may open. The panel makes the same ones into links.
FILE = re.compile(r"(?<![A-Za-z0-9_.~/-])(?:/|\.\./)[^\s，。；：、「」（）`]+\.(?:md|txt|html?|pdf|docx?|xlsx?|pptx?|csv|json|png|jpe?g)(?![\w.])", re.I)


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


def split(lines):
    """One list per item: its line and what is indented under it."""
    items = []
    for line in lines:
        if items and line.startswith("  "):
            items[-1].append(line)
        else:
            items.append([line])
    return items


def tidy(sections, now):
    """What one minute is enough for. The full log stays in the chat and in `wf night status`."""
    queue, pending = now.get("queue", {}), questions(now)
    unsure = {key for key, item in queue.items() if item.get("kind") == "需求" and str(item.get("reason")).startswith("待本人确认")}
    half = [] if now.get("active") else [key for key, job in now.get("assistance", {}).items() if not job.get("result")]
    if half:
        line = f"助理写到一半：{'、'.join(half)}，下次打开接着交"
        if not any(part["title"] == "做了什么" for part in sections):
            sections = [*sections, dict(title="做了什么", lines=[])]
        sections = [dict(part, lines=[line, *part["lines"]]) if part["title"] == "做了什么" else part for part in sections]
    settled = {key for key in now.get("pending", {}) if key not in pending}
    found, confirmations = [], []
    for part in sections:
        items, waiting, asked = [], [], set()
        for item in split(part["lines"]):
            item = [line.replace("……见报告", "……").replace(" · 值守员", " · 项目助理") for line in item]
            item[0] = re.sub(r" · 开发团队 · \S+ · 在跑：.*", " · 开发团队正在做", item[0])  # Step by step is on 进行中.
            item = [re.sub(r"^  原交件 · .*? · ", "  报告 · ", line) for line in item]
            key = (NUMBER.match(item[0]) or [None, None])[1]
            if part["title"] == "做了什么":
                entry = ENTRY.match(item[0])
                # Its own log: read, asked, answered, picked up. What it did for the person has another name. A draft it
                # wrote stays, and so does what it wrote to Lark, in a sentence or two.
                if entry and entry[1].startswith("本人"):
                    continue
                if (entry and entry[1] in ("项目助理", "项目助理问本人", "助理接手")
                        and not any(re.search(r"\.(?:tasks|wt)/", path) for path in FILE.findall("\n".join(item)))):
                    if entry[1] != "项目助理" or not WROTE.search(item[0]):
                        continue
                    item = [item[0] if len(item[0]) <= 200 else (item[0][:200].rpartition("。")[0] or item[0][:200]) + "。"]
            elif part["title"] == "要你做的":
                if "问题号 " in "".join(item):
                    if key in settled:
                        continue
                    asked.update([key] if item[0].startswith("待本人决定") else [])
                elif key in unsure and key not in pending and item[0].startswith("待核实"):
                    waiting.append(key)
                    continue
            item[0] = item[0].replace(" · 项目助理 · 项目助理", " · 项目助理", 1)  # It tends to sign its notes itself.
            items.append(item)
        items = [item for item in items  # One matter, one line: its question already says why it stopped.
                 if "问题号 " in "".join(item) or (NUMBER.match(item[0]) or [None, None])[1] not in asked]
        if waiting:
            # Keep the report compact without dropping any IDs. Older panels use this
            # line to find the originals, so it must match the structured inbox.
            waiting = list(dict.fromkeys(waiting))
            confirmations.extend(waiting)
            at = max((i + 1 for i, item in enumerate(items) if "问题号 " in "".join(item)), default=0)
            items.insert(at, [f"{len(waiting)} 条需求等你认下 · " + "、".join(waiting)])
        if items:
            found.append(dict(title=part["title"], lines=[line for item in items for line in item]))
    return found, confirmations


def questions(now):
    """The open questions whose record is still on the shift's list. An old engine keeps one after its record was dealt with."""
    scope, queue = now.get("scope", {}), now.get("queue", {})
    whole = now.get("last_read") and not now.get("failed") and not scope.get("ids")
    seen = lambda key: whole and (not scope.get("only") or KINDS.get(re.match(r"\D*", key)[0]) in scope["only"])
    return {key: ask for key, ask in now.get("pending", {}).items() if key in queue or not seen(key)}


def takes(now, level):
    """What the shift does by itself with a need that has just been confirmed: start it, plan it, or nothing."""
    if not now.get("active") or now.get("scope", {}).get("readonly"):
        return ""
    return "start" if level == 3 and now.get("policy", {}).get("needs") else ""


def notes(now):
    """What this shift did not look at, for the top of the report."""
    scope = now.get("scope", {})
    missed = ["PR" if kind == "pr" else kind for kind in KINDS.values() if scope.get("only") and kind not in scope["only"]]
    said = "这一班只看：" + "、".join(scope["ids"]) if scope.get("ids") else "这一班没看：" + "、".join(missed) if missed else ""
    return [line.replace("bug:", "bug ") for line in [said, *now.get("notes", [])] if line]


def pulls():
    """Where this repository's PRs are, for the ones a record names only by number."""
    try:
        origin = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = re.fullmatch(r"(?:https://(?:[^@/]+@)?|ssh://git@|git@)github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?", origin)
    return f"https://github.com/{found[1]}/pull/" if found else ""


def handover(now, brief):
    """Both reads must agree on the exact task and PR. Older project engines may only have prose."""
    sections = report(brief)
    verified = set()
    if now["active"] and not now.get("failed") and now.get("last_read"):
        for name, check in now.get("deliveries", {}).items():
            job = now.get("tasks", {}).get(name, {})
            key = job.get("key")
            item = now.get("queue", {}).get(key, {})
            if (check.get("code") == "merge" and check.get("checked_at") == now["last_read"]
                    and job.get("proof") and check.get("proof") == job["proof"]
                    and job.get("pr") and job.get("pushed") and job.get("record")
                    and item.get("record") == job.get("record") and item.get("action") == "follow"):
                title = f"{key} {item.get('title', '')}".rstrip()
                verified.add(f"合 PR · {title} · {job['pr']}")
    if not sections and now.get("tasks"):  # Before section headings, keep the original handover and links.
        todo = [f"待核实 · {j['key']} · {name} · {j['pr']}" for name, j in now["tasks"].items() if j.get("pr")]
        if todo:
            sections.append(dict(title="要你做的", lines=todo))
        sections.append(dict(title="做了什么", lines=brief.splitlines()))
    for part in sections:
        for i, line in enumerate(part["lines"]):
            if line.startswith("合 PR") and line not in verified:
                line = "待核实" + line.removeprefix("合 PR")
            if part["title"] == "做了什么":  # Old wf repeats its original imperative in the receipt.
                line = re.sub(r"^(\s*)做完了，PR 开好了等你合进 ([^：]+)：", r"\1历史交件 · 目标 \2 · ", line)
            part["lines"][i] = line
    return tidy(sections, now)


def decisions(now):
    """Show the last verified version of each original, and what was delivered on it. Never infer pickup from eligibility.
    A question and a delivered result outlast the shift and a failed read. The rest is advice on what was last read."""
    assistance, asked = now.get("assistance", {}), questions(now)
    running = {job["key"] for job in now.get("tasks", {}).values() if job["phase"] in WORKING}
    fresh = now.get("active") and not now.get("failed") and "assistance" in now
    labels = {"assist": "助理待判断", "assisting": "助理办理中", "delivered": "助理已交成果",
              "hold": "待核实", "verify": "待核实开工", "plan": "待出方案", "reply": "待核实回复"}
    latest = {e["key"]: e for e in now.get("journal", []) if e.get("key") and e.get("rev") == now["seen"].get(e["key"])}
    rows = []
    for key, item in now.get("queue", {}).items():
        action = item["action"]
        reason = item["reason"]
        ticket = assistance.get(key, {})
        ask = {}
        if fresh and key in now.get("taken", {}):
            label = "你已接回"
        elif key in asked:
            ask, action = asked[key], "ask"
            label = "你答过了" if ask.get("said") else "原问题待重核" if any(b.get("expired") for b in item.get("blockers", [])) else "等你决定"
        elif key in running:
            action, label, reason = "working", "开发团队正在做", "到「助理在办」看进度。"
        elif ticket.get("result"):  # Stays readable after the original, the mode or the level changes.
            action, label = "delivered", "助理已交成果" + ("，原单或授权后来变了" if ticket["rev"] != now["seen"].get(key) else "")
        elif not fresh or str(reason).startswith("待本人确认"):  # The row itself says that it waits to be confirmed.
            continue
        elif action == "assist" and latest.get(key, {}).get("action") == "note":
            action, label, reason = "deferred", "暂不接手", latest[key]["evidence"]
        elif action in labels and item["kind"] in ("待办", "调研", "需求", "bug", "沟通"):
            label = labels[action]
            if action in ("assist", "assisting"):
                reason = ""  # The same words for every one of them, and they are between the AIs.
        else:
            continue
        if action in ("verify", "reply", "plan") and key in latest:
            continue
        if not ticket.get("result"):
            ticket = {}
        rows.append(dict(key=key, title=named(item), fingerprint=item.get("fingerprint"), label=label, action=action,
                         reason=reason, result=plain(key, item.get("title"), ticket.get("result", "")),
                         evidence=ticket.get("evidence", ""), question=plain(key, item.get("title"), ask.get("question", ""))))
    return rows


def named(item):
    """The engine cuts a long name and points at the report. This is the report."""
    return (item.get("title") or "").replace("……见报告", "……")


def plain(key, title, text):
    """What a chat wrote often starts with the number and the name again, which stand above it here. It may be Markdown."""
    text = re.sub(r"\n\s*\n", "\n", re.sub(r"(?m)^#+ ", "", text))
    number, title = re.escape(key).replace(":", "[: #]*"), re.escape((title or "").removesuffix("……见报告"))
    return re.sub(rf"^{number}\s*(?:「?{title}」?)?\s*[：:，,·]?\s*", "", text) or text


def activity(now, sections, confirmations):
    """Index the actual records behind the report. Its prose folds confirmations and includes log entries
    for starts, pauses and notes, none of which is a completed item. Keep the report itself unchanged."""
    queue = now.get("queue", {})
    waiting, running, handled = {}, {}, {}

    def record(key, label):
        item = queue.get(key, {})
        return dict(key=key, title=named(item) or now.get("gone", {}).get(key, ""), label=label,
                    fingerprint=item.get("fingerprint"))

    # Reuse the checked handover (including its PR verification), never the raw engine recommendation.
    for section in sections:
        if section["title"] != "要你做的":
            continue
        for index, lines in enumerate(split(section["lines"])):
            text = lines[0]
            if confirmations and re.match(r"^\d+ 条需求等你认下 · ", text):
                for key in confirmations:
                    waiting.setdefault(key, record(key, "待认下需求"))
                continue
            key = (NUMBER.match(text) or [None, ""])[1]
            label = text.partition(" · ")[0] if key and not text.startswith(key) else "待核实"
            # Multiple reasons to look at the same original count once. Keep all of its lines.
            entry = waiting.setdefault(key or index, record(key, label))
            entry.setdefault("entries", []).append(index)
    for key, ask in questions(now).items():
        if not ask.get("said"):
            waiting.setdefault(key, record(key, "等你决定"))
    for name, task in now.get("tasks", {}).items():
        key = task["key"]
        # "away" alone is explicitly unverified in wf night, not a merge receipt.
        if now.get("landed", {}).get(name) not in (None, "", "away"):
            handled[key] = record(key, "PR 已合并")
        elif task.get("phase") in WORKING:
            running[key] = record(key, "开发团队正在做")
        elif (not now.get("active") and task.get("phase") == "need_human"
              and (task.get("result") or "").startswith("本班已结束或授权已撤销。")):
            running[key] = record(key, "待接续")
    for key, ticket in now.get("assistance", {}).items():
        if ticket.get("result"):
            handled[key] = record(key, "助理已交成果")
        elif key in queue and queue[key].get("action") == "assisting":
            running[key] = record(key, "助理办理中")
    receipts = {"reply": "已回复", "review": "已审查", "decide": "已作决定", "deliver": "助理已交成果"}
    for entry in now.get("journal", []):
        key, action = entry.get("key"), entry.get("action")
        if key and action in receipts:
            handled[key] = record(key, receipts[action])
            # The evidence behind a reply is private. The handover shows only the reply.
            detail = entry.get("result") or (action != "reply" and entry.get("evidence"))
            if detail and action != "deliver":
                handled[key]["detail"] = detail[:240]
    blocked = set(waiting).union(now.get("taken", {}), now.get("uncertain", {}), now.get("invalidated", []))
    return dict(mine=list(waiting.values()), work=[r for key, r in running.items() if key not in blocked],
                done=[r for key, r in handled.items() if key not in blocked and key not in running])


def look(req):
    """scan: something was just written here, so the shift looks at the table again and stops listing it as waiting.
    Engines that do not keep track of answers do not tell the waiting chat what such a look found."""
    if req.get("scan") is True and (ENGINE / "tools/nightwatch.py").is_file():
        now = json.loads(night("status"))
        if now["active"] and "answered" in now:
            with contextlib.suppress(Refused):  # What it saw last still stands.
                night("scan")
    return read()


def read():
    """What the strip shows. None: this project's Hive has no shifts at all."""
    if not (ENGINE / "tools/nightwatch.py").is_file():
        return dict(duty=None)
    leveled = (ENGINE / "tools/night_level.py").is_file()
    level = json.loads(night("level")) if leveled else {}
    unified = "revision" in level and len(level.get("levels", [])) == 3
    if unified:
        # Otherwise the first scan can finish between two processes and the
        # switch can show a successful scan with the previous (empty) report.
        now = json.loads(night("status", "--with-brief"))
        brief = now.pop("brief")
    else:
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(night, "status"), pool.submit(night, "status", "--brief")]
            now, brief = json.loads(jobs[0].result()), jobs[1].result()
    grade = (level.get("level") or 1) if unified else None
    queue = now.get("queue", {})
    sections, confirmations = handover(now, brief) if now.get("shift") else ([], [])
    until = now.get("deadline") and now["until"]
    if until and not leveled and until > (datetime.now() + MONTH / 4).timestamp():
        until = None
    return dict(duty=dict(
        assistant=(ENGINE / "tools/night_assist.py").is_file() and (not now["active"] or "assistance" in now),
        activity=activity(now, sections, confirmations),
        decisions=decisions(now), notes=notes(now), pulls=pulls() if sections else "",
        questions=[dict(id=ask["id"], key=key, question=ask["question"], said=ask.get("said", "")) for key, ask in questions(now).items()],
        # Engines that write this down take up half-done work in the next shift, and take an answer after a shift has ended.
        carries="after" in now, readonly=now.get("scope", {}).get("readonly", False),
        active=now["active"], until=until, next=now.get("next"),
        every=(now["every"] or (15 if now["active"] else OFTEN)) if leveled else None, began=now.get("started", ""), ended=now.get("ended", ""),
        why=now.get("reason", ""), mode=now.get("mode", ""), read=now.get("last_read"), failed=(now.get("failed") or "")[:240],
        takes=takes(now, grade), level=grade, broken=level.get("broken", False),
        levels=level.get("levels") if unified else None, unified=unified,
        scope=level.get("scope", []) if unified else [], revision=level.get("revision", "") if unified else "",
        acceptance=level.get("acceptance", True), discovery=level.get("discovery", False),
        projectDelivery=bool(level.get("project") or level.get("project_lost")),
        projectStale=bool(level.get("project_stale") or level.get("project_lost")),
        busy=sum(task["phase"] in WORKING for task in now.get("tasks", {}).values()),
        order=[dict(key=o["key"], title=named(queue.get(o["key"], {})), why=o["why"]) for o in now.get("order", [])[:5]] if grade in (2, 3) else [],
        todo=sum(not line.startswith("  ") for s in sections if s["title"] == "要你做的" for line in s["lines"]),
        report=sections))


def level(req):
    value = req.get("level")
    if type(value) is not int or not 1 <= value <= 3:
        raise Refused("请选 L1 到 L3。")
    args = []
    if "scope" in req:
        scope = req["scope"]
        if (not isinstance(scope, list) or any(k not in ("todo", "bug", "question") for k in scope)
                or len(set(scope)) != len(scope) or value == 1 and scope):
            raise Refused("请核对自动接单范围。")
        args.extend(["--scope", ",".join(scope) or "none"])
    for key in ("discovery", "acceptance"):
        if key in req:
            if type(req[key]) is not bool:
                raise Refused("请重新核对助理授权。")
            args.append(("--" if req[key] else "--no-") + key)
    if "every" in req:
        if type(req["every"]) is not int or not 5 <= req["every"] <= 60:
            raise Refused("请选多久看一次。")
        args.extend(["--every", str(req["every"])])
    if "expected" in req:
        if not isinstance(req["expected"], str) or not re.fullmatch(r"(?:[0-9a-f]{32})?", req["expected"]):
            raise Refused("请刷新后再调整助理授权。")
        args.extend(["--expect", req["expected"]])
    # Even a grade-only change must fail closed on an old five-level engine.
    if "expected" not in req:
        args.extend(["--expect", json.loads(night("level")).get("revision", "")])
    reason = SAID
    if req.get("watchOnly") is True:
        if value != 1 or "expected" not in req or req.get("acceptance") is not True:
            raise Refused("请核对原项目委托后退回 L1。")
        args.append("--watch-only")
        reason = "本人在 works 选择退出旧项目自主交付，按 L1 重新设置"
    night("level", f"L{value}", "--quote", reason, *args)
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


def answer(req):
    """The person's own words on an open question, into the shift's own record. The chat that holds it sees them there."""
    key, question, text = (req.get(name) for name in ("number", "question", "text"))
    if not all(isinstance(value, str) and value.strip() for value in (key, question, text)):
        raise Refused("先写下你的答复。")
    if len(text) > 1000:
        raise Refused("答复最多 1000 字，请删短一点。")
    for again in (False, True):
        now = json.loads(night("status"))
        ask = now.get("pending", {}).get(key, {})
        if ask.get("question") != question or ask.get("said"):
            raise Refused("这个问题已经变了，关掉重新打开看一眼。你写的字还在。")
        if not now["active"] and "after" not in now:
            raise Refused("这一班已经关了。打开开关，新的一班会接着问，到时再答。")
        try:
            night("answer", now["shift"], key, ask["id"], "--quote", ANSWERED + text.strip())
            return read()
        except Refused as why:
            if "在途" in str(why):
                raise Refused("它正在做这一件，等它停下再答。你写的字还在。") from None
            if again or "重新扫描" not in str(why) and "不符" not in str(why):
                raise Refused("没记上，你写的字还在。" + str(why).removeprefix("✗ ")) from None
        night("scan")  # The record was edited since the last look. The question stays the same, only its number moves on.


def show(req):
    """Opens a document that the report names, or shows it in its folder when this Mac has nothing to open it with."""
    said = read()["duty"]
    name = req.get("path")
    text = "\n".join([line for part in said["report"] for line in part["lines"]] + [row["result"] for row in said["decisions"]]) if said else ""
    if not isinstance(name, str) or name not in FILE.findall(text):
        raise Refused("报告里没有这个文件，请重新打开报告。")
    path = Path.cwd() / name
    if not path.is_file():
        raise Refused("这个文件不在了，可能已经清掉。")
    if subprocess.run(["open", str(path)], capture_output=True, timeout=20).returncode:
        subprocess.run(["open", "-R", str(path)], capture_output=True, timeout=20)
    return dict(opened=True)


def begin(req):
    """The words for the chat that will hold the shift. It is the session itself that opens the shift."""
    now = read()["duty"]
    if not now:
        raise Refused("这个项目的 Hive 没有值班，请先升级。")
    if now["active"]:
        raise Refused("已经在值班了。")
    if not now["unified"]:
        raise Refused("请先升级项目引擎，再按三档授权开启值守。")
    how = ("项目助理，请运行 wf night begin --works --mode autonomous，一直值到我叫停。"
           "按当前助理授权巡查。enqueue 交给 works 自动接单，勿在值守会话里代办、派工或发送。")
    return dict(prompt=f"自动值班，{how}我不在电脑前，不用等我回话，直接开班。"
                       "要问我的用 ask 记着。我会来这个会话里回，也会在 Orca 面板上答。"
                       f"面板上答的，本班记录里写着「{ANSWERED.rstrip('：')}」，那就是我说的，照办。"
                       "我会在面板上关班，关了就照常写交班，不用核是谁关的。")


OPS = {"duty": look, "duty-level": level, "duty-every": every, "duty-end": end, "duty-begin": begin,
       "duty-answer": answer, "duty-file": show}
