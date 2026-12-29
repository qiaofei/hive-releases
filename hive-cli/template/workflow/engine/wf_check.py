"""Run the existing project checks in a disposable worktree."""
import fcntl
from hashlib import sha256
import json
import shutil
import socket
import sys
import time

from task_docs import replace_bytes


def gate_id(cfg):
    checks = {k: cfg.get(k, {}) for k in ("gate", "app", "setup")}
    return sha256(json.dumps(checks, sort_keys=True, default=str).encode()).hexdigest()


def remember(state, config, minutes, *, checked=False):
    # Delivery updates elapsed time. Only a full check verifies setup and app readiness.
    path = state / "gate.json"
    inputs = gate_id(config)
    record = {"minutes": minutes}
    if not checked:
        try:
            previous = json.loads(path.read_bytes()) if not path.is_symlink() else {}
            checked = isinstance(previous, dict) and previous.get("inputs") == inputs
        except (OSError, ValueError):
            pass
    if checked:
        record["inputs"] = inputs
    replace_bytes(path, json.dumps(record).encode())


def check(wf):
    # 同一仓的所有检出共用 .check 副本、日志和清理范围。
    wf.STATE.mkdir(parents=True, exist_ok=True)
    with (wf.STATE / "check.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("已有 wf check 在本仓运行，请等它结束后再试")
        run_check(wf)


def run_check(wf):
    if not (wf.GATE.get("command") or "").strip():
        sys.exit("请在 workflow/config.toml 配置 [gate] command，再跑 wf check")
    gate_minutes = None
    name, wt = ".check", wf.WT / ".check"
    shutil.rmtree(tmp := wf.STATE / name / "app-tmp", ignore_errors=True)
    tmp.mkdir(parents=True)
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    ready, wait_s = wf.APP.get("ready", "true"), wf.APP.get("ready_timeout_s", 60)
    gone = wf.APP.get("ready") and APP_GONE.format(ready=ready) or ""  # 配了 ready 的：停完再核一次应用真不应了
    app = wf.APP.get("start") and APP_SH.format(start=wf.APP["start"], ready=ready, wait=wait_s,
                                                 stop=wf.APP.get("stop") or "kill $APP_PID", gone=gone)
    wf.run(["git", "worktree", "remove", "--force", str(wt)], wf.MAIN, check=False)
    ok = not wf.run(["git", "worktree", "add", "--detach", str(wt), "HEAD"], wf.ROOT, check=False).returncode
    print(f"{'过  ' if ok else '没过'}  在当前分支头（{wf.git('rev-parse', '--short', 'HEAD', cwd=wf.ROOT, check=False)}）上切临时副本", flush=True)
    env, ran = {"PORT": str(port), "APP_TMP": str(tmp)}, False
    try:
        for what, cmd, mins in (("setup", wf.SETUP.get("command"), wf.SETUP.get("timeout_min", 30)),
                                ("gate", wf.GATE.get("command"), wf.GATE.get("timeout_min", 30)), ("app", app, wait_s / 30 + 5)):
            if not (ok and cmd):
                print(f"跳过  [{what}]：{'没配' if ok else '前面没过'}", flush=True)
                continue
            t0, ran = time.time(), ran or what == "setup"
            rc, out = wf.sh(cmd, wt, wf.STATE / name / f"{what}.log", name, mins, env=env)
            took, ok = round((time.time() - t0) / 60, 1), rc == 0
            if what == "gate" and ok:
                gate_minutes = took
            print(f"{'过  ' if ok else '没过'}  [{what}] {took:g} 分钟" + ("" if ok else f"（{rc}）末尾：\n{wf.tail(out, 15)}"), flush=True)
    finally:
        if ran and wf.SETUP.get("cleanup"):  # 跑过 [setup] 的照样收（库之类），免得下次 check 撞上
            rc = wf.sh(wf.SETUP["cleanup"], wt, wf.STATE / name / "cleanup.log", name, 10, env=env)[0]
            ok = ok and rc == 0
            print(f"{'过  ' if rc == 0 else '没过'}  [setup] cleanup（{wf.STATE / name / 'cleanup.log'}）", flush=True)
        wf.sweep(name)
        removed = wf.run(["git", "worktree", "remove", "--force", str(wt)], wf.MAIN, check=False)
        if removed.returncode and ok:
            print(f"没过  删除临时副本：{removed.stderr.strip()}", flush=True)
            ok = False
    if ok and gate_minutes is not None:
        remember(wf.STATE, wf.CFG, gate_minutes, checked=True)
    sys.exit(0 if ok else 1)


APP_SH = """{start} &
APP_PID=$!; export APP_PID; n=0
until {ready}; do n=$((n+1)); [ $n -ge {wait} ] && {{ echo "wf: {wait} 次内 ready 没过"; exit 3; }}; sleep 1; done
echo "wf: ready 过了"
( {stop} ) || {{ echo "wf: stop 没过"; exit 4; }}
n=0
while kill -0 $APP_PID 2>/dev/null; do n=$((n+1)); [ $n -ge 10 ] && {{ echo "wf: 停了 10 秒还没退"; exit 4; }}; sleep 1; done
{gone}"""
APP_GONE = """n=0; while {ready}; do n=$((n+1)); [ $n -ge 10 ] && {{ echo "wf: 停了 10 秒应用还在（ready 还过）"; exit 4; }}; sleep 1; done"""
