"""wf night：一人一班。值班会话管判断，脚本管权限、查表、交班与开发出口。"""
import argparse
import contextlib
from datetime import datetime, timedelta, timezone
from functools import cache
from itertools import chain
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time

import night_assist
import night_board as board
import night_choices as choices
import night_delivery as delivery
import autonomy
import lark_cache
import night_level as levels
import night_pr
import task_docs
import work_records
from lark_common import throttled
from records_common import conf, die, modules

POLL = 900  # 没读到时最久隔这么久再试
FOREVER = datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp()  # 没定交班时间，一直值到本人叫停或会话关了。写成很远的时点，别处照旧比大小
FAILURES = (SystemExit, ValueError, OSError, subprocess.TimeoutExpired)
HELP = "交班后由人复核，用 wf start <短名> <本人的决定> 明确接管，仍只提 PR"
OVER = "本班已结束或授权已撤销。"  # 停在这句上的任务，同一个人再开班就接着做


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read(file):
    return json.loads(task_docs.regular_path(file).read_text()) if file.exists() else {}


def save(file, data):
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    task_docs.replace_bytes(file, json.dumps(data, ensure_ascii=False, indent=2).encode())


SHELLS = {"sh", "bash", "zsh", "dash", "fish", "ksh", "env", "sandbox-exec", "timeout", "nohup"}


def ps(pid, field):
    # 固定语言和时区：supervisor 和会话的环境可能不同，读出的开始时间才对得上。
    return subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True, timeout=10,
                          env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.strip()


def session():
    """开班的会话：从 wf 往上找，跳过每条命令现起的 shell，第一个就是 AI 会话（Claude Code、Codex…）或人的终端。"""
    pid = os.getppid()
    with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
        for _ in range(8):
            if os.path.basename(ps(pid, "comm")).lstrip("-") not in SHELLS:
                return dict(pid=pid, start=start) if (start := ps(pid, "lstart")) else None
            pid = int(ps(pid, "ppid"))
    return None


def session_open(shift):
    """班跟着开班的会话走：进程没了或 pid 被别的进程占了都算关了。旧班和查不到进程时照旧只看交班和截止。"""
    who = shift.get("session")
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        return not who or ps(who["pid"], "lstart") == who["start"]
    return True


def active(shift):
    return bool(shift and not shift.get("ended") and time.time() < shift["until"] and session_open(shift))


def closed(shift):
    """没交班、没到点却不在班：开班的会话关了。"""
    return bool(shift and not shift.get("ended") and time.time() < shift["until"] and not session_open(shift))


def deadline(args, holder):
    """没说到几点就一直值。认不出开班会话（holder 空）的，关了会话也停不下来，最多值一天。相对时长只在开班时换算一次，落盘前确认本机能显示。"""
    if args.minutes is None and args.until is None:
        return FOREVER if holder else time.time() + 86400
    try:
        if args.minutes is not None:
            if args.minutes <= 0:
                die("--minutes 需要正整数分钟数")
            until = time.time() + args.minutes * 60
        else:
            end = datetime.fromisoformat(args.until)
            if not end.tzinfo or end.timestamp() <= time.time():
                die("--until 需要带时区的未来绝对时间，如 2027-01-06T09:00:00+08:00")
            until = end.timestamp()
        datetime.fromtimestamp(until).astimezone()
        return until
    except (OSError, ValueError, OverflowError):
        die("交班时间无效，请用 --minutes 120 或 --until 加带时区的未来时间")


def jobs(wf):
    found = {}
    for name in wf.tasks():
        st = wf.load(name)
        if ticket := st.get("night") or st.get("night_history"):
            found[name] = {**st, "night": ticket}
    return found


def unfinished(job):
    return not (job.get("night_history") or job.get("pushed") or job.get("night_pr")) and job["phase"] != "merged"


def underway(wf, running):
    """还在跑的那几件的编号。盯它的进程已经没了的不算。"""
    return {job["night"]["key"] for name, job in running.items()
            if job["phase"] not in wf.ENDED and wf.work_process.supervisor(name, job) is not False}


def other_release(wf, name, job):
    """共享引擎换过版本：停下的、进程断了的任务仍归开工那版，本班这版不能替它续。"""
    return (job.get("runtime_id") != getattr(wf, "RUNTIME_ID", None) and unfinished(job)
            and (job["phase"] in wf.ENDED or wf.work_process.supervisor(name, job) is False))


def delegated(running, key, record, reserved=None):
    live = ((name, job["night"]) for name, job in running.items())
    return next((name for name, ticket in chain(live, (reserved or {}).items())
                 if ticket["key"] == key or record and ticket.get("record") == record), None)


def require_slot(wf, sid, running):
    # 本人接管后仍用旧票去重，但独立事项不必等待本人交付。
    for name, job in running.items():
        if not job.get("night_history") and job["night"]["shift"] == sid and job["phase"] not in wf.ENDED:
            die(f"本班还有 {name} 在跑，先接回结果")


def check_desk(wf, item):
    try:
        if claim := work_records.Desk(wf.STATE).claim(item["work_key"], item.get("work_row")):
            die(f"工作台已有委托 job:{claim['key']}，查原进度，不重复开工")
    except ValueError as error:
        die(str(error))


def follow_existing(wf, work, running, reserved):
    desk = work_records.Desk(wf.STATE)
    for key, item in work.items():
        if item["action"] in ("verify", "accept", "plan", "assist", "reply", "test", "signoff", "enqueue", "inspect") and item.get("work_key"):
            try:
                if claim := desk.claim(item["work_key"], item.get("work_row")):
                    item.update(action="follow", desk=True, reason=f"工作台已有委托 job:{claim['key']}，查原进度，不重复开工")
                    continue
            except ValueError as error:
                item.update(action="hold", desk=True, reason=str(error))
                continue
        if (item["action"] in ("verify", "accept", "plan", "assist", "enqueue", "inspect")
                and (name := delegated(running, key, item["row"]["record_id"], reserved))):
            if name in running and other_release(wf, name, running[name]):
                item.update(action="hold", reason=f"{name} 是更新前开工的，本班接不了。先交班，再用 wf start {name} <本人的决定> 按原版续上")
            elif name in running:
                item.update(action="follow", reason=f"已有委托 {name}，查原进度，不重复开工")
            else:
                why = f"已委托 {name}，本机任务记录缺失，核对原交件"
                item.update(action="hold", reason=why, blockers=[delivery.issue("missing_task", why, task=name)])


def progress(wf, shift, running):
    result = {}
    for name, st in running.items():
        ticket = st["night"]
        if ticket["shift"] != shift["shift"]:
            continue
        phase = st["phase"]
        if st.get("night_history"):
            phase = "已由人接管"
        elif phase not in wf.ENDED and (live := wf.work_process.supervisor(name, st)) is not True:
            phase = "进程已断，待人接管" if live is False else "进程身份待核，待人接管"
        if phase == "merged":
            phase = "已开 PR，合入与验收待核" if st.get("night_pr") else "已交出，待核实目标分支"
        result[name] = dict(key=ticket["key"], request=ticket.get("request", name), phase=phase,
                            contract=ticket.get("contract"), status=ticket.get("status"),
                            record=ticket.get("record"), proof=delivery.proof(shift, name, st), into=st.get("into"),
                            pr=st.get("night_pr"), result=st.get("said"), pushed=st.get("pushed"),
                            evidence=ticket.get("evidence"), report=str(wf.docs(name) / "report.md"))
    return result


def history(shift, live):
    # 交付后的 PR 和提交号不随任务文件被删或改写而丢失。
    tasks = dict(shift.get("tasks", {}))
    for name, job in live.items():
        old = tasks.get(name, {})
        # 出口先保存 PR，随后才结束任务。两次写入之间读到的记录还要更新。
        if job.get("proof") and old.get("proof") == job["proof"] and "contract" not in old:
            tasks[name] = dict(old, contract=job["contract"], status=job["status"])
        elif not old.get("pr") or (not old.get("proof") and old["pr"] == job["pr"] and old.get("pushed") == job["pushed"]):
            tasks[name] = job
    return tasks


def called(s, key):
    """编号带名字（需求名、bug 现象、沟通标题、PR 标题），名字取最近一次查到的，收了、回了离开清单的也记得。查不到只写编号。"""
    title = s.get("queue", {}).get(key, {}).get("title") or s.get("gone", {}).get(key)
    return f"{key} {title}" if title else key


def bare(s, key, text):
    """问题和记录常常又从编号名字说起。前面已经写了，去掉这一遍。"""
    number, _, title = called(s, key).partition(" ")
    if not title:
        return text
    number = re.escape(number).replace(":", "[: #]*")
    return re.sub(rf"^{number}\s*「?{re.escape(title)}」?\s*[：:，,·]?\s*", "", text) or text


def merging(name, url, away):
    """要本人合的 PR，和合完要拉到本地的，各一行。"""
    return f"拉到本地 · {name} · {levels.PULL}" if away else f"合 PR · {name} · {url}".rstrip(" ·")


