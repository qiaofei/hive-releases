"""通过插件自带的 wf 读取项目配置与同一份目标记录。面板不能传路径、命令或模型。"""
import json
import re
import subprocess
import sys
from pathlib import Path

WF = Path(__file__).resolve().parents[2] / "template/workflow/engine/wf"
MEASURE = "workflow/outcome.json"
MATERIALS = {"readme": "README.md", "domain": "workflow/domain.md", "design": "workflow/design.md",
             "inbox": "workflow/goal-inputs"}
OPS = {"goal", "goal-start", "goal-answer", "goal-note", "goal-pause", "goal-close", "goal-resume",
       "goal-run", "goal-show", "goal-plan"}


def require(ok):
    if not ok:
        raise SystemExit("跟进操作或版本有误，请从「助理在办」重新打开。")


def present(name, directory=False):
    root = Path.cwd()
    path = root / name
    try:
        return path.resolve() == path and (path.is_dir() if directory else path.is_file())
    except (OSError, RuntimeError):
        return False


def available():
    return {key: name for key, name in MATERIALS.items() if present(name, key == "inbox")}


def invoke(req):
    op = req["op"]
    require(op in OPS)
    action = op.removeprefix("goal-") if op != "goal" else "status"
    require(action in ("status", "show", "plan") or req.get("confirm") is True)
    args, body = [action], ""
    if action == "start":
        choices = available()
        keys = req.get("materials", [])
        minutes = req.get("minutes", 480)
        require(isinstance(keys, list) and len(keys) <= len(choices) and type(minutes) is int
                and minutes in (30, 240, 480, 1440))
        for k in keys:
            require(isinstance(k, str) and k in choices)
            args.extend(["--source", choices[k]])
        previous = req.get("goalId")
        require(previous is None or isinstance(previous, str) and re.fullmatch("[0-9a-f]{20}", previous))
        args.extend(["--stdin", "--watch-minutes", str(minutes), "--after", previous or "empty"])
        below = req.get("below")
        if below is not None:
            require(type(below) is int and 1 <= below <= 100 and present(MEASURE))
            args.extend(["--measure", MEASURE, "--below", str(below)])
        body = json.dumps({k: req.get(k, "") for k in ("text", "criteria", "note")}, ensure_ascii=False)
    elif action != "status":
        goal = req.get("goalId")
        require(isinstance(goal, str) and re.fullmatch("[0-9a-f]{20}", goal))
        args.extend(["--id", goal])
        if action in ("note", "answer", "plan"):
            rev = req.get("revision")
            require(isinstance(rev, str) and re.fullmatch("[0-9a-f]{64}", rev))
            args.extend(["--revision", rev])
        if action == "answer":
            question = req.get("question")
            require(isinstance(question, str) and re.fullmatch("[0-9a-f]{20}", question))
            args.extend(["--question", question])
        if action in ("note", "answer"):
            body = req.get("note")
            require(isinstance(body, str))
        if action in ("resume", "note", "run"):
            args.append("--background")
        if action == "show":
            turn = req.get("turn")
            require(type(turn) is int and 1 <= turn <= 6)
            args.extend(["--turn", str(turn)])
    try:
        p = subprocess.run([sys.executable, "-IB", str(WF), "goal", *args], input=body,
                           capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise SystemExit("未收到目标回执，请先刷新核对，勿重复提交。") from None
    if p.returncode:
        lines = p.stderr.strip().splitlines()
        raise SystemExit(lines[0][:240] if len(lines) == 1 else "目标操作未完成，请检查本机项目和引擎。")
    result = json.loads(p.stdout)
    if action == "show":
        return {"turn": result}
    if action == "plan":
        return {"plan": result}
    return {"goal": result, "materials": available(), "measure": MEASURE if present(MEASURE) else ""}
