"""Book an ordinary confirmed requirement once and give it to wf's supervisor."""
import argparse
import json
import subprocess
import sys
import time

import autonomy
import commission_source as source
import night_level
import work_process
import work_records as records


def registry(wf, original, name=None):
    """A missing desk file is not proof of non-execution. Check the reverse edge."""
    # The workbench loads only wf's pre-configuration section. It deliberately
    # does not initialise the project runtime just to inspect native bookings.
    for path in wf.STATE.glob("*/state.json"):
        if not records.NAME.fullmatch(path.parent.name):
            continue
        task = path.parent.name
        data = json.loads(records.read(path))
        if "commission" in data:
            old = data["commission"]["source"]
            if original["key"] == old["key"] or original["row"] == old["row"]:
                raise ValueError(f"原单已有开发记录 {task}，请查交接单，不能重派。")
    if name:
        for path in (wf.STATE / ".work").glob("desk-*.json"):
            if records.load(wf.STATE, path.stem).get("commission", {}).get("task") == name:
                raise ValueError("已有委托占用此任务名，请核对原件。")
    for key in (original["key"], original["row"]):
        if wf.git("show-ref", "--verify", "--hash", "refs/hive-work/" + key, check=False):
            raise ValueError("已留过候选，请查原提交，不能重开。")


def booking(wf, contract, desk):
    item = contract["source"]
    job = records.Desk(wf.STATE).claim(item["key"], item["row"])
    if desk:
        if (not job or job["key"] != item["key"] or job.get("row_key") != item["row"]
                or job["action"] != "develop" or job.get("commission") or job["home"] != str(wf.ROOT)
                or job["branch"] != contract["branch"] or job["receipt"].get("status") != "sent"
                or job["events"][-1]["phase"] != "doing"
                or (job["key"], job["events"][-1]["rev"]) != desk
                or job["version"] != item.get("fingerprint") or job.get("project") != contract["policy"]
                or job.get("number") != item["ref"] or job.get("record") != item["rid"]):
            raise ValueError("原委托、接手回执、授权或修订不符。")
    elif job:
        raise ValueError(f"已有委托 job:{job['key']}，请查原进度，勿重复交办。")
    return job


def assess(wf, contract, desk=None, *, readonly=False, entry="cli"):
    original = contract["source"]
    source.local_check(wf, original, contract["watch"], full=True)
    booking(wf, contract, desk)
    registry(wf, original)
    decision = autonomy.options(dict(entry=entry, level=contract["level"], kind="confirmed",
                                     readonly=readonly, enrolled=True))
    out = dict(**decision, request=original["ref"], key=original["key"], level=contract["level"],
               original=original["brief"], source=original["rid"],
               base=contract["base"], files=contract["profile"]["files"],
               minutes=contract["profile"]["minutes"], max_rework=contract["profile"]["rework"],
               endpoint="local-candidate")
    if decision["run"]:
        out["check"] = autonomy.digest([contract, desk])
        if entry != "watch":
            name = "deliver-" + original["key"].removeprefix("desk-")
            out["start"] = ["workflow/engine/wf", "start", name, "--request", original["ref"],
                            "--check", out["check"], "--json"]
            if desk:
                out["start"].extend(["--job", "job:" + desk[0], "--rev", desk[1]])
    return out


def attach(wf, contract, task, desk):
    """Only called with start.lock then nightwatch.lock. Never hold these across external I/O."""
    item = contract["source"]
    key = item["key"]
    link = dict(task=task, hash=autonomy.digest(contract), ref=item["ref"], base=contract["base"])
    if not desk:
        return records.begin(wf, key, "交付 · " + item["ref"], "助理", "产品经理核对原意并选做法",
                             action="develop", source=item["ref"], version=item["version"],
                             row_key=item["row"], evidence="原件 " + item["rid"], commission=link)
    with records.locked(wf.STATE, key):
        data = booking(wf, contract, desk)
        rev = records.next_rev(desk[1])
        data["commission"] = link
        data["events"] = [*data["events"], records.event(rev, "doing", "助理", "已接续原单",
                          "产品经理核对原意并选做法", item["ref"])][-records.MAX_HISTORY:]
        records.save(wf.STATE, data)
    return dict(key=key, rev=rev)


