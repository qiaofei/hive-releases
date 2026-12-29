"""Bounded L3 branch of the existing wf supervisor. No queue, daemon or auto-resume."""
import json
import os
import time

import autonomy
import commission_ai as ai
import commission_gate as gate
import commission_source as source
import commission_view
import night_level
import task_docs
import work_process
import work_records as records

OWNERS = dict(plan="产品经理", develop="开发", review="独立审查", accept="产品验收")
STEPS = dict(plan="核实原需求并选做法", develop="实现本机候选", review="独立复核改动",
             accept="对照原需求和实测证据验收")


def checked(wf, name, st, job):
    if not job or job["events"][-1]["rev"] != st["work"]["rev"] or job["events"][-1]["phase"] != "doing":
        raise ValueError("原委托已变、被接回或待核。")
    commission_view.inspect(name, job, st)


def evidence(folder, st):
    for item in st["calls"] + st["checks"]:
        if "digest" in item:
            raw = records.read(folder / item["log"])
            if autonomy.digest(raw) != item["digest"]:
                raise ValueError("原回执缺失或已变，不能继续。")


def save_event(wf, name, st, job, phase, summary, step, owner, proof):
    rev = records.next_rev(st["work"]["rev"])
    event = records.event(rev, phase, owner, summary, step, proof)
    job["events"] = [*job["events"], event][-records.MAX_HISTORY:]
    st["work"]["rev"] = rev
    wf.save(name, st)
    records.save(wf.STATE, job)
    wf.log(name, f"{owner} · {summary} · {step}")


class Run:
    def __init__(self, wf, name, st):
        self.wf, self.name, self.st = wf, name, st
        self.contract = st["commission"]
        self.key = st["work"]["key"]
        self.folder = wf.STATE / name
        self.disk = json.loads(json.dumps(st))
        self.last = 0

    def read(self):
        if (self.folder / "stop").exists() or time.time() >= self.st["deadline"]:
            raise ValueError("已叫停或用时达到上限。")
        if self.wf.load(self.name) != self.disk or self.st["sup"] != os.getpid():
            raise ValueError("原开发记录已变。")
        job = records.load(self.wf.STATE, self.key)
        checked(self.wf, self.name, self.st, job)
        source.clear(self.wf, self.name, self.st)
        evidence(self.folder, self.st)
        return job

    def active(self, *, online=False):
        self.read()
        if night_level.load(self.wf.STATE).get("project", {}).get("revision") != self.contract["policy"]:
            raise ValueError("项目授权已改变。")
        if online or time.monotonic() - self.last > 2:
            source.recheck(self.wf, self.contract, online=online)
            self.last = time.monotonic()
            self.read()
        return True

    def event(self, owner, summary, step, proof="", *, head=None, demo=None):
        wf, st = self.wf, self.st
        if head:
            self.active(online=True)
        with wf.lock("start"), wf.lock("nightwatch"), records.locked(wf.STATE, self.key):
            source.recheck(wf, self.contract)
            job = self.read()
            if head:
                st["work_candidate"] = gate.publish(wf, self.contract, head, self.folder, demo)
                self.read()
                source.recheck(wf, self.contract)
                proof = st["work_candidate"]["ref"] + " · " + head
                st.update(phase="need_human", sup=None, said=summary + " " + proof)
            save_event(wf, self.name, st, job, "delivered" if head else "doing", summary, step, owner, proof)
            self.disk = json.loads(json.dumps(st))

    def keep(self, log, raw, rc, head, preview):
        item = dict(log=log, digest=autonomy.digest(raw), exit=rc, head=head)
        if preview:
            item["preview"] = preview
        self.st["checks"].append(item)
        self.event("独立测试", "完成检查 · " + log, "核对本候选实测结果", log + " · " + head)

    def call(self, role, data):
        calls = self.st["calls"]
        if len(calls) >= 7 or any("digest" not in c for c in calls):
            raise ValueError("调用预算已用完或仍有在途请求。")
        seq = len(calls) + 1
        request = dict(role=role, log=f"{seq}-{role}.json", input=autonomy.digest(data), at=records.now())
        calls.append(request)
        self.st["phase"] = "running"
        self.event(OWNERS[role], "已登记第 " + str(seq) + " 次调用", STEPS[role], request["input"])
        self.active(online=True)
        reply, usage = ai.call(self.wf.CFG, role, data, self.active, self.st["deadline"] - time.time(),
                               lambda pid: work_process.remember_shell(self.folder, pid))
        raw = json.dumps(dict(input=request["input"], reply=reply, usage=usage), ensure_ascii=False)
        with records.regular(self.folder / request["log"]).open("x", encoding="utf-8") as out:
            out.write(raw)
        request.update(digest=autonomy.digest(raw), usage=usage, decision=reply["decision"])
        self.active(online=True)
        summary = " ".join(reply["summary"].split())[:250]
        self.event(OWNERS[role], summary, "助理按原委托核对回执", request["log"])
        if reply["decision"] == "wait":
            raise ValueError("需核实原范围或缺口。" + summary)
        return reply

    def execute(self):
        wf, st, contract = self.wf, self.st, self.contract
        cfg, base = contract["profile"], contract["base"]
        self.active(online=True)
        if st["calls"] or st["checks"] or st["phase"] != "starting":
            raise ValueError("已有在途工作，拒绝重派。")
        original = source.contents(wf, base, cfg["files"])
        context = source.contents(wf, base, cfg["context"])
        common = dict(original=contract["source"]["brief"], context=context, base=base)
        plan = self.call("plan", dict(**common, files=original))
        files, feedback = original, ""
        for attempt in (1, 2):
            self.st["attempt"] = attempt
            patch = self.call("develop", dict(**common, files=files, plan=plan, feedback=feedback))
            files = ai.apply(files, patch["edits"])
            self.active(online=True)
            head, diff = gate.candidate(wf, self.name, base, original, files)
            st["tested_head"] = head
            review = self.call("review", dict(**common, files=files, head=head, diff=diff))
            if review["decision"] == "revise":
                feedback = review["summary"]
            else:
                st["phase"] = "gating"
                self.event("独立测试", "代码复核通过", "隔离运行项目完成门和原判据", head)
                tests, demo = gate.check(wf, self.name, contract, head, attempt, self.active, self.keep)
                if tests["accept"]["decision"] == "revise":
                    feedback = tests["accept"]["summary"]
                else:
                    acceptance = self.call("accept", dict(**common, files=files, head=head, diff=diff, tests=tests))
                    if acceptance["decision"] == "pass":
                        self.event("助理", "原判据通过，已交本地候选。未推送、合并或发布。",
                                   "核对候选和实测，真人签收另计。", head=head, demo=demo)
                        return
                    feedback = acceptance["summary"]
            if not cfg["rework"]:
                raise ValueError("项目不允许返工，已保留退回依据。" + feedback)
            if attempt == 2:
                raise ValueError("同范围返工一次仍未通过。" + feedback)
            self.event("助理", "原范围返工一次 · " + " ".join(feedback.split())[:230],
                       "按相同判据重新开发、审查和验收", head)


