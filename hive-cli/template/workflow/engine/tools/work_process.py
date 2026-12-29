"""Recognize the wf supervisor, including after a reboot or an engine upgrade."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

UNKNOWN = "无法核实原监督进程。请在原工作区核实进程和在途结果，恢复进程查询后再操作。"
PYTHON = r"(?:.*?/)?(?:[Pp]ython|[Pp]y[Pp]y)[0-9.]*[td]*(?:-intel64)?"


def process(pid):
    """None if gone, empty tuple if identity cannot be checked. Never retain argv."""
    if pid is None:
        return None
    if type(pid) is not int or pid <= 1 or pid > 2**31 - 1:
        return ()
    try:
        os.kill(pid, 0)
        result = subprocess.run(
            ["ps", "-ww", "-p", str(pid), "-o", "lstart=", "-o", "command="],
            env={**os.environ, "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8", "TZ": "UTC"},
            timeout=3, capture_output=True, text=True, errors="replace")
        if result.returncode or not result.stdout.strip():
            os.kill(pid, 0)  # It may have finished between the two reads.
            return ()
        match = re.match(r"^(.{24})\s+(.+)", result.stdout.lstrip())
        return match.groups() if match else ()
    except ProcessLookupError:
        return None
    except (OSError, subprocess.TimeoutExpired):
        return ()


def started(pid):
    info = process(pid)
    return info[0] if info else None


def remember_shell(folder, pid):
    # Some macOS child processes hide their environment. Keep a second way to
    # find a gate's process group without trusting a stale numeric sh.pid.
    import task_docs
    if birth := started(pid):
        task_docs.replace_bytes(folder / "sh.owner", json.dumps([pid, birth]).encode())


def shell_group(folder):
    try:
        pid, birth = json.loads((folder / "sh.owner").read_text())
        if birth and started(pid) == birth and os.getpgid(pid) == pid:
            return [pid]
    except (OSError, ValueError, TypeError):
        pass
    return []


def supervisor(name, st):
    """True, False or unknown. Unknown consumes a slot and can never be signalled."""
    info = process(st.get("sup"))
    if info is None:
        return False
    if not info or not st.get("phase"):
        return None
    stamp, cmd = info
    if st.get("sup_start") and stamp != st["sup_start"]:
        return False
    # Old versions recorded only a pid. Require the actual Python invocation of
    # the project's wf, not a substring in a shell command or the user's message.
    expected = {Path(__file__).resolve().parents[1] / "wf"}
    home = st.get("home")
    if home:
        if not isinstance(home, str):
            return None
        expected.add(Path(home) / "workflow/engine/wf")
    task = r"\s+_run\s+" + re.escape(name) + r"(?:\s|$)"
    match = re.match(PYTHON + r"\s+(?:-IB\s+)?(/.+?/wf)" + task, cmd)
    if match:
        # A caller may launch from another checkout's engine or a symlink.
        # With no recorded start time, only accept a known script; a different
        # spelling or an unrecognized engine is not proof the owner has died.
        if st.get("sup_start"):
            return True
        try:
            path = Path(match[1]).resolve()
            if any(path == candidate.resolve() for candidate in expected):
                return True
        except (OSError, RuntimeError, ValueError):
            pass
        return None
    if st.get("sup_start") or re.search(r"/wf" + task, cmd):
        # An unfamiliar interpreter may still be supervising this task. Keep
        # the slot occupied until the original command can be verified.
        return None
    if cmd.startswith(("(", "[")) or cmd in ("?", "??") or re.fullmatch(PYTHON, cmd):
        return None
    return False


def occupied(name, st):
    return supervisor(name, st) is not False


def checked(name, st):
    found = supervisor(name, st)
    if found is None:
        raise SystemExit(f"{name} {UNKNOWN}")
    return found


def status(wf):
    """Keep the original one-line interface used by older workbenches."""
    rows, states = [], {}
    for name in wf.tasks():
        try:
            st = wf.load(name)
            if (not isinstance(st.get("phase"), str) or not isinstance(st.get("home"), str)
                    or type(st.get("seq", 0)) not in (int, float)):
                raise ValueError
            states[name] = st
        except (OSError, ValueError, TypeError):
            rows.append((0, 0, name, f"{name} · 任务记录损坏，请先核对 state.json"))
    live_slots = {name for name, st in states.items() if st["phase"] == "slot" and occupied(name, st)}
    for name, st in states.items():
        try:
            ph = st["phase"]
            if ph == "merged":
                continue
            away = st["home"] != str(wf.ROOT) and Path(st["home"]).exists()
            last = wf.progress(name)
            live = supervisor(name, st)
            if ph not in wf.ENDED and live is not True:
                ph = "stuck"
                st["said"] = UNKNOWN if live is None else f"盯它的进程没了（wf start {name} 续上）"
            n = ""
            if ph == "slot":
                before = sum(states[key].get("seq", 0) < st.get("seq", 0) for key in live_slots)
                n = f"第 {before + 1}"
            word = {"stopped": "收掉了 · ", "running": "还在跑：" + (last[-1] if last else "刚起")}.get(
                ph, "" if ph in wf.ENDED else wf.doing(st, ph, n))
            word = (st["note"] + " · " if st.get("note") else "") + word + ((st.get("said") or "") if ph in wf.ENDED else "")
            order = {"need_human": 0, "stuck": 1, "running": 2, "queued": 2, "gating": 2, "quota": 3, "stopped": 5}.get(ph, 4)
            home = f"（{Path(st['home']).name} 那份检出起的，回话、续上到那儿打）" if away else ""
            detail = word if st.get("dependency_review") else word[:140]
            rows.append((order, float(st.get("seq", 0)), name, f"{name:24} →{st.get('into', '?')}{home}  {detail}"))
        except (OSError, ValueError, TypeError, KeyError):
            rows.append((0, 0, name, f"{name} · 任务状态待核，请检查原件"))
    print("\n".join(r[3] for r in sorted(rows)) or "没有没交出的任务（交出的看通知、PR 和那条分支的 workflow/tasks/）")
