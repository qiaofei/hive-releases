"""目标、轮次和回执共用本仓的状态目录。读取不会有副作用。"""
import contextlib
import csv
import json
import os
import subprocess
import time

import task_docs
from goal_inputs import collect, digest

LIVE = ("ready", "working", "waiting")


def now():
    return int(time.time())


def process_start(pid):
    try:
        stat = subprocess.run(["ps", "-p", str(pid), "-o", "stat=", "-o", "lstart="], capture_output=True,
                              text=True, timeout=5, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.split(None, 1)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("无法核实目标执行进程，请先核对本机状态。") from None
    return stat[1].strip() if len(stat) == 2 and not stat[0].startswith("Z") else ""


def set_phase(g, phase, reason):
    if (g.get("phase"), g.get("reason")) != (phase, reason):
        if phase == "paused":
            # 接回后只认新批次。材料撤走、配置改变等自动暂停也要使在途结果失效。
            g["retired"] = len(g["rounds"])
        if phase in ("paused", "exhausted", "closed"):
            for turn in g["rounds"][-1:]:
                if turn["state"] == "working":
                    turn.update(state="cancelled", reason="本轮已停止，迟到回执只留档。")
        g.update(phase=phase, reason=reason)
        g["events"].append(dict(at=now(), phase=phase, reason=reason))


def restore_questions(g):
    """旧记录只在稿里留问题，或曾按文字去重。逐轮恢复，同一份记录每次读到同一个号。"""
    questions = g.setdefault("questions", [])
    for number, turn in enumerate(g["rounds"], 1):
        if turn["state"] != "accepted":
            continue
        call = turn["calls"][-2]
        text = call["reply"]["question"]
        if text and not any(q["turn"] == number and q["stamp"] == turn["stamp"] and q["text"] == text
                            for q in questions):
            identity = digest([g["id"], number, turn["stamp"], call["id"], text])[:20]
            questions.append(dict(id=identity, turn=number, text=text, stamp=turn["stamp"],
                                  at=turn["calls"][-1]["finished"]))


def restore_pauses(g):
    """早期快照只记事件。按事件先后还原接回时的轮次，不靠秒级时钟猜先后。"""
    turns = g["rounds"]
    if "retired" not in g:
        starts = boundary = 0
        for event in g["events"]:
            if event["phase"] == "working" and event.get("reason") == "正在查找反例、选择方向和起草交件。":
                starts += 1
            if event["phase"] == "paused":
                boundary = starts
        # 旧版会合并连续同名事件。有接回却不能逐轮定位时只保留历史。
        paused = any(e["phase"] == "paused" for e in g["events"])
        g["retired"] = len(turns) if paused and starts != len(turns) else boundary
    if type(g["retired"]) is not int or not 0 <= g["retired"] <= len(turns):
        raise ValueError("目标接回记录有误，请先核对原件。")
    for turn in turns[:g["retired"]]:
        if turn["state"] == "working":
            turn.update(state="cancelled", reason="早期记录的请求已经暂停，只留档，不再接续。")


def binding(wf):
    branch = wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False)
    if not branch:
        raise ValueError("请在有分支的检出中运行目标。")
    meta = (wf.MAIN / ".git").stat()
    config = [p.read_bytes().hex() if p.exists() else None for p in (wf.ROOT / wf.CONF, wf.MAIN / wf.LOCAL)]
    return dict(home=str(wf.ROOT), branch=branch, owner=os.getuid(),
                identity=digest([meta.st_dev, meta.st_ino, wf.repo.origin(), config]))


def specialist(wf, key):
    """只绑定当前岗位的专业范围和模型行。卡正文不送往模型，也不继承岗位工具。"""
    import role_skills
    import team_roles
    folder = wf.HERE / "cards"
    try:
        rows = team_roles.lookup(folder, wf.ROOT, strict=True)
        role = next((r for r in rows if r["id"] == key and not r["coordinator"]), None)
        if not role or not role["cards"] or not role["job"]:
            raise ValueError("请用 wf team roles 核对本项目已启用的专业岗位 ID。")
        cards = [wf.ROOT / role["path"]] if "path" in role else [folder / (c + ".md") for c in role["cards"]]
        return dict(id=key, name=role["name"], job=role["job"], card=role["cards"][0],
                    version=digest([role, *map(role_skills.role_text, cards)]))
    except (role_skills.Refused, OSError, RuntimeError) as exc:
        raise ValueError("项目岗位或职责卡无法核实，请先核对原件。") from exc


def mandate(g):
    """职责只能显式重建。后续补充的证据和答复不属于授权。"""
    return digest([g[k] for k in ("id", "binding", "text", "criteria", "sources", "measure", "below",
                                  "responsibility", "runtime_id", "created", "watch", "until", "budget")])


