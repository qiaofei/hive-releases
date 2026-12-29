"""Top-level wf commands after project configuration and isolated imports are ready."""
import contextlib
import os
import shutil
import subprocess
import sys


def pending(wf):
    here = wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False)
    with wf.lock("queue"):
        rows = wf.task_docs.queue(wf.SHARED / "queue.md")
        return wf.task_docs.pending(rows, wf.tasks(), wf.target(here), wf.ROOT, wf.load,
                                    wf.ENDED, wf.work_process.supervisor, here)


def shared_queue(wf):
    # Read the queue once, then choose a release per item. Recheck membership
    # under the start lock: another window might have finished it in the meantime.
    todo = pending(wf)
    resolver = wf.BUNDLE.parent.parent / "resolver/v1/hive_runtime.py"
    for name, _ in todo:
        result = subprocess.run([sys.executable, "-IB", resolver, "dispatch", "wf", "_queued", name], cwd=wf.ROOT)
        if result.returncode:
            print(f"✗ 没起 {name}，请核对这条任务。")
    if not todo:
        print("没有要起的任务（用 wf work list 查看未结工作和需要核实的事项）")


def supervise(wf, name, message):
    st = wf.load(name)
    if st.get("runtime_id") != wf.task_runtime(st):
        sys.exit("开工版本已变化，请核对任务记录。")
    if shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL)
    try:
        wf.supervise(name, message)
    except BaseException as error:
        if not wf.load(name).get("commission"):
            wf.end(name, wf.load(name), "stuck", f"脚本出错：{str(error)[-300:] or repr(error)}")
        raise


def main(wf, args):
    command, *rest = args or [""]
    if command == "work" and rest[:1] == ["options"] or command == "start" and "--request" in rest:
        import commission
        commission.command(wf, rest[1:] if command == "work" else rest, preview=command == "work")
    elif command == "work":
        # Records are readable without project settings, so the lookup began before they were loaded.
        import work
        work.command(wf, rest, wf.pending)
    elif command == "goal":
        import goal
        goal.command(wf, rest)
    elif command == "night":
        wf.night().command(wf, rest)
    elif command == "team":
        import handoff
        handoff.command(wf, rest)
    elif command == "baseline":
        with wf.lock("start") if "--ff-only" in rest else contextlib.nullcontext():
            wf.repo.baseline(rest, wf.ROOT, busy=lambda: any(
                wf.work_process.occupied(t, wf.load(t)) for t in wf.tasks()))
    elif command == "check":
        wf.wf_check.check(wf)
    elif command == "switch" and rest:
        with wf.lock("start"):
            wf.wf_ai.switch(wf, rest[0])
    elif command == "_run" and len(rest) == 2:
        supervise(wf, *rest)
    elif command == "start" and not rest and wf.RUNTIME_ID:
        shared_queue(wf)
    elif command == "_queued" and len(rest) == 1 and wf.RUNTIME_ID:
        with wf.lock("start"):
            if (rest[0], "") in pending(wf):
                # A batch names no task, so it must not pass for the person naming this one.
                if not wf.load(rest[0]) and wf.goal_reference(wf.SHARED / rest[0] / "prd.md"):
                    sys.exit("目标演练只能由本人点名 wf start <短名> 开新任务，不能代接或自动起跑。")
                wf.start(rest)
    elif command == "start" or command == "stop" and rest:
        with wf.lock("start"):
            wf.start(rest) if command == "start" else wf.work_process.stop(wf, rest[0])
    elif command == "wait" and rest:
        wf.wait(rest[0])
    elif command == "status":
        wf.work_process.status(wf)
    else:
        print(wf.__doc__)