def launch(wf, name, contract, check, desk=None, *, entry="cli"):
    records.label(name)
    source.recheck(wf, contract, online=True)
    with wf.lock("start"), wf.lock("nightwatch"):
        source.recheck(wf, contract)
        decision = assess(wf, contract, desk, entry=entry)
        if not decision["run"] or not check or decision["check"] != check:
            raise ValueError("授权、原单或版本不符，重新核对本次可做事项。")
        if (wf.STATE / name).exists() or (wf.SHARED / name).exists():
            raise ValueError("任务名已用，请先查原委托。")
        registry(wf, contract["source"], name)
        if any(work_process.occupied(task, wf.load(task)) for task in wf.tasks()):
            raise ValueError("本机已有执行中的开发，试点只用一个执行端。")
        source.clear(wf, name, dict(into=contract["branch"]))
        claim = attach(wf, contract, name, desk)
        now = time.time()
        st = dict(phase="starting", seq=now, home=contract["owner"], branch="", into=contract["branch"],
                  base=contract["base"], commission=contract, work=claim, calls=[], checks=[],
                  deadline=now + contract["profile"]["minutes"] * 60, sup=None)
        if wf.RUNTIME_ID:
            st["runtime_id"] = wf.RUNTIME_ID
        wf.save(name, st)
        # The existing _run supervisor waits on start.lock until the pid is durable.
        with open(wf.STATE / name / "wf.log", "x") as log:
            proc = subprocess.Popen([sys.executable, *(["-IB"] if wf.RUNTIME_ID else []), wf.__file__, "_run", name, ""], cwd=wf.ROOT, stdout=log,
                                    stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        wf.save(name, {**st, "sup": proc.pid, "sup_start": work_process.started(proc.pid)})
    return dict(job="job:" + claim["key"], task=name, phase="starting", endpoint="local-candidate")


def night(wf, args, shift):
    if args.request or args.repro:
        raise ValueError("试点仅接已确认原单，不能代接其他委托。")
    watch = dict(shift=shift["shift"], rev=args.rev)
    contract = source.current(wf, args.key, watch=watch)
    choice = assess(wf, contract, entry="watch")
    if not choice["run"]:
        raise ValueError(choice["reason"])
    return launch(wf, args.task, contract, choice["check"], entry="watch")


def command(wf, argv, *, preview):
    parser = argparse.ArgumentParser(prog="wf work options" if preview else "wf start", allow_abbrev=False)
    if preview:
        parser.add_argument("request", nargs="?")
        parser.add_argument("--readonly", action="store_true")
        parser.add_argument("--chat", action="store_true", help="助理或直达岗位只读核对")
    else:
        parser.add_argument("name")
        parser.add_argument("--request", required=True)
        parser.add_argument("--check", required=True)
    parser.add_argument("--job")
    parser.add_argument("--rev")
    parser.add_argument("--json", action="store_true")
    a = parser.parse_args(argv)
    try:
        if bool(a.job) != bool(a.rev) or (a.job and not a.request):
            raise ValueError("工作台委托需要同时核实交接编号和修订。")
        desk = (records.label(a.job.removeprefix("job:")), a.rev) if a.job else None
        if preview and not a.request:
            setting = night_level.load(wf.STATE)
            if setting.get("broken"):
                raise ValueError("本机等级原件不全，先核对。")
            out = dict(level=setting["level"], project=bool(setting.get("project")), run=False,
                       reason="沿用原项目约定。旧值守等级不自动授权。")
            if setting.get("project"):
                autonomy.enrolled(wf, setting)
                local = {"local:" + k: v for k, v in wf.CFG["autonomy"].get("local", {}).items()}
                out.update(reason="按本档核实已确认需求，只交本机候选。", local=list(local), sources=local)
        else:
            contract = source.current(wf, a.request)
            entry = "desk" if desk else "chat" if preview and a.chat else "cli"
            if preview:
                out = assess(wf, contract, desk, readonly=a.readonly, entry=entry)
            else:
                out = launch(wf, a.name, contract, a.check, desk, entry=entry)
        print(json.dumps(out, ensure_ascii=False, indent=None if a.json else 2))
    except (*records.ERRORS, subprocess.SubprocessError) as error:
        raise SystemExit("未发起新动作或回执待核，请查原委托。" + str(error)[:240]) from None


def guard(wf, args, ticket):
    """A raw or batch start cannot strip an enrolled task of its delivery limits."""
    setting = night_level.load(wf.STATE)
    if not setting.get("project") and not setting.get("project_lost"):
        return
    if ticket and ticket["key"].startswith("bug:") and ticket.get("repro") and not setting.get("project_lost"):
        return  # Existing narrow bug and one-item permissions retain their own checks.
    if args:
        name = records.label(args[0])
        st = wf.load(name)
        if st and not st.get("commission") and (st.get("night") or st.get("goal_local")):
            return  # Existing tickets are still subject to their original gates.
    raise SystemExit("项目交付试点不能直接或批量起普通开发。先用 wf work options 核原单，按核实范围交本地候选。")


def check_exit(wf):
    """Returning to legacy delivery is explicit. Never restart or erase a booking."""
    for path in (wf.STATE / ".work").glob("desk-*.json"):
        job = records.load(wf.STATE, path.stem)
        if (job.get("commission") or job.get("project")) and job["events"][-1]["phase"] not in records.CLOSED:
            raise ValueError("尚有未结束的项目委托，请先收权、核实原件并接回。")
    for name in wf.tasks():
        st = wf.load(name)
        if "commission" in st and (st["phase"] not in wf.ENDED or work_process.occupied(name, st)):
            raise ValueError("仍有在途委托，请先叫停并核实结果。")