def halt(wf, name, st, reason):
    """A late reply cannot overwrite a human's decision. Keep pending calls unresolved."""
    key = st["work"]["key"]
    st.pop("work_candidate", None)
    st.update(sup=None, phase="stopped" if (wf.STATE / name / "stop").exists() else "stuck",
              said="暂未交付。" + " ".join(str(reason).split())[:215] + f" 查 job:{key}，勿重派。")
    with records.locked(wf.STATE, key):
        try:
            job = records.load(wf.STATE, key)
            checked(wf, name, st, job)
        except records.ERRORS:
            wf.save(name, st)
            return
        uncertain = any("digest" not in c for c in st["calls"])
        save_event(wf, name, st, job, "uncertain" if uncertain else "blocked", st["said"],
                   "核实原委托与回执，保留已有成果。", "助理", f"开发记录 {name}")


def supervise(wf, name, st):
    run = Run(wf, name, st)
    try:
        run.execute()
    except (Exception, SystemExit) as exc:
        with wf.lock("start"):
            saved = wf.load(name)
            if saved.get("sup") == os.getpid() and saved == run.disk:
                halt(wf, name, saved, exc)
            else:
                wf.log(name, "原任务有变化，未覆盖原件。")
    finally:
        wf.sweep(name)


def stop(wf, name, st):
    if st["phase"] in wf.ENDED:
        raise SystemExit("工作已结束，请查原委托。")
    task_docs.replace_bytes(wf.STATE / name / "stop", records.now().encode())
    if not work_process.checked(name, st):
        wf.sweep(name)
        halt(wf, name, st, "原进程不在，先核实在途结果。")
    print("已记录叫停。原委托将停止并保留已有结果，用 wf work list 核对。")