def changed(wf, g):
    try:
        if binding(wf) != g["binding"]:
            return True
        if "responsibility" in g:
            role = g["responsibility"]
            return (g["runtime_id"] != wf.RUNTIME_ID or mandate(g) != g.get("mandate")
                    or specialist(wf, role["id"]) != role)
        return False
    except (OSError, ValueError, TypeError, KeyError):
        return True


def write(path, obj):
    task_docs.replace_bytes(path, json.dumps(obj, ensure_ascii=False, allow_nan=False).encode())


class Store:
    def __init__(self, wf):
        self.wf = wf
        self.folder = task_docs.regular_path(wf.STATE / "goals")
        self.path = task_docs.regular_path(self.folder / "current.json")

    def read(self):
        if not self.path.exists():
            return {}
        obj = json.loads(self.path.read_text())
        # 较早的观察进程须拒绝新职责，不能按普通目标略过岗位、期限或证据门槛。
        if not isinstance(obj, dict) or obj.get("schema") != (
                2 if "responsibility" in obj and obj.get("phase") != "closed" else 1):
            raise ValueError("目标记录格式不兼容，已停止操作，请保留原件。")
        try:
            restore_pauses(obj)
            restore_questions(obj)
        except (AttributeError, KeyError, IndexError, TypeError):
            raise ValueError("目标记录不完整，无法核对各轮待答事项。") from None
        return obj

    @contextlib.contextmanager
    def update(self, expected=None, *, create=True):
        with self.wf.lock("goal", create=create):
            if create:
                self.folder.mkdir(mode=0o700, exist_ok=True)
            goal = self.read()
            if expected is not None and goal.get("id") != expected:
                raise ValueError("目标已更换，请重新查看。")
            before = digest(goal)
            yield goal
            if digest(goal) != before:
                write(self.path, goal)

    def archive(self, goal):
        write(self.folder / (goal["id"] + ".json"), goal)

    def receipt(self, call):
        return task_docs.regular_path(self.folder / (call["id"] + ".receipt.json"))

    def record(self, call, reply):
        write(self.receipt(call), dict(request=call["id"], role=call["role"], **reply))

    def receive(self, call):
        path = self.receipt(call)
        if not path.exists():
            return False
        try:
            result = json.loads(path.read_text())
            if (not isinstance(result, dict) or result.get("request") != call["id"]
                    or result.get("role") != call["role"] or type(result.get("finished")) is not int):
                return False
            if "error" in result:
                if set(result) != {"error", "request", "role", "finished"} or not result["error"]:
                    return False
            else:
                import goal_ai
                if set(result) != {"reply", "usage", "request", "role", "finished"}:
                    return False
                goal_ai.validate(call["role"], result["reply"])
        except (OSError, ValueError):
            return False
        call.update(result)
        return True

    def confirmed(self, turn):
        """既核对完整稿，也核对在途轮次中每一份已收到的原回执。"""
        calls = turn["calls"]
        working = turn["state"] == "working"
        if not 1 <= len(calls) <= 4 or len({c["id"] for c in calls}) != len(calls):
            return False
        for role, call in zip(("author", "reviewer") * 2, calls):
            original = {k: call[k] for k in ("id", "role", "started")}
            if call["role"] != role or "error" in call:
                return False
            if working and call is calls[-1] and "finished" not in call:
                return call == original
            if not self.receive(original) or digest(original) != digest(call):
                return False
        return working or (len(calls) in (2, 4) and calls[-1]["reply"]["verdict"] == "pass")

    def intact(self, g):
        return all(self.confirmed(t) for t in g["rounds"][g["retired"]:]
                   if t["state"] in ("accepted", "working"))

    def history(self, turn):
        # 本人叫停后，迟到的回复只能在原件页看，不能变回有效决策。
        if turn["state"] == "cancelled" and turn["calls"] and "finished" not in turn["calls"][-1]:
            last = turn["calls"][-1].copy()
            if self.receive(last):
                return dict(turn, calls=[*turn["calls"][:-1], dict(last, late=True)])
        return turn

    def busy(self, goal):
        runner = goal.get("runner")
        if not runner or not runner.get("start") or not self.wf.alive(runner["pid"]):
            return False
        try:
            return process_start(runner["pid"]) == runner["start"]
        except ValueError:
            return True  # 进程仍在，无法确认归属时不能并发起第二个

    def local(self, g):
        return (g.get("binding", {}).get("owner") == os.getuid()
                and g["binding"]["home"] == str(self.wf.ROOT))

    def previous(self, g):
        # 异检出只交还不含目标号或内容的表单代次，旧空表单也须失效。
        if not g:
            return "empty"
        return g["id"] if self.local(g) else digest(["closed", g["id"]])[:20]

    def observed(self, g):
        if (g["phase"] in ("paused", "closed") or now() >= g["until"] or changed(self.wf, g)):
            return ""
        try:
            return collect(self.wf.ROOT, g)["stamp"]
        except (ValueError, OSError, csv.Error):
            return ""

    def public(self, g):
        if not g:
            return {"phase": "empty"}
        if not self.local(g):
            if g["phase"] == "closed":
                return {"phase": "empty", "after": self.previous(g)}
            return dict(phase="elsewhere", branch=g["binding"]["branch"],
                        reason="本项目已有目标，请回原检出核对。")
        summary = {k: g[k] for k in ("id", "text", "criteria", "sources", "below", "measure", "created",
                                    "until", "watch", "budget", "phase", "reason", "events")}
        if "responsibility" in g:
            summary["responsibility"] = g["responsibility"]
        observed = self.observed(g)
        questions = g.get("questions", [])
        summary.update(branch=g["binding"]["branch"], running=self.busy(g), history=[], result={}, calls=0,
                       questions=questions, pending=[q for q in questions if not q.get("answer")], current=False)
        retired = g.get("retired", 0)
        unconfirmed = False
        for i, turn in enumerate(g["rounds"], 1):
            calls = [{k: call[k] for k in ("id", "role", "started", "finished", "usage", "error") if k in call}
                     for call in turn["calls"]]
            summary["history"].append(dict(number=i, stamp=turn["stamp"], state=turn["state"],
                                           signal=turn["signal"], calls=calls, reason=turn.get("reason", ""),
                                           materials=[src["name"] for src in turn["sources"]]))
            if "fresh" in turn:
                summary["history"][-1]["fresh"] = turn["fresh"]
            summary["calls"] += len(calls)
            if turn["state"] in ("accepted", "working") and not self.confirmed(turn):
                unconfirmed |= i > retired
                summary["history"][-1].update(state="unverified", reason="本轮原回执缺失或与记录不符。")
            elif turn["state"] == "accepted" and not summary["current"]:
                summary["result"] = dict(number=i, **turn["calls"][-2]["reply"],
                                         review=turn["calls"][-1]["reply"]["reason"])
                # 等待时可回看匹配的旧批次。达标、停工等最终判断只能由最后一轮证明。
                latest = i == len(g["rounds"])
                summary["current"] = (i > retired and turn["stamp"] == observed
                                      and (g["phase"] == "waiting" or
                                           latest and g["phase"] in ("met", "stopped", "exhausted")))
        # 老问题仍占待决项，不能拿新一轮的有效结果替缺失的旧回执背书。
        for index, q in enumerate(summary["pending"]):
            i = q["turn"]
            if (not 1 <= i <= len(g["rounds"]) or summary["history"][i - 1]["state"] != "accepted"
                    or q["stamp"] != g["rounds"][i - 1]["stamp"]
                    or q["text"] != g["rounds"][i - 1]["calls"][-2]["reply"]["question"]):
                summary["pending"][index] = dict(q, unverified=True)
        summary["revision"] = digest([g["id"], g["notes"], summary["history"], questions, observed,
                                      g["phase"], retired, sum(e["phase"] == "paused" for e in g["events"])])
        if g["phase"] == "met" and not summary["current"]:
            reason = ("观察已到期。交件时达到目标，到期后没有重读材料，以下只供回看。"
                      if now() >= g["until"] else "达标时的材料已变化或无法再核实，只保留历史结论。")
            summary.update(phase="stale", reason=reason)
        elif g["phase"] == "waiting" and summary["current"] and summary["result"]["number"] < len(g["rounds"]):
            summary["reason"] = "这批材料已有结果，沿用原轮次，不重复调用。"
        elif g["phase"] == "waiting" and not summary["current"] and summary["result"]:
            held = any(t["stamp"] == observed for t in g["rounds"][:retired])
            summary["reason"] = ("已接回的批次只供回看，等待新证据。" if held
                                 else "原件已变化或无法核实，下方是上一批结果。")
        if g["phase"] in (*LIVE, "paused", "uncertain") and now() >= g["until"]:
            summary.update(phase="exhausted", current=False, reason="本次授权已到期。")
        elif g["phase"] in LIVE:
            if changed(self.wf, g):
                summary.update(phase="paused", reason="检出、分支、配置或岗位已变化。请用原检出核对。")
            elif not summary["running"] and g.get("runner"):
                call = last_pending(g)
                if call and not self.receipt(call).exists():
                    summary.update(phase="uncertain", reason="执行中断，原请求回执不明，不能重派。")
                else:
                    summary.update(phase="ready", reason="执行中断，可按原回执继续。")
        if unconfirmed and g["phase"] in (*LIVE, "met", "exhausted"):
            summary.update(phase="blocked", current=False, reason="原回执缺失或与记录不符，请按原请求核对。")
        return summary


def last_pending(g):
    turn = g["rounds"][-1] if g["rounds"] else {}
    calls = turn["calls"] if turn.get("state") == "working" else []
    if calls and "finished" not in calls[-1]:
        return calls[-1]
