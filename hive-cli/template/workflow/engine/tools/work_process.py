"""Recognize the wf supervisor, including after a reboot or an engine upgrade."""
import contextlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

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


def env_pids(proc, run, main, mark):
    if proc.is_dir():
        found, want = [], b"\0" + mark.encode() + b"\0"
        for d in proc.iterdir():
            with contextlib.suppress(OSError):
                if d.name.isdigit() and want in b"\0" + (d / "environ").read_bytes() + b"\0":
                    found.append(int(d.name))
        return found
    return [int(l.split()[0]) for l in run(["ps", "-E", "-ax", "-o", "pid=,command="], main, check=False)
            .stdout.splitlines() if f" {mark} " in f" {l} "]


def sweep(folder, env_pids, alive):
    found, shp = [], folder / "sh.pid"
    # Never signal a bare PID from a previous installation.
    shp.unlink(missing_ok=True)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        pids = [p for p in env_pids(f"WF_LOGS={folder}") if p != os.getpid()]
        pids = list(dict.fromkeys(pids + shell_group(folder)))
        found = found or pids
        for pid in pids:
            with contextlib.suppress(OSError):
                g = os.getpgid(pid)
                os.killpg(g, sig) if g != os.getpgrp() else os.kill(pid, sig)
        for _ in range(30 if pids else 0):  # 最多等 3 秒，都退了就不等
            if not any(alive(p) for p in pids):
                break
            time.sleep(0.1)
    (folder / "sh.owner").unlink(missing_ok=True)
    return found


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


def interrupted(name, st):
    if "stage" in st:
        return "分工中断，请核对原委托和在途回执，勿重派。"
    if st.get("commission"):
        return "原委托中断，请查回执，不重发或重置次数。"
    return "演练中断，请核对原请求和候选，不可续跑。" if st.get("goal_local") else f"盯它的进程没了（wf start {name} 续上）"


def stop(wf, name):
    st = wf.load(name) or sys.exit(f"没有任务 {name}")
    if st.get("commission"):
        import commission_run
        return commission_run.stop(wf, name, st)
    if st.get("goal_local") and st["phase"] in wf.ENDED:
        sys.exit(f"{name} 演练已结束，结果和原始回执已保留。")
    if "stage" in st and st["phase"] in wf.ENDED:
        sys.exit(f"{name} 本轮已停，请核对原分工和回执。")
    if st.get("phase") == "merged":
        sys.exit(f"{name} 已交出，没什么可收")
    if checked(name, st):
        with contextlib.suppress(ProcessLookupError):
            os.kill(st["sup"], signal.SIGKILL)
    note = "本次演练不再续跑" if st.get("goal_local") else f"核对后用 wf start {name} 续上"
    if "stage" in st:
        note = f"请查 wf work show job:{st['stage']['key']} 并核对在途结果，勿重派"
    wf.end(name, st, "stopped", f"收了 {len(wf.sweep(name))} 个进程，{note}")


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
            if "commission" in st or "work_candidate" in st:
                import commission_view
                message = " · ".join(commission_view.message(wf, name, st).splitlines())
                rows.append((0 if ph in wf.ENDED else 2, float(st.get("seq", 0)), name, message))
                continue
            if ph == "merged":
                continue
            away = st["home"] != str(wf.ROOT) and Path(st["home"]).exists()
            last = wf.progress(name, st)
            live = supervisor(name, st)
            if ph not in wf.ENDED and live is not True:
                ph = "stuck"
                st["said"] = UNKNOWN if live is None else interrupted(name, st)
            n = ""
            if ph == "slot":
                before = sum(states[key].get("seq", 0) < st.get("seq", 0) for key in live_slots)
                n = f"第 {before + 1}"
            word = {"stopped": "收掉了 · ", "running": "还在跑：" + (last[-1] if last else "刚起")}.get(
                ph, "" if ph in wf.ENDED else wf.doing(st, ph, n))
            word = (st["note"] + " · " if st.get("note") else "") + word + (wf.task_message(st) if ph in wf.ENDED else "")
            order = {"need_human": 0, "stuck": 1, "running": 2, "queued": 2, "gating": 2, "quota": 3, "stopped": 5}.get(ph, 4)
            home = ""
            if away:
                hint = "回原处核对目标和候选" if "goal_local" in st or "goal_candidate" in st else "回话、续上到那儿打"
                home = f"（{Path(st['home']).name} 那份检出起的，{hint}）"
            detail = word if st.get("dependency_review") or st.get("goal_candidate") else word[:140]
            rows.append((order, float(st.get("seq", 0)), name,
                         f"{name:24} →{st.get('into', '?')}{home}  {detail}".replace("\n", " ")))  # One task, one line.
        except (OSError, ValueError, TypeError, KeyError):
            rows.append((0, 0, name, f"{name} · 任务状态待核，请检查原件"))
    print("\n".join(r[3] for r in sorted(rows)) or "没有没交出的任务（交出的看通知、PR 和那条分支的 workflow/tasks/）")