def sections(s):
    """交班报告的抬头和四段：要你做的 · 做了什么 · 替你定了 · 查到没动的。brief 全列，overview 压成一屏。
    要你做的和查到没动的每行带编号，overview 照编号去重、认没看过的。"""
    state = "授权时段内" if s["active"] else s.get("reason", "到期")
    source = "查 PR" if s["scope"]["only"] == ["pr"] else "查表"
    head = [f"项目助理 · {s['owner']} · {s['shift']} · {state}",
            " · ".join([choices.MODES[s["mode"]], choices.CONTACTS[s["contact"]],
                        *(["放手到 " + levels.title(s["level"])] if s.get("level") else [])]),
            "  |  ".join([f"计划交班 {s['deadline']}" if s["deadline"] else "一直值到本人叫停" if s["active"] else "没定交班时间",
                          *([f"每 {s['every'] or levels.EVERY} 分钟{source}"] if s["active"] else []),
                          f"上次成功{source} {s['last_read'] or '尚未读全'}"])]
    if any(d["code"] == "merge" for d in s.get("deliveries", {}).values()):
        head.append(f"合并建议依据 {s['last_read']} 的扫描结果，操作前请核对最新提交")
    if s.get("failed"):
        head.append(f"{source}中断，以下沿用上次结果。{s['failed']}")
    if s.get("level_broken"):
        head.append("等级记录读不出，先按 L1 办。请本人重新选一次")
    if s["gaps"]:
        head.append(f"有 {len(s['gaps'])} 段{source}缺口，时间和原因见完整记录。")
    head.extend(s["notes"])
    if s.get("others"):
        head.append(f"另有 {s['others']} 条别人的 main PR 没点名请你审，没列。要看某条，交班后用 --id pr:<号> 开班")
    todo, done, decided, idle = [], [], [], []
    named = lambda key: called(s, key)
    pr = lambda name: "".join(f"PR #{n} " for n in re.findall(r"/pull/(\d+)$", s["tasks"][name]["pr"] or ""))  # 要他看的那个，点得开
    expired, told_so = set(), settled(s)
    for name, decision in s.get("deliveries", {}).items():
        if decision.get("expired"):
            key = s["tasks"][name]["key"]
            expired.add(key)
            todo.append((key, f"待核实 · {named(key)} · {pr(name)}{decision['reason']}"))
    for key, entry in s["pending"].items():
        recheck = entry.get("recheck")
        same = s.get("queue", {}).get(key, {}).get("record") == entry.get("record")
        subject = named(key) if same else key
        if entry.get("said"):
            done.append(f"{subject} · 本人答过了，等在做的那件停下就照办")
            continue
        if recheck and key not in expired:
            todo.append((key, f"待核实 · {subject} · {recheck['reason']}"))
        label = "原问题待重核" if recheck or key in expired else "待本人决定"
        question = bare(s, key, entry["question"]) if same else entry["question"]
        todo.append((key, f"{label} · {subject} · {question} · 问题号 {entry['id']}"))
        for cause in s.get("queue", {}).get(key, {}).get("blockers", []):
            if cause["code"] in ("unknown", "unconfirmed"):
                todo.append((key, f"待核实 · {named(key)} · {cause['reason']}"))
    for key in s["taken"]:
        if key in s.get("queue", {}) or any(t["key"] == key for t in s["tasks"].values()):  # 收了的不再列
            todo.append((key, f"本人接回 · {named(key)} · 不再派工，请核对在途结果"))
    for key in s["uncertain"]:
        todo.append((key, f"待核实 · {named(key)} 代接结果不明，勿重复写表"))
    for key in s.get("invalidated", []):
        todo.append((key, f"待核实 · {named(key)} 在途条件已变化，检查任务停点"))
    handled = {t["key"] for name, t in s["tasks"].items() if not landed(s, name)}
    told = {e["key"] for e in s["journal"] if e["action"] == "deliver"}
    for key, item in s.get("queue", {}).items():
        ticket = s.get("assistance", {}).get(key, {})
        if ticket.get("result") and key not in told:  # 上一班或一天以前交的，原单还没收，正文接着列
            changed = "，原单或授权后来变了，先核对" if ticket["rev"] != s["seen"].get(key) else ""
            done += [f"此前交付 · {key} {item.get('title', '')} · 助理已交本地成果{changed}",
                     "  " + ticket["result"], "  依据：" + ticket["evidence"]]
        if key in handled or key in s["uncertain"] or key in s["pending"] or key in s["taken"]:
            continue
        line = f"{key} {item.get('title', '')} · {item['reason']}"
        if item["action"] in ("assisting", "delivered"):
            if item["action"] == "assisting" and ticket["shift"] != s["shift"]:
                done.append("上班接续 · " + line)
            continue
        if key in told_so and re.match("待本人确认|.*请本人批", item["reason"]):
            idle.append((key, f"最近查表 · {key} {item.get('title', '')} · 本人答过了，照他说的先放着"))
        elif item["action"] == "hold":
            todo.append((key, "待核实 · " + line))
        elif "请本人批" in item["reason"]:
            todo.append((key, "可以请你批 · " + line))
        elif item["reason"] == levels.PULL:
            todo.append((key, merging(named(key), "", True)))
        elif any(b["code"] == "unverified" for b in item.get("blockers", [])):
            todo.append((key, "待核实 · " + line))
        else:
            idle.append((key, ("最近查 PR · " if key.startswith("pr:") else "最近查表 · ") + line))
    for name, job in s["tasks"].items():
        target = job["pr"] or (f"已推送 {job['pushed']}，PR 待核" if job["pushed"] else job["report"])
        resting = not s["active"] and job["phase"] == "need_human" and (job["result"] or "").startswith(OVER)
        word = ("PR 已合" if landed(s, name) else "停在交班那一刻，再开班就接着做" if resting
                else s.get("doing", {}).get(name, job["phase"]))
        done.append(f"{named(job['key'])} · 开发团队 · {name} · {word} · {target}")
        if job["pr"] and not landed(s, name):
            # 原话可能还在催合。保留原交件，完整回执在 status 的 tasks。
            done.append(f"  原交件 · {job['pushed'] or '提交待核'} · {job['report']}")
            key = job["key"]
            decision = s.get("deliveries", {}).get(name, {})
            if (decision.get("expired") or key in s["pending"] or key in s["taken"]
                    or key in s["uncertain"] or key in s.get("invalidated", [])):
                continue
            if decision.get("code") in ("merge", "sync"):
                todo.append((key, merging(named(key), job["pr"], decision["code"] == "sync")))
            else:
                todo.append((key, f"待核实 · {named(key)} · {pr(name)}{decision.get('reason', delivery.UNKNOWN)}"))
        elif not landed(s, name) and not resting:
            if job["result"]:
                done.append("  " + job["result"])
            if job["phase"] in ("need_human", "stuck") or "待人接管" in job["phase"]:
                todo.append((job["key"], f"{named(job['key'])} · 开发团队停了 · {word}"))
    accounted = {(d["request"], d["item"]) for d in s.get("deliveries", {}).values() if d["code"] == "handoff"}
    for h in s.get("handoffs", []):
        if h.get("broken"):
            if (h["request"], h.get("item")) in accounted:
                continue
            ref = "/".join(filter(None, (h["request"], h.get("item"))))
            where = f" {ref} " if ref else ""
            todo.append((None, f"交接记录{where}读不了，请核对交接原件"))
            continue
        line = f"{named(h['subject'])} · {h['sender']} → {h['to']} · {h['phase']} · {h['goal']}"
        extra = (["  " + h["hold"]] if h.get("hold") else []) + (
            [("  原回执 · " if h.get("hold") else "  ") + h["result"]] if h["result"] else [])
        if h.get("hold"):  # 原行或授权变了的委托待复核，归要你做的
            todo.extend((h["subject"], x) for x in [line, *extra])
        else:
            done.extend([line, *extra])
    for e in s["journal"]:
        subject = named(e["key"]) if e["key"] else "班次"
        if e["action"] == "answer":
            subject += " · 问题号 " + e["decision"] + ("（已续）" if e.get("used") else "")
        said = "" if e["action"] == "reply" else bare(s, e["key"] or "", e.get("evidence") or "")  # 依据不是回给同事的话
        text = " ".join(t for t in (e.get("result"), said) if t)
        (decided if e["action"] == "decide" else done).append(
            f"{e['at']} · {subject} · {WHO.get(e['action'], '项目助理')} · {text}".rstrip(" ·"))
    return head, delivery.group(s, todo), done, decided, idle


def bullets(rows):
    """一件一条。话里自己换了行的，后面几行缩进去当附行，还算这一件。"""
    return "\n".join(re.sub(r"\s*\n\s*", "\n  ", row if row.startswith("  ") else "- " + row) for row in rows)


def latest(s):
    """一直值的班会攒很多天，报告里做了什么只列最近一天的，更早的给笔数。替你定了和没合的一直全列。"""
    edge = s["last_read"] and datetime.fromisoformat(s["last_read"]) - timedelta(days=1)
    old = lambda at: bool(edge and at and datetime.fromisoformat(at) < edge)
    kept = dict(journal=[e for e in s["journal"] if e["action"] == "decide" or not old(e["at"])],
                tasks={name: t for name, t in s["tasks"].items() if not old(landed(s, name))})
    return {**s, **kept}, sum(len(s[k]) - len(kept[k]) for k in kept)


def brief(s):
    """交班报告：要你做的 · 做了什么 · 替你定了 · 查到没动的，每件一行。原始材料留在本机，会话退出也能读。"""
    if not s.get("shift"):
        return s["message"]
    s, older = latest(s)
    head, todo, done, decided, idle = sections(s)
    if older:
        done.append(f"一天以前的 {older} 笔没列，全文看 wf night status")
    body = [f"\n{title}：\n" + bullets(rows)
            for title, rows in (("要你做的", [x for _, x in todo]), ("做了什么", done), ("替你定了", decided),
                                ("查到没动的", [x for _, x in idle])) if rows]
    return "\n".join(head + (body or ["\n本班还没有动作"]))


def landed(s, name):
    """本班交出的这一条是什么时候看到合进开发起点的，没合给空。合了就不再算在办，也不再催合 PR。"""
    return s.get("landed", {}).get(name, "").removeprefix("away")


def working(s):
    """在办：本班派出的开发任务和跨队委托的编号。"""
    return sorted({t["key"] for name, t in s["tasks"].items() if not landed(s, name)}
                  | {key for key, item in s.get("queue", {}).items() if item["action"] == "assisting"}
                  | {h["subject"] for h in s.get("handoffs", []) if h.get("subject")})


def looked(s):
    """本班在它现在这一版上记过一笔的编号。"""
    return {e["key"] for e in s["journal"] if e.get("key") and e.get("rev") == s["seen"].get(e["key"])}


def settled(s):
    """本人答过、之后原单没人再改的编号。"""
    return {key for key, said in s.get("answered", {}).items() if s["seen"].get(key) == said["rev"]}


def follow_answers(s, seen):
    """答完后原单第一次变，是照他的话写回去的，跟到那一版为止。"""
    for key, said in s.get("answered", {}).items():
        if not said["wrote"] and seen.get(key, said["rev"]) != said["rev"]:
            said.update(rev=seen[key], wrote=True)


def unseen(s, idle, fresh=()):
    """还没看过：本班没在它现在这一版上记过一笔、也没委托出去的。版本一变又算没看过。"""
    skip = looked(s) | set(working(s)) | set(fresh)
    return [k for k, _ in idle if k not in skip and not s["queue"][k].get("desk")]


def overview(s, fresh=(), removed=()):
    """每轮的一屏概览：要你做的、这轮新来或有变的逐条；在办的、还没看过的给编号；做过的只给件数。
    看过 = 本班在它现在这一版上记过一笔（note、ask、批、代接、代回、开发、审批）或已委托出去。版本一变又算没看过。"""
    if not s.get("shift"):
        return s["message"]
    head, todo, done, decided, idle = sections(s)
    queue = s.get("queue", {})
    busy, asked = working(s), {k for k, _ in todo}
    new = [f"{k} {queue[k].get('title', '')} · {queue[k]['reason']}" for k in fresh if k in queue and k not in asked]
    later = [f"{k} {queue[k].get('title', '')[:16]}".rstrip() for k in unseen(s, idle, fresh)]
    lines = list(head)
    if todo:  # 缩进的是上一件的附行，不算件数
        lines.append(f"要你做的 {sum(not x.startswith('  ') for _, x in todo)}：\n" + bullets([x for _, x in todo]))
    if new:
        lines.append(f"这轮新来或有变 {len(new)}：\n" + bullets(new))
    if removed:
        lines.append("移出范围：" + " · ".join(called(s, key) for key in removed))
    if busy:
        lines.append(f"在办 {len(busy)}：" + " · ".join(busy))
    if len(order := [o for o in s.get("order", []) if o["key"] not in busy and o["key"] not in asked]) > 1:
        lines.append("先做哪件：" + " → ".join(o["key"] + (f"（{o['why']}）" if o["why"] else "") for o in order))
    if later:
        lines.append(f"还没看过 {len(later)}：" + " · ".join(later))
    counts = (("看过没动", len(idle) - len(later) - sum(k in fresh for k, _ in idle)),
              ("本班做了", sum(not x.startswith("  ") for x in done)), ("替你定了", len(decided)))
    lines.append(" · ".join([f"{word} {n} 件" for word, n in counts if n] + ["全文看 wf night status --brief"]))
    return "\n".join(lines)


# 交班摘要每行先说是谁在办：人一眼看出流程走到了谁。
WHO = {"review": "审批人", "accept": "项目助理代接", "recovered": "项目助理代接", "cancel": "项目助理代接",
       "reply": "项目助理代回", "decide": "项目助理定", "allow": "本人批准",
       "ask": "项目助理问本人", "answer": "本人答复", "restore-advice": "本人恢复提示", "takeover": "本人接回", "release": "本人交回", "mode": "本人",
       "level": "本人", "assist": "助理接手", "deliver": "助理交付"}


def doing(wf, name, phase, st):
    """开发任务照 wf status 的说法：在跑的带最近一行进度，别的说人话。"""
    if phase == "running":
        return "在跑：" + (wf.progress(name)[-1:] or ["刚起"])[0]
    return wf.doing(st, phase) if phase.isascii() else phase


def handoffs(wf, shift):
    """每件委托取所查班次的最后一轮。"""
    import handoff
    found = []
    archived = None if active(shift) else shift
    for request, key, rounds in handoff.shift_rounds(wf, shift["shift"]):
        if rounds is None:
            found.append(dict(request=request, item=key, broken=True))
            continue
        row = rounds[-1]
        hold = handoff.hold_reason(wf, request, row, archived_shift=archived)
        subject = row["version"]["key"] if row.get("watch") else row["task"]
        found.append(dict(request=request, item=key, round=row["round"], subject=subject, goal=row["goal"],
                          sender=handoff.TEAMS[row["sender"]], to=handoff.TEAMS[row["to"]],
                          verified=row["phase"] == "verified" and not hold and bool(row["reply"]["result"]),
                          phase="待复核" if hold else handoff.PHASES[row["phase"]], hold=hold,
                          result=row["reply"]["result"] if row["phase"] in handoff.FINISHED else ""))
    return found


def ticket_change(shift, ticket):
    if reason := choices.barrier(shift, ticket["key"], ticket.get("record")):
        return reason
    if ticket["key"] in shift.get("invalidated", []) or shift["seen"].get(ticket["key"]) != ticket["rev"]:
        return "归属、范围或条件已变。" + HELP
    return ""


def local_stop(state, ticket):
    """会话和排队中只读本地原子快照，不能在守护循环里等网络。"""
    if not ticket:
        return ""
    try:
        shift = read(state / ".nightwatch" / "shift.json")
        if not active(shift) or shift["shift"] != ticket["shift"]:
            return OVER + "再开班就接着做。自己接管用 wf start <短名> <本人的决定>，仍只提 PR"
        return ticket_change(shift, ticket)
    except (*FAILURES, KeyError, TypeError, AttributeError):
        return "无法核实本班授权。" + HELP


def require_shift(shift, sid):
    if not active(shift) or shift["shift"] != sid:
        die("已交班、到期或班号不符，先查 wf night status")


def branch(wf):
    return wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False)


def require_home(wf, shift, *, local=False):
    stage = wf.tomllib.loads((wf.ROOT / wf.CONF).read_text()).get("pr_stage")
    if (str(wf.ROOT) != shift["home"] or branch(wf) != shift["branch"] or stage != shift["stage"]
            or type(stage) is not type(shift["stage"]) or not local and wf.PR_STAGE != stage):
        die("检出、发起分支或交付配置已变，先交班")


def check_item(wf, shift, key, rev, expected):
    """动手前重读，不能拿接班时的一行一直跑到出口。"""
    require_home(wf, shift)
    require_shift(shift, shift["shift"])
    if shift.get("failed"):
        die("上轮查表未成功，请先重新扫描。" + shift["failed"])
    if why := choices.barrier(shift, key):
        die(why)
    work, _, _ = board.snapshot(wf, shift["binding"], night_assist.policy(shift), shift["scope"], checking=key,
                                kind=shift.get("queue", {}).get(key, {}).get("kind"))
    current = work.get(key)
    if not current or rev != current["rev"] or shift["seen"].get(key) != rev:
        lark_cache.forget(wf.STATE)  # 重新查的那次整份读，不靠改动号
        die("原行、归属、依赖或等级已变化，重新查表")
    if why := choices.barrier(shift, key, current["row"]["record_id"]):
        die(why)
    if current["action"] != expected:
        die(current["reason"])
    if key in shift.get("uncertain", {}):
        die("上次代接结果未核实，请先查原表")
    return current


def contract(row):
    keys = ("record_id", "编号", "负责人", "版本", "排期", "需求", "模块", "验收场景", "前置", "来源", "任务", "PR")
    return board.digest([row.get(k) for k in keys])


def confirmed(row, pending):
    return (contract(row) == pending["contract"] and board.one(row.get("状态")) == "已确认"
            and pending["mark"] in board.plain(row.get("进度")).splitlines())


def document(wf, name):
    folder = task_docs.regular_path(wf.SHARED / name)
    prd = task_docs.regular_path(folder / "prd.md")
    if not prd.is_file() or wf.signed(prd):
        die("值班需要无底线签字的 PRD，不可代签")
    prototype = task_docs.regular_path(folder / "prototype")
    files = [prd] + sorted(task_docs.regular_path(p) for p in prototype.rglob("*") if p.is_file() or p.is_symlink())
    return board.digest([(str(f.relative_to(folder)), board.sha256(f.read_bytes()).hexdigest()) for f in files])


def check_task(wf, name, st, *, online=False):
    ticket = st.get("night")
    if not ticket:
        return ""
    try:
        if why := local_stop(wf.STATE, ticket):
            return why
        shift = read(wf.STATE / ".nightwatch" / "shift.json")
        require_home(wf, shift)
        if (st["pr_stage"] not in (1, 3) or st["into"] != wf.target(shift["branch"])
                or ticket["doc"] != document(wf, name)):
            return "值班任务交付目标、PRD 或原型已变。" + HELP
        if online:
            check_item(wf, shift, ticket["key"], ticket["rev"], "verify")
            return local_stop(wf.STATE, ticket)
    except FAILURES as exc:
        return f"值班复核未通过，暂停。{exc}"
    return ""


def start_stage(wf, st, ticket, stage, msg):
    if ticket:
        if st and (st.get("night") != ticket or not msg):
            die("值班只起经核对的新任务，不接管旧任务")
        if why := local_stop(wf.STATE, ticket):
            die(why)
        st["night"] = ticket
        return 3 if stage in (3, 4) else 1
    if st.get("night"):
        shift = read(wf.STATE / ".nightwatch" / "shift.json")
        key = st["night"]["key"]
        picked = (shift.get("shift") == st["night"]["shift"] and
                  shift.get("taken", {}).get(key, {}).get("record") == st["night"]["record"])
        if not msg or (active(shift) and not picked):
            die(HELP)
        if active(shift) and key in shift.get("pending", {}):
            die("接回不等于回答，仍有待答问题。请先记录本人选择")
        st["night_history"] = st.pop("night")
    return stage


def parser():
    p = argparse.ArgumentParser(prog="wf night", description="项目助理 · 依照项目授权巡查、接单和交班")
    cmds = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("policy", "revoke", "end"):
        cmds.add_parser(cmd)
    level = cmds.add_parser("level", help="看或改项目助理授权（L1 到 L3）")
    level.add_argument("level", nargs="?", type=levels.parse, metavar="L1-L3")
    level.add_argument("--quote", default="", help="往上调是多授权，留下本人的原话")
    level.add_argument("--scope", help="自动接单范围，逗号分隔 bug,todo,question，none 表示只提醒")
    level.add_argument("--every", type=levels.minutes)
    level.add_argument("--acceptance", action=argparse.BooleanOptionalAction, default=None)
    level.add_argument("--discovery", action=argparse.BooleanOptionalAction, default=None)
    level.add_argument("--expect", help="保存设置前核对上次读取的修订")
    scope = level.add_mutually_exclusive_group()
    scope.add_argument("--project", action="store_true", help="将这一档用于本机项目的已确认需求，只交本地候选，需 --quote")
    scope.add_argument("--watch-only", action="store_true", help="退回只值守。与 L1 和 --quote 一起使用")
    every = cmds.add_parser("every", help="看或改多久查一次表（5 到 60 分钟），马上生效")
    every.add_argument("minutes", nargs="?", type=levels.minutes, metavar="分钟")
    scan = cmds.add_parser("scan", help="开班前按范围预览，开班后按本班范围刷新")
    grant = cmds.add_parser("grant", help="用本人确认的一整份规则替换长期授权")
    grant.add_argument("--accept", nargs=2, action="append", metavar=("OPEN_ID", "模块"))
    begin = cmds.add_parser("begin", help="选择值班模式。不写时长和交班时间就一直值到本人叫停")
    choices.arguments(cmds, begin, scan)
    for sub in (begin, scan):
        sub.add_argument("--works", action="store_true", help="只按助理授权进入 Work，不启用其他长期操作授权")
    for sub in (begin, grant):
        sub.add_argument("--needs", action="store_true")
        sub.add_argument("--bugs", action="store_true", help="另行授权直接修复符合条件的 bug")
        sub.add_argument("--replies", action="store_true", help="单独授权查实后回复提问")
        sub.add_argument("--assist", action="store_true", help="单独授权在本班交付待办和调研的本地成果")
        sub.add_argument("--verify-delivery", action="store_true", help="单独授权跟进已合入的测试和产品验收")
        sub.add_argument("--pr-action", action="append", choices=night_pr.github.STATES,
                         help="向 main 的 PR 审批授权，按动作逐个指定")
        sub.add_argument("--quote", help="本人明确授权的原话")
    for sub in (begin, grant, scan):
        sub.add_argument("--no-bugs", action="store_true", help="bug 只查证复现，不直接修")
        sub.add_argument("--no-replies", action="store_true", help="给本人的提问只拟草稿，不直接回")
    review = cmds.add_parser("review", help="提交本班已审且已获授权的 GitHub Review")
    review.add_argument("shift")
    review.add_argument("key", help="pr:17")
    review.add_argument("token", help="本班审查码")
    review.add_argument("action", choices=night_pr.github.STATES)
    end = begin.add_mutually_exclusive_group()
    end.add_argument("--until", help="含时区的 ISO 日期和时间")
    end.add_argument("--minutes", type=int, help="从开班算起的分钟数，如 120 或 480")
    begin.add_argument("--pr-read-only", action="store_true", help="本班只审 PR，暂停审批写权，不影响其他委托")
    for sub in (scan, begin):
        sub.add_argument("--read-only", action="store_true")
        sub.add_argument("--only", action="append", choices=["需求", "bug", "待办", "沟通", "调研", "pr"])
        sub.add_argument("--id", dest="ids", action="append", help="仅限所列编号，如 NO.037、bug:41")
    for cmd in ("wait", "note", "run", "accept", "reply", "allow", "assist", "deliver"):
        sub = cmds.add_parser(cmd)
        sub.add_argument("shift")
        if cmd != "wait":
            sub.add_argument("key")
            sub.add_argument("rev")
        if cmd in ("note", "run", "accept", "reply", "assist", "deliver"):
            sub.add_argument("--evidence", required=True, help="核实的依据、结果或停止原因")
        if cmd == "note":
            sub.add_argument("--decided", action="store_true", help="项目助理替本人定的取舍，交班报告单列")
        if cmd == "deliver":
            sub.add_argument("--text", required=True, help="助理完成的本地成果或可核对的本地路径")
        if cmd == "reply":
            sub.add_argument("--text", required=True, help="回给提问人的话")
        if cmd == "allow":
            sub.add_argument("--quote", required=True, help="本人批准的原话")
            sub.add_argument("--replies", action="store_true", help="单独授权查实后回复提问")
        sub.add_argument("--assist", action="store_true", help="单独授权在本班交付待办和调研的本地成果")
        sub.add_argument("--verify-delivery", action="store_true", help="单独授权跟进已合入的测试和产品验收")
        sub.add_argument("--pr-action", action="append", choices=night_pr.github.STATES, help="批的是 PR 时写动作")
        if cmd == "run":
            sub.add_argument("task")
            sub.add_argument("--request", help="从其他岗位接手时沿用原委托号，默认用任务短名")
            sub.add_argument("--repro", help="修复 bug 的复现证据")
    return p


class Watch:
    def __init__(self, wf):
        self.wf = wf
        self.invoked_from = Path.cwd()  # wf.ROOT 可能已被重定向到发起检出。
        directory = wf.STATE / ".nightwatch"
        self.file = directory / "shift.json"
        self.rules = directory / "policy.json"

    def lock(self):
        return self.wf.lock("nightwatch")

    def reload(self, sid):
        shift = read(self.file)
        require_shift(shift, sid)
        require_home(self.wf, shift)
        return shift

    def retained(self, s):
        """只留防重的编号和原行。旧班没有索引时，从同一项目和身份的交接记录补一次。"""
        result = {}

        def remember(shift):
            result.update(shift.get("reserved", {}))
            for name, job in shift.get("tasks", {}).items():
                if landed(shift, name):
                    result.pop(name, None)
                else:
                    result[name] = dict(key=job["key"], record=job.get("record"))

        if "reserved" not in s:
            for path in self.file.parent.glob("*.json"):
                if re.fullmatch("[0-9a-f]{16}", path.stem):
                    old = read(path)
                    if old.get("binding") == s["binding"]:
                        remember(old)
        remember(s)
        return result

    def summary(self, s, running=None):
        now = levels.load(self.wf.STATE)
        level = {"level": now["level"], "level_broken": now.get("broken", False)}
        every = levels.every(self.wf.STATE)
        if not s:
            return {"active": False, "message": "暂无值班记录", "every": every, **level}
        if running is None:
            running = jobs(self.wf)
        live = progress(self.wf, s, running)
        tasks = history(s, live)
        on, gone = active(s), {"reason": "开班会话已关"} if closed(s) else {}
        if on:  # 旧班按它当时的等级显示，当班的照现在这一级
            gone.update(level)
        # here 只在班时给，认不出当前会话（沙箱里读不了进程表）就给 None：给假会把人支到一个不存在的「那边」。
        me = session() if on and s.get("session") else None
        # 跨班留票防重，但不把其他范围、已改派或已移出的成果带给本班。
        if "assistance" in s:
            gone["assistance"] = {k: ticket for k, ticket in s["assistance"].items()
                                  if s.get("queue", {}).get(k, {}).get("record") == ticket["record"]}
        # doing 不进 tasks：wait 拿 tasks 比对有没有变化，进度行一动就叫醒会话太费。
        summary = {"mode": "autonomous", "contact": "handoff", "pending": {}, "taken": {},
                   **s, **gone, "active": on, "here": s["session"] == me if me else None, "every": every, "next": self.due(s),
                   "tasks": tasks, "handoffs": handoffs(self.wf, s),
                   "doing": {n: doing(self.wf, n, j["phase"], running.get(n, {})) for n, j in tasks.items()},
                   "queue": choices.visible({**s, "level": gone.get("level", s.get("level"))}, s.get("queue", {})), "journal": night_pr.journal(self.wf.STATE, s),
                   "last_read": datetime.fromtimestamp(s["last_ok"]).astimezone().isoformat() if s.get("last_ok") else None,
                   "deadline": datetime.fromtimestamp(s["until"]).astimezone().isoformat() if s["until"] < FOREVER else None}

        source = None
        if on and any(j.get("pr") for j in tasks.values()):
            # status 不加载项目配置，撤权、换检出或配置损坏时仍可离线查历史。
            with contextlib.suppress(*FAILURES):
                require_home(self.wf, s, local=True)
                source = self.wf.repo.origin()
        summary.pop("reserved", None)  # 其他班的委托只用于防重。
        summary["deliveries"] = delivery.visible(summary, live, running, source)
        delivery.display(summary, summary["queue"])
        if "order" in summary:
            summary["order"] = [o for o in summary["order"] if summary["queue"].get(o["key"], {}).get("action") == "verify"
                                and o["key"] not in settled(summary)]
        return summary

    def due(self, s):
        """下次查表的时刻。间隔改短了马上照新的，没读到的照退避走。"""
        due = s.get("next", 0)
        return due if s.get("failed") or not s.get("last_ok") else min(due, s["last_ok"] + self.pace())

    def pace(self):
        return (levels.every(self.wf.STATE) or levels.EVERY) * 60

    def told(self, s, fresh=(), removed=()):
        """wait 和 scan 每次返回都把一屏概览放最前：只报变化时，一条新事只露一次，被正在问的问题压住就再也冒不出来。"""
        summary = self.summary(s)
        return {"overview": overview(summary, fresh, removed), **summary, "journal": summary["journal"][-levels.KEEP:]}

    def close(self, revoke):
        with self.lock():
            s = read(self.file)
            if s and not s.get("ended"):
                s.update(ended=stamp(), reason="撤销授权" if revoke else "开班会话已关" if closed(s) else "本人接班")
                save(self.file, s)
            if revoke:
                if s:  # 撤销的授权不带进下一班，做到一半的也不接着做
                    save(self.file, {**s, "revoked": True})
                self.rules.unlink(missing_ok=True)
                if (levels.current(self.wf.STATE) or 1) > 1:
                    levels.choose(self.wf.STATE, 1, "撤销全部值班授权", stamp())
        return self.summary(s)

    def level(self, a):
        """看或改放手到哪一级。只动本机这一份，断网、配置写坏时也能收。当班的 wait 马上照新的重查。"""
        project = None
        options = {key: getattr(a, key) for key in ("every", "discovery", "acceptance") if getattr(a, key) is not None}
        if a.scope is not None:
            options["scope"] = [] if a.scope == "none" else a.scope.split(",")
            if not set(options["scope"]) <= levels.SCOPES.keys() or a.level == 1 and options["scope"]:
                die("只允许 L2 或 L3 选择 bug、todo、question 自动接单范围")
        if options and not a.level:
            die("更改助理授权时请指定等级")
        if a.watch_only and (a.level != 1 or not a.quote.strip()):
            die("退出项目自主交付需选 L1 并用 --quote 留原话。")
        if a.project:
            if not a.level or not a.quote.strip():
                die("启用项目自主交付需要本人明确选择等级并用 --quote 留原话。")
            try:
                project = autonomy.binding(self.wf)
            except (OSError, ValueError) as exc:
                die(str(exc))
        if a.level:
            if ("WF_TASK" in os.environ or "WF_NIGHT" in os.environ or
                    self.invoked_from.is_relative_to(self.wf.WT.resolve())):
                die("开发副本不能改等级，值守期间请由本人操作")
            with self.lock():
                current = levels.load(self.wf.STATE)
                if not a.project and current.get("project") and a.level > current["level"]:
                    autonomy.enrolled(self.wf, current)
                if a.watch_only:
                    import commission
                    commission.check_exit(self.wf)
                before = levels.choose(self.wf.STATE, a.level, a.quote, stamp(), project=project, watch_only=a.watch_only,
                                       settings=options, expected=a.expect)
                s = read(self.file)
                if active(s):
                    s["seq"] = s.get("seq", 0) + 1
                    s["journal"].append(dict(at=stamp(), action="level", key="", evidence=a.quote,
                                             result=(levels.title(before) if before else "没选过") + " → " + levels.title(a.level)))
                    save(self.file, s)
        result = {**levels.load(self.wf.STATE), "levels": levels.LEVELS}
        if result.get("project"):
            try:
                autonomy.enrolled(self.wf, result)
            except (*work_records.ERRORS, subprocess.SubprocessError):
                result["project_stale"] = True
        return result

    def every(self, a):
        """看或改多久查一次表。当班的 wait 几秒内照新的算，不叫醒会话。"""
        if a.minutes and ("WF_TASK" in os.environ or "WF_NIGHT" in os.environ or
                          self.invoked_from.is_relative_to(self.wf.WT.resolve())):
            die("开发副本不能改查表间隔")
        with self.lock():
            setting = levels.load(self.wf.STATE)
            if a.minutes and "every" in setting:
                levels.choose(self.wf.STATE, setting["level"], "调整巡查间隔", stamp(), settings={"every": a.minutes})
            else:
                levels.every(self.wf.STATE, a.minutes)
            return {"every": levels.every(self.wf.STATE) or levels.EVERY}

    def policy(self, args, base, binding):
        reviews = night_pr.grant(args)
        with self.lock():
            if active(read(self.file)):
                die("本班已开始，调整长期授权请先交班。要立即撤销用 wf night revoke")
            if not (args.needs or args.bugs or args.replies or args.assist or args.verify_delivery
                    or args.no_bugs or args.no_replies or args.accept or reviews):
                die("未指定任何权限。清除用 wf night revoke")
            rules = []
            if args.accept:
                ver = board.version(board.read(base, "版本"))
                if not ver or len(board.author_columns(base)) != 2:
                    die("代接要求唯一本版、版本表的系统创建人和最后修改人")
                for source, module in args.accept:
                    if not re.fullmatch(r"ou_[a-zA-Z0-9_-]+", source) or module not in modules(conf()[1]):
                        die("代接要求指定飞书 open_id 和 [owners] 中的单个模块")
                    rules.append([source, module, ver])
            policy = dict(binding=binding, needs=args.needs, bugs=args.bugs, replies=args.replies,
                          personal=args.assist, verification=args.verify_delivery,
                          no_bugs=args.no_bugs, no_replies=args.no_replies,
                          accept=rules, quote=args.quote, saved=stamp())
            if reviews:
                policy["reviews"] = reviews
            save(self.rules, policy)
        return policy

    def open(self, args):
        wf = self.wf
        direct = args.cmd == "begin" and (args.needs or args.bugs or args.replies or args.assist
                                          or args.verify_delivery or args.pr_action)
        if direct and args.works:
            die("Work 值守不可同时指定额外操作授权。")
        if (args.cmd == "grant" or direct) and not (args.quote or "").strip():
            die("授权要用 --quote 留下本人明确同意的原话")
        base, who, binding, account = night_pr.identity(wf)
        if not base and (getattr(args, "needs", False) or getattr(args, "bugs", False) or getattr(args, "accept", None)):
            die("无飞书表仅可值守 main PR")
        level = levels.current(wf.STATE)
        if args.cmd in ("grant", "begin"):
            levels.refuse(args, level)
        if args.cmd == "grant":
            return self.policy(args, base, binding)
        policy = read(self.rules)
        if policy and policy.get("binding") != binding:
            die("授权与项目、表或当前身份不匹配。先核实，用 wf night revoke 清除旧授权")
        if args.cmd == "policy":
            return dict(owner=who, account=account, policy=policy)
        kinds, ids = args.only or [], args.ids or []
        # pr: 和 bug: 是工具加的前缀。其余编号可能重号（例如旧调研的 NO.），不能据此跳过查重。
        if not kinds and ids and all(re.fullmatch(r"pr:[1-9][0-9]*|bug:[0-9]+", key) for key in ids):
            kinds = [key.split(":")[0] for key in ids]
        if not base and set(kinds) - {"pr"}:
            die("无飞书表仅可值守 main PR")
        scope = dict(only=sorted(set(kinds)) if base else ["pr"], ids=ids, readonly=args.read_only)
        effective = {"tiers": 1} if args.read_only or args.works else {**policy, "tiers": 1}
        effective.update(works=args.works, auto=not args.read_only and args.mode != "assisted")
        if args.works:
            effective.update(no_bugs=bool(policy.get("no_bugs")), no_replies=bool(policy.get("no_replies")))
        effective.update({k: True for k in ("no_bugs", "no_replies") if getattr(args, k)})
        if args.cmd == "scan":
            mode = args.mode or "autonomous"
            work, ver, notes, others = night_pr.snapshot(wf, binding, dict(effective, assist=mode == "autonomous"), scope)
            previous = read(self.file)
            carry = choices.carry(previous) if previous.get("binding") == binding else {}
            running = jobs(wf)
            follow_existing(wf, work, running, self.retained(carry or dict(binding=binding)))
            work = choices.visible({**carry, "mode": mode, "level": level, "failed": None}, work)
            return dict(preview=True, owner=who, account=account, home=str(wf.ROOT), version=ver, mode=mode, scope=scope,
                        level=level, policy=policy, order=levels.order(work, level), items=work, notes=notes, others=others)
        if args.read_only and direct or args.pr_read_only and args.pr_action:
            die("只读试班不能同时授权开发或审批")
        if args.pr_action:
            if not night_pr.included(scope):
                die("审批授权超出本班范围")
            effective["reviews"] = night_pr.grant(args)
        if args.pr_read_only or not night_pr.included(scope):
            effective.pop("reviews", None)
        if args.needs or args.bugs:
            effective.update(needs=args.needs or bool(policy.get("needs")), tonight=args.quote)
        if args.bugs and not args.no_bugs:
            effective.update(bugs=True, no_bugs=False)
        if args.replies and not args.no_replies:
            effective.update(replies=True, no_replies=False)
        if args.assist:
            effective["personal"] = True
        if args.verify_delivery:
            effective["verification"] = True
        with self.lock():
            previous = read(self.file)
            if active(previous):
                die("已有值班，开班的会话还开着。wf night status 查班号后继续，或在那个会话交班")
            holder = session()  # 只认一次。前后认得不一样，会开出一个不限时、关了会话也停不了的班
            until = deadline(args, holder)
            if closed(previous):
                previous.update(ended=stamp(), reason="开班会话已关")
            if previous:
                # 旧引擎可能在开工后、首次扫描前交班。归档时补记仍可见的原件。
                previous["tasks"] = history(previous, progress(wf, previous, jobs(wf)))
                save(self.file.with_name(previous["shift"] + ".json"), previous)
            if read(self.rules) != policy:
                die("长期授权刚有变化，请重新核实")
            carry = choices.carry(previous) if previous.get("binding") == binding else {}
            # 上一班做到一半的，本班接着做，本人点名批过的那句跟着走。
            earlier = [] if not carry or carry.get("revoked") else [*carry.get("after", []), carry["shift"]]
            half = {job["night"]["key"]: job["night"]["shift"] for job in jobs(wf).values()
                    if job["night"]["shift"] in earlier and unfinished(job)}
            grants = {k: v for k, v in carry.get("policy", {}).get("allowed", {}).items() if k in half}
            if grants and not args.read_only:
                effective["allowed"] = grants
            shift = dict(shift=secrets.token_hex(8), after=sorted(set(half.values())), owner=who, account=account, binding=binding, home=str(wf.ROOT),
                         **choices.preference(args), pending=carry.get("pending", {}), taken=carry.get("taken", {}),
                         uncertain=carry.get("uncertain", {}), assistance=carry.get("assistance", {}), answered=carry.get("answered", {}),
                         reserved=self.retained(carry or dict(binding=binding)),
                         branch=branch(wf), stage=wf.PR_STAGE, until=until,
                         # 面板按毫秒记下开会话的时刻。截到整秒会把同一秒内开出的班误认成上个会话。
                         started=datetime.now().astimezone().isoformat(timespec="milliseconds"), scope=scope, session=holder,
                         seen={}, changes=[], policy=effective, notes=[], journal=[], gaps=[], last_ok=None, tasks={})
            if getattr(wf, "RUNTIME_ID", None):
                shift["runtime_id"] = wf.RUNTIME_ID
            for key, question in args.reserve or ():
                if scope["ids"] and key not in scope["ids"]:
                    die("请示编号不在本班范围内")
                choices.ask(shift, key, question)
            save(self.file, shift)
        return self.scan(shift)

    def landings(self, s, running):
        """本班交出的 PR 合没合。合进开发起点的记下时刻，不再问，之后收了、退了都不再催合。"""
        known, found, ends = s.get("landed", {}), {}, cache(lambda into: board.ends(self.wf, into))  # 几个 PR 合到同一条，只取一次远端
        for name, job in running.items():
            if job["night"]["shift"] == s["shift"] and job.get("night_pr") and not landed(s, name):
                with contextlib.suppress(*FAILURES):  # 问不到就下一轮再问，不耽误查表
                    if job.get("into") != self.wf.target(s["branch"]):
                        continue
                    where = levels.landing(self.wf, [name], *ends(job["into"]))
                    found[name] = stamp() if where == "here" else where
        return {**known, **found}

    def scan(self, s, *, changes_only=False):
        grant = levels.load(self.wf.STATE)
        level = grant["level"]  # 查表期间调整授权，旧快照不得进入 Work。
        try:
            # 只认查原行之前已交付的任务。查表期间刚交出的要等下一轮对账。
            running = jobs(self.wf)
            tasks = history(s, progress(self.wf, s, running))
            work, ver, notes, others = night_pr.snapshot(self.wf, s["binding"], night_assist.policy(s), s["scope"], cached=True)
            merged = self.landings(s, running)
            deliveries = delivery.reconcile(self.wf, s, tasks, running, work, ver, merged)
        except FAILURES as exc:
            with self.lock():
                shift = self.reload(s["shift"])
                if shift.get("seq") != s.get("seq"):
                    return {**self.told(shift), "items": {}, "superseded": True}
                if not shift.get("failed"):
                    shift["gaps"].append(dict(start=stamp(), error=str(exc)))
                shift["failed"] = str(exc)
                shift["seq"] = shift.get("seq", 0) + 1
                shift["failures"] = shift.get("failures", 0) + 1
                delay = POLL if throttled(exc) else min(POLL, 60 * 2 ** min(4, shift["failures"] - 1))
                shift["next"] = time.time() + delay
                save(self.file, shift)
            return self.told(shift)
        with self.lock():
            shift = self.reload(s["shift"])
            if shift.get("seq") != s.get("seq"):
                return {**self.told(shift), "items": {}, "superseded": True}
            for key, pending in list(shift["uncertain"].items()):
                if key in work:
                    item = work[key]
                    row = item["row"]
                    if confirmed(row, pending):
                        del shift["uncertain"][key]
                        shift["journal"].append(dict(at=stamp(), key=key, action="recovered", result="已核实代接"))
                    else:
                        item.update(action="hold", reason="代接结果不明，先核实原表，不重复写")
            # 远端查询期间可能刚派出或交回另一项。在途停点仍照锁内的最新任务核。
            current = jobs(self.wf)
            shift["reserved"] = self.retained(shift)
            follow_existing(self.wf, work, current, shift["reserved"])
            whole = not (shift["scope"]["only"] or shift["scope"]["ids"])
            lost = any(line.startswith("未读全 main PR") for line in notes)
            choices.refresh(shift, work, lambda key: whole and not (lost and key.startswith("pr:")))
            choices.settle(shift, underway(self.wf, current))
            seen = {k: v["rev"] for k, v in work.items()}
            removed = sorted(shift["seen"].keys() - seen.keys())
            changes = [k for k, v in seen.items() if shift["seen"].get(k) != v or
                       work[k].get("desk") != shift.get("queue", {}).get(k, {}).get("desk")]
            # 远端提交变化不会改表上的 rev，也应叫醒 wait 并带回对应行。
            for name, decision in deliveries.items():
                key = tasks[name]["key"]
                if decision != shift.get("deliveries", {}).get(name) and key in work and key not in changes:
                    changes.append(key)
            if shift.get("failed"):
                shift["gaps"][-1]["restored"] = stamp()
            if shift["last_ok"] and time.time() - shift["last_ok"] > 2 * max(POLL, self.pace()):
                shift["gaps"].append(dict(last_ok=shift["last_ok"], restored=stamp(), error="长时间未查，期间撤回的变化无法保证看到"))
            # 在途按整行版本停工。交出以后按开工约定和 PR 逐项对账。
            invalid = {job["night"]["key"] for job in current.values() if job["night"]["shift"] == shift["shift"]
                       and job["phase"] != "merged" and seen.get(job["night"]["key"]) != job["night"].get("rev")}
            shift["invalidated"] = sorted(invalid.union(shift.get("invalidated", [])))
            names = {**shift.get("gone", {}), **{k: v["title"] for k, v in shift.get("queue", {}).items()}}
            shift["gone"] = {k: v for k, v in names.items() if k not in work}
            titles = {"需求": "需求", "bug": "原话", "待办": "标题", "调研": "题目", "沟通": "标题", "pr": "标题"}
            shift["queue"] = {k: dict(action=v["action"], reason=v["reason"], record=v["row"]["record_id"], kind=v["kind"],
                                    blockers=v.get("blockers", []), fingerprint=board.digest([v["row"]])[:20],
                                    **({"category": v["category"], "source": v["work_key"]} if v.get("category") else {}),
                                    **({"desk": True} if v.get("desk") else {}),
                                    status=board.one(v["row"].get("状态")),
                                    title=self.wf.oneline(board.plain(v["row"].get(titles[v["kind"]])), 60),
                                    **({"head": v["pr"]["head"]} if v["kind"] == "pr" else {}))
                              for k, v in work.items()}
            shift["order"] = levels.order(choices.visible(shift, work), level)
            follow_answers(shift, seen)
            shift.update(seen=seen, version=ver, landed=merged, last_ok=time.time(), next=time.time() + self.pace(), others=others, level=level,
                         authorization=grant["revision"], changes=changes, removed=removed, notes=notes, failures=0, failed=None,
                         seq=shift.get("seq", 0) + 1, deliveries=deliveries,
                         tasks=history(shift, tasks))
            save(self.file, shift)
        self.carry_on(shift, work)
        items = {k: work[k] for k in changes} if changes_only else work
        report = self.told(shift, changes, removed)
        return {**report, "items": delivery.display(report, choices.visible(shift, items))}

    def carry_on(self, s, work):
        """上一班交班时停在检查点、没推送、原单没变的，沿用原来那次授权接着做。一次一件，和 run 一样占名额。"""
        wf = self.wf
        for name, st in jobs(wf).items():
            ticket = st["night"]
            key = ticket["key"]
            if (ticket["shift"] not in s.get("after", ()) or not unfinished(st) or choices.barrier(s, key, ticket["record"])
                    or key not in work or work[key]["rev"] != ticket["rev"]):
                continue
            stopped = st["phase"] == "need_human" and (st.get("said") or "").startswith(OVER)
            if not stopped and (st["phase"] in wf.ENDED or wf.work_process.supervisor(name, st) is not False):
                continue
            with contextlib.suppress(SystemExit), wf.lock("start"), self.lock():  # 起不了的留在原处，照旧列「已有委托」
                self.reload(s["shift"])
                require_slot(wf, s["shift"], jobs(wf))
                self.hand_on(name, st, s["shift"], "上一班停了，新开的班接着做，授权照旧")
                return

    def hand_on(self, name, st, sid, words):
        """把上一班的票换到本班再起。在 start 和值班两把锁里用。"""
        if other_release(self.wf, name, st):  # 先核版本再改票，不然任务起不来，票也回不去
            die(f"{name} 是更新前开工的，本班接不了。先交班，再用 wf start {name} <本人的决定> 按原版续上")
        ticket = {**st["night"], "shift": sid}
        if self.wf.load(name) != st:
            die("任务记录已变，先核实停点")
        self.wf.save(name, {**st, "night": ticket})
        with contextlib.redirect_stdout(sys.stderr):  # 标准输出留给本命令的 JSON
            self.wf.start([name, words], ticket)

    def take_receipts(self, s, cache):
        """回执以原账为准。只记 wait 已报过的轮次，重试或两次等待之间到达的回执也能认出。"""
        import handoff
        seen = s.get("seen_receipts", {})
        pending = []
        for request, item, rounds in handoff.shift_rounds(self.wf, s["shift"], cache):
            last = seen.get(f"{request}/{item}", 0)
            for row in rounds or ():
                if row["round"] > last and row["phase"] in handoff.FINISHED:
                    pending.append(dict(request=request, item=item, round=row["round"]))
        if not pending:
            return
        with self.lock():
            shift = read(self.file)
            if shift.get("shift") != s["shift"] or not active(shift):
                return
            seen = shift.setdefault("seen_receipts", {})
            received = []
            for receipt in pending:
                key = f"{receipt['request']}/{receipt['item']}"
                if receipt["round"] > seen.get(key, 0):
                    received.append(receipt)
                    seen[key] = receipt["round"]
            if not received:
                return
            report = self.told(shift)
            save(self.file, shift)
        return {**report, "receipts": received}

    def wait(self, sid):
        initial = None
        ledger_cache = {}
        while True:
            s = read(self.file)
            if s.get("shift") != sid:
                die("班号已变")
            if not active(s):
                return self.told(s)
            if not s.get("failed") and (s.get("level") != levels.current(self.wf.STATE)
                                        or s.get("authorization", "") != levels.load(self.wf.STATE)["revision"]):
                return self.scan(s, changes_only=True)
            if initial is None:
                initial, began, read_at = len(s["journal"]), s["last_ok"] or time.time(), s["last_ok"]
            if len(s["journal"]) != initial:
                return self.told(s)
            if s["last_ok"] != read_at:  # 别处查过一次表（人在面板上刚写过），有变化就接着办
                read_at = s["last_ok"]
                if s["changes"] or s["removed"]:
                    return self.told(s, s["changes"], s["removed"])
            require_home(self.wf, s)
            if result := self.take_receipts(s, ledger_cache):
                return result
            due = self.due(s)
            if not s.get("failed") and (s["last_ok"] or 0) < s["until"] - 60:
                due = min(due, s["until"] - 60)
            if time.time() >= due:
                result = self.scan(s, changes_only=True)
                # 还有没看过的也返回：新事可能在 accept、allow、手动 scan 那一轮露过就被算作看过的变化，安静时段不能压到交班。
                # 查得再勤，光为这个最多一刻钟叫醒一次。
                if (result.get("superseded") or result.get("failed") or s.get("failed") or result["changes"] or result["removed"]
                        or result["tasks"] != s["tasks"] or result.get("landed") != s.get("landed") or result["notes"] != s["notes"]
                        or (self.pace() >= POLL or time.time() - began >= POLL) and unseen(result, sections(result)[4])):
                    return result
            elif (tasks := history(s, progress(self.wf, s, jobs(self.wf)))) != s["tasks"]:
                with self.lock():
                    shift = self.reload(sid)
                    shift["tasks"] = history(shift, tasks)
                    save(self.file, shift)
                return self.told(shift)
            else:
                time.sleep(max(0.1, min(5, s["until"] - time.time(), due - time.time())))

    def record(self, args, entry):
        with self.lock():
            s = self.reload(args.shift)
            left = args.key not in s["seen"] and args.key in s.get("gone", {})  # 办完、取消的离开了清单，做过什么照样记
            if not left and s["seen"].get(args.key) != args.rev:
                die("编号或版本已变化，先重新扫描")
            s["journal"].append(dict(at=stamp(), key=args.key, rev=args.rev, evidence=args.evidence, **entry))
            save(self.file, s)

    def assist(self, args, shift):
        item = check_item(self.wf, shift, args.key, args.rev, "assist")
        rid = item["row"]["record_id"]
        with self.lock():
            s = self.reload(args.shift)
            if why := choices.barrier(s, args.key, rid):
                die(why)
            if delegated(jobs(self.wf), args.key, rid, self.retained(s)):
                die("已有委托，查原进度，不重复办理")
            if args.cmd == "assist":
                check_desk(self.wf, item)
            result = night_assist.record(s, args, item, levels.current(self.wf.STATE), stamp())
            save(self.file, s)
        return result

    def accept(self, args, shift):
        item = check_item(self.wf, shift, args.key, args.rev, "accept")
        row = item["row"]
        base, who, binding, _ = board.identity(self.wf)
        if binding != shift["binding"]:
            die("身份变化")
        mark = f"{stamp()} 项目助理 AI by {who} 依据代接授权接单（班号 {args.shift}）"
        text = (board.plain(row.get("进度")) + "\n" + mark).lstrip("\n")
        rid = row["record_id"]
        change = {"状态": ["已确认"], "进度": text}
        pending = dict(contract=contract(row), mark=mark, record=rid)
        if [r for r in board.read(base, "版本") if r["record_id"] == rid] != [row]:
            die("临写前原行已变，重新查表")
        with self.wf.lock("start"), self.lock():
            s = self.reload(args.shift)
            if why := choices.barrier(s, args.key, rid):
                die(why)
            check_desk(self.wf, item)
            if name := delegated(jobs(self.wf), args.key, rid, self.retained(s)):
                die(f"{args.key} 已委托 {name}，不能重复代接")
            if args.key in s["uncertain"] or s["seen"].get(args.key) != args.rev or any(
                    e["key"] == args.key and e["action"] == "accept" for e in s["journal"]):
                die("本班已尝试代接或依据已变，核对原表，不能重复写")
            s["uncertain"][args.key] = pending
            s["journal"].append(dict(at=stamp(), key=args.key, rev=args.rev, evidence=args.evidence,
                                     action="accept", result="待核实，禁止重写"))
            save(self.file, s)
        if why := local_stop(self.wf.STATE, dict(shift=args.shift, key=args.key, rev=args.rev, record=rid)):
            # 这次连请求都没有发出，不要把“尚未写入”留作“写入结果不明”。
            with self.lock():
                latest = read(self.file)
                if latest.get("uncertain", {}).get(args.key) == pending:
                    del latest["uncertain"][args.key]
                    if latest["shift"] == args.shift:
                        event = next(e for e in reversed(latest["journal"])
                                     if e["key"] == args.key and e["action"] == "accept")
                        event.update(action="cancel", result="写入前停下")
                    save(self.file, latest)
            die(why)
        board.lark("+record-batch-update", "--base-token", base, "--table-id", "版本",
                   "--json", json.dumps({"update_records": {rid: change}}, ensure_ascii=False), timeout=60)
        matches = [r for r in board.read(base, "版本") if r["record_id"] == rid]
        if len(matches) != 1 or not confirmed(matches[0], pending):
            die("未核实代接结果，不自动重写")
        with self.lock():
            s = self.reload(args.shift)
            s["uncertain"].pop(args.key, None)
            next(e for e in s["journal"] if e["key"] == args.key and e["action"] == "accept")["result"] = "已核实代接"
            save(self.file, s)
        return self.scan(s)

    def allow(self, a):
        """本人在班中点名批一条：开发、代接、修关掉的 bug、回关掉的提问，或某个 PR 的审批动作。只认这条原行，PR 只认批时那次提交。"""
        if bool(a.pr_action) != a.key.startswith("pr:"):
            die("PR 要写 --pr-action，别的编号不写")
        if not a.quote.strip():
            die("请保留本人批准的原话")
        reviews = night_pr.grant(a) if a.pr_action else None
        with self.lock():
            s = self.reload(a.shift)
            if s["scope"]["readonly"]:
                die("只读试班不批开工，要做先交班重开")
            if s["seen"].get(a.key) != a.rev or s.get("failed"):
                die("编号或版本已变化，先重新扫描")
            if a.key in s.get("taken", {}):
                die("本人已接回此项")
            if reviews and not night_pr.included(s["scope"], a.key):
                die("审批授权超出本班范围")
            if reviews and not s["queue"][a.key].get("head"):  # 旧引擎扫的没记是哪次提交
                die("还不知道批的是哪次提交，先重新扫描")
            entry = dict(record=s["queue"][a.key]["record"], status=s["queue"][a.key].get("status", ""),
                         quote=a.quote, at=stamp())
            if reviews:
                entry.update(reviews=reviews, head=s["queue"][a.key]["head"])
            s["seq"] = s.get("seq", 0) + 1
            s["policy"].setdefault("allowed", {})[a.key] = entry
            s["journal"].append(dict(at=stamp(), key=a.key, rev=a.rev, action="allow", evidence=a.quote,
                                     result="批准" + (" " + "、".join(reviews["actions"]) if reviews else "")))
            save(self.file, s)
        return self.scan(self.reload(a.shift))

    def reply(self, a, s):
        """回给本人的提问：写回复、置已回（飞书照常提醒提问人），写前重读、写后读回，结果不明不重发。"""
        if not a.text.strip():
            die("回复不能空")
        if any(e["key"] == a.key and e["action"] == "reply" for e in s["journal"]):
            die("本班已回过或结果不明，核对原表，不重发")
        item = check_item(self.wf, s, a.key, a.rev, "reply")
        row = item["row"]
        base, who, binding, _ = board.identity(self.wf)
        if binding != s["binding"]:
            die("身份变化")
        rid, mark = row["record_id"], f"（项目助理 AI 代 {who} 回 · 班号 {a.shift}）"
        if [r for r in board.read(base, "沟通") if r["record_id"] == rid] != [row]:
            die("临写前原行已变，重新查表")
        with self.lock():
            latest = self.reload(a.shift)
            check_desk(self.wf, item)
            if why := choices.barrier(latest, a.key, rid):
                die(why)
            if latest["seen"].get(a.key) != a.rev or any(e["key"] == a.key and e["action"] == "reply"
                                                          for e in latest["journal"]):
                die("本班已回过或依据已变，核对原表，不重发")
            latest["journal"].append(dict(at=stamp(), key=a.key, rev=a.rev, evidence=a.evidence, action="reply",
                                          result="在途，结果不明勿重发"))
            save(self.file, latest)
        settle = lambda result: self._settle(a, "reply", result)
        if why := local_stop(self.wf.STATE, dict(shift=a.shift, key=a.key, rev=a.rev, record=rid)):
            settle("写入前停下")
            die(why)
        earlier = board.plain(row.get("回复")).strip()
        change = {"回复": (earlier + "\n" if earlier else "") + a.text.strip() + mark, "状态": ["已回"]}
        board.lark("+record-batch-update", "--base-token", base, "--table-id", "沟通",
                   "--json", json.dumps({"update_records": {rid: change}}, ensure_ascii=False), timeout=60)
        back = [r for r in board.read(base, "沟通") if r["record_id"] == rid]
        if len(back) != 1 or mark not in board.plain(back[0].get("回复")) or board.state("沟通", back[0]) != "已回":
            die("没读回回复，核对原表，不自动重写")
        settle("已回复：" + a.text.strip())
        return self.scan(self.reload(a.shift))

    def _settle(self, a, action, result):
        with self.lock():
            s = read(self.file)
            if s.get("shift") == a.shift:
                next(e for e in reversed(s["journal"]) if e["key"] == a.key and e["action"] == action)["result"] = result
                save(self.file, s)

    def run(self, a, s):
        wf, name = self.wf, a.task
        if not all(re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", key) for key in (name, a.request or name)):
            die("任务短名或委托号无效")
        item = check_item(wf, s, a.key, a.rev, "verify")
        bug = item["kind"] == "bug"
        if not bug and levels.load(wf.STATE).get("project"):
            if self.invoked_from.is_relative_to(wf.WT.resolve()):
                die("开发副本不能交办项目需求，请回发起检出。")
            import commission
            return commission.night(wf, a, s)
        if bug and not (a.repro or "").strip():
            die("需要 --repro 复现证据和 --evidence 原行为依据")
        if not branch(wf):
            die("没有可交付的分支")
        ticket = dict(shift=a.shift, key=a.key, rev=a.rev, request=a.request or name, record=item["row"]["record_id"],
                      contract=delivery.contract(item), task=name,
                      binding=s["binding"], into=wf.target(s["branch"]),
                      status=board.one(item["row"].get("处理状态" if bug else "状态")),
                      grant_status=board.one(item["row"].get("状态")), dependencies=item.get("dependencies", []),
                      doc=document(wf, name), evidence=a.evidence, repro=a.repro)
        prd = (wf.SHARED / name / "prd.md").read_text()
        tag = r"bug\s*#?\s*" + re.escape(a.key[4:]) if bug else re.escape(a.key)
        if not re.search(r"(?<![a-z0-9])" + tag + r"(?![a-z0-9])", prd, re.I):
            die("PRD 必须引用这一条的编号")
        own = self.choices_made(a.key, s, prd)
        ticket["origin"] = wf.repo.origin()
        ticket["repository"] = wf.repo.github(True)
        if not ticket["origin"] or not ticket["repository"]:
            die("不能核实 GitHub 仓库和目标分支，项目助理只交付到 PR，先不开工")
        wf.repo.night_base(wf.target(s["branch"]), wf.PR_STAGE, ticket["dependencies"])
        with wf.lock("start"), self.lock():
            latest = self.reload(a.shift)
            if a.key in latest["uncertain"]:
                die("代接结果待核实")
            running = jobs(wf)
            check_desk(wf, item)
            reserved = self.retained(latest)
            if other := delegated(running, a.key, ticket["record"], reserved):
                die(f"{a.key} 已委托 {other}，检查旧任务，不能重复开工")
            if name in reserved:
                die(f"{name} 已有委托，检查旧任务，不能复用短名")
            require_slot(wf, a.shift, running)
            queued = task_docs.queue(wf.SHARED / "queue.md")
            if name in queued:
                die("短名已经排队，不能接管已有任务")
            for other in set(queued).union(wf.tasks()):
                prior = task_docs.regular_path(wf.SHARED / other / "prd.md")
                if prior.is_file() and re.search(r"(?<![a-z0-9])" + tag + r"(?![a-z0-9])", prior.read_text(), re.I):
                    die(f"{other} 的 PRD 已提及 {a.key}，核对原任务，不能重复开工")
            wf.start([name], ticket)
            reserved[name] = dict(key=a.key, record=ticket["record"])
            latest["reserved"] = reserved
            latest["order"] = [o for o in latest.get("order", []) if o["key"] != a.key]
            latest["journal"].extend(dict(at=stamp(), key=a.key, rev=a.rev, action="decide", evidence=line) for line in own)
            save(self.file, latest)

    def choices_made(self, key, s, prd):
        """这次开工里项目助理替本人定的先后和补的活。这一级不许的当场拒，许的交回去记账，不靠它自己想起来写。"""
        extra = [line.strip().lstrip("-*").strip() for line in self.wf.section(prd, "补的活").splitlines() if line.strip()]
        if extra:
            die("PRD 里写了「补的活」，不能自行扩大已确认范围。用 ask 问本人，点头了写进范围，不补就删掉这一节")
        order = s.get("order", [])
        turn = [o["key"] for o in order]
        ahead = turn[:turn.index(key)] if key in turn else []
        started = {job["night"]["key"] for job in jobs(self.wf).values()}
        if skipped := [k for k in ahead if k not in looked(s) and k not in started]:
            die(f"排在前面的还没判：{'、'.join(skipped)}。先做它，或用 note 记下为什么先跳过")
        why = [o["why"] for o in order if o["key"] == key and o["why"] and len(order) > 1]
        return ["先做这件：" + line for line in why]

    def control(self, a):
        """只改本机交接状态。收回不等网络，放行先在锁外重读原件，锁内再核问题。"""
        key = getattr(a, "key", "")
        if a.cmd == "restore-advice" and ("WF_TASK" in os.environ or "WF_NIGHT" in os.environ
                                          or self.invoked_from.is_relative_to(self.wf.WT.resolve())):
            die("开发副本不能恢复合并提示，请本人回到发起检出操作")
        running = None
        before = read(self.file)
        # 交班后本人在原会话里答的也算。那一班不再派工，只销问题，不用重查原单。
        late = a.cmd == "answer" and before.get("shift") == a.shift and not active(before)
        if a.cmd in ("answer", "release", "restore-advice"):
            if a.cmd != "restore-advice" and not a.quote.strip():
                die("请保留本人明确决定的原话")
            if late:
                item = dict(rev=before["seen"].get(key), row=dict(record_id=before.get("pending", {}).get(key, {}).get("record")))
            else:
                before = self.reload(a.shift)
                item = night_pr.snapshot(self.wf, before["binding"], night_assist.policy(before), before["scope"])[0].get(key)
        with self.lock():
            s = read(self.file)
            if not late or s.get("shift") != a.shift:
                require_shift(s, a.shift)
            if a.cmd != "takeover":
                require_home(self.wf, s)
            rev = s["seen"].get(key)
            event = dict(at=stamp(), action=a.cmd, key=key, rev=rev)
            if a.cmd == "mode":
                s.update(choices.preference(a))
                event.update(result=f"{choices.MODES[s['mode']]} · {choices.CONTACTS[s['contact']]}")
            elif a.cmd == "takeover":
                known = s.get("queue", {}).get(key)
                job = next((j for j in jobs(self.wf).values()
                            if j["night"]["shift"] == a.shift and j["night"]["key"] == key), None)
                if not known and not job:
                    die("本班找不到此项，无法隔离时请先结束整班")
                if key in s.get("taken", {}):
                    return self.summary(s)
                record = job["night"]["record"] if job else known.get("record")
                s.setdefault("taken", {})[key] = dict(record=record, rev=rev, at=event["at"])
                event.update(result="已停新动作，在途结果待核")
            elif a.cmd == "ask":
                if not rev or a.rev != rev:
                    die("编号或版本已变化，先重新扫描")
                existing = s.get("pending", {}).get(key, {}).get("question") == a.question.strip()
                choices.ask(s, key, a.question)
                # 返回给提问人的原交件必须同时落盘。答复时可能已经拿不到任务文件。
                running = jobs(self.wf)
                s["tasks"] = history(s, progress(self.wf, s, running))
                if existing:
                    save(self.file, s)
                    return self.summary(s, running)
                event.update(result="登记待答问题", decision=s["pending"][key]["id"])
            else:
                if (not rev or not item or rev != item["rev"] or key in s["uncertain"]
                        or not late and (s.get("failed") or before.get("seq") != s.get("seq"))):
                    lark_cache.forget(self.wf.STATE)
                    die("原行、范围或依据已变化，先重新扫描再核对")
                rid = item["row"]["record_id"]
                guard = s.get("taken" if a.cmd == "release" else "pending", {}).get(key)
                if a.cmd != "restore-advice" and (not rid or not guard or guard.get("record") != rid):
                    die("编号与保留的原行不符，先核对原表，不能解除其他事项")
                running = jobs(self.wf)
                name = delegated(running, key, rid)
                if name and running[name]["phase"] not in self.wf.ENDED and a.cmd != "answer":
                    die("原任务尚在途，先核实停点")
                if a.cmd == "answer" and (guard["id"] != a.decision or guard["rev"] != rev):
                    die("待答问题或原版本不符，先查本班记录")
                # 交件文件暂缺也不能把这条答复当成普通问题。只认本班原交件。
                s["tasks"] = history(s, progress(self.wf, s, running))
                sent = next((n for n, j in s["tasks"].items() if j.get("pr") and j["key"] == key), None)
                if a.cmd == "restore-advice":
                    current = self.summary(s, running)["deliveries"].get(sent, {})
                    if (a.rev != rev or current.get("code") != "withheld" or current.get("decision") != a.decision
                            or current != s.get("deliveries", {}).get(sent)):
                        die("需先答复、重新扫描并核对本班仍阻塞的交件与问题号")
                    job = self.checked_job(s, sent, running, rid, a.head)
                    s.get("merge_holds", {}).pop(key, None)
                    event.update(task=sent, head=a.head, proof=job["proof"], decision=a.decision,
                                 result=f"问题号 {a.decision} · 仅恢复 {sent} {a.head} 的合并提示，待重扫")
                elif a.cmd == "answer":
                    s.setdefault("answered", {})[key] = dict(rev=rev, wrote=False)
                    if a.resume_merge_advice is not None:
                        self.checked_job(s, sent, running, rid, a.resume_merge_advice)
                        event.update(resume_merge_advice=a.resume_merge_advice)
                    # 旧参数只作交件校验。记录自由文本的这一步永远不能解除阻塞。
                    missing = not name and delegated({}, key, rid, self.retained(s))
                    event["delivered"] = bool(sent or missing)
                    if event["delivered"] and not landed(s, sent):
                        s.setdefault("merge_holds", {})[key] = a.decision
                if sent:
                    old = s.setdefault("deliveries", {}).get(sent, {})
                    if not old.get("expired"):
                        s["deliveries"][sent] = dict(old, code="rescan", reason="决定已更新，重新扫描核实交件")
                if a.cmd == "release":
                    if rev != a.rev:
                        die("接管记录或版本不符")
                    del s["taken"][key]
                    ticket = s.get("assistance", {}).get(key)
                    if ticket and ticket["rev"] != rev and item["action"] == "assist":
                        del s["assistance"][key]
                    event.update(result="本人交回范围，仍须核权", evidence=a.quote)
                elif a.cmd == "answer":
                    wait = key in underway(self.wf, running)
                    if wait:  # 问题先留着，在跑的才会停到检查点。停下就销
                        guard["said"] = a.quote
                    else:
                        del s["pending"][key]
                    event.update(result=f"已答复{f'，等 {name} 停下再用 resume 续' if wait else ''} · " + guard["question"],
                                 decision=a.decision, evidence=a.quote, task=sent or name)
            s["seq"] = s.get("seq", 0) + 1  # 锁外已开始的扫描不能覆盖本人刚改的决定
            s["journal"].append(event)
            save(self.file, s)
        return self.summary(s, running)

    @staticmethod
    def checked_job(s, name, running, rid, head):
        job = s["tasks"].get(name, {})
        old = s.get("deliveries", {}).get(name, {})
        if (not name or not job.get("proof") or job.get("record") != rid or name not in running
                or old.get("code") not in ("merge", "withheld") or old.get("proof") != job["proof"]
                or job["proof"] != delivery.proof(s, name, running[name])
                or not head or job["pushed"] != head or job["key"] in s.get("taken", {})):
            die("恢复提示需要本班已核实的原交件和完整提交号，先重新扫描")
        return job

    def resume(self, a):
        """仅本班、原票、已停、未推送且已明确答复的任务。答复只用一次。"""
        wf = self.wf
        with self.lock():
            s = self.reload(a.shift)
            choices.settle(s, underway(wf, jobs(wf)))
            save(self.file, s)
        answer = next((e for e in reversed(s["journal"]) if e["key"] == a.key
                       and e["action"] in ("ask", "answer", "takeover", "release")), {})
        if (answer.get("action") != "answer" or answer["decision"] != a.decision
                or not (name := answer.get("task")) or answer.get("used")):
            die("没有可续的本班原任务答复")
        st = wf.load(name)
        ticket = st.get("night")
        if (not ticket or ticket["shift"] not in (a.shift, *s.get("after", ())) or ticket["key"] != a.key
                or ticket["rev"] != answer["rev"] or st["phase"] not in ("need_human", "stopped", "stuck")
                or st.get("pushed") or st.get("night_pr")):
            die("只续本班或上一班没做完的原任务，已交出或已有推送先核实结果")
        ticket = {**ticket, "shift": a.shift}
        if why := check_task(wf, name, {**st, "night": ticket}, online=True):
            die(why)
        with wf.lock("start"), self.lock():
            current = self.reload(a.shift)
            if (current["journal"] != s["journal"] or wf.load(name) != st
                    or wf.work_process.occupied(name, st) or local_stop(wf.STATE, ticket)):
                die("任务或交接记录已变，先核实停点")
            require_slot(wf, a.shift, jobs(wf))
            answer["used"] = stamp()
            current["journal"] = s["journal"]
            save(self.file, current)
            self.hand_on(name, st, a.shift, answer["evidence"])

    def command(self, a):
        if a.cmd in ("end", "revoke"):
            return self.close(a.cmd == "revoke")
        if a.cmd in ("level", "every"):
            return getattr(self, a.cmd)(a)
        s = read(self.file)
        if a.cmd == "status":
            if a.shift and a.shift != s.get("shift"):
                if not re.fullmatch("[0-9a-f]{16}", a.shift):
                    die("班号格式错误")
                s = read(self.file.with_name(a.shift + ".json"))
                if s.get("shift") != a.shift:
                    die("找不到此班记录")
            summary = self.summary(s)
            if a.brief:
                print(brief(summary))
                return
            if a.with_brief:
                summary["brief"] = brief(summary)
            return summary
        if a.cmd in ("grant", "policy", "begin") or a.cmd == "scan" and not active(s):
            return self.open(a)
        if a.cmd == "wait":
            if active(s) and s["shift"] == a.shift and shutil.which("caffeinate"):
                subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL)
            return self.wait(a.shift)
        if a.cmd == "scan":
            if a.only or a.ids or a.mode or a.read_only or a.no_bugs or a.no_replies or a.works:
                die("已在值班，直接用 wf night scan 刷新本班范围。更改范围先交班")
            return self.scan(self.reload(s["shift"]))
        if a.cmd in ("mode", "ask", "answer", "takeover", "release", "restore-advice"):
            return self.control(a)
        if a.cmd == "allow":
            return self.allow(a)
        if a.cmd == "resume":
            return self.resume(a)
        if a.cmd == "review":
            return night_pr.review(self, a)
        if not a.evidence.strip():
            die("需要明确依据")
        s = self.reload(a.shift)
        if a.cmd == "note":
            level = levels.current(self.wf.STATE)
            if a.decided and level and level < levels.WAY:
                die(f"现在是 {levels.title(level)}，做法由本人定。改用 ask 问，附推荐")
            self.record(a, dict(action="decide" if a.decided else "note"))
            return {"noted": a.key}
        if a.cmd in ("assist", "deliver"):
            return self.assist(a, s)
        if a.cmd == "accept":
            return self.accept(a, s)
        if a.cmd == "reply":
            return self.reply(a, s)
        return self.run(a, s)


def command(wf, argv):
    watch = Watch(wf)
    os.chdir(wf.ROOT)
    try:
        result = watch.command(parser().parse_args(argv))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        die(f"值班操作未完成，核实后再继续：{exc}")
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
