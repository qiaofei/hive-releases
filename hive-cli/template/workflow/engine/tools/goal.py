"""wf goal · 本机一个项目同时跟进一个目标，独立于值守授权。"""
import argparse
import csv
import json
import os
import secrets
import subprocess
import sys

import goal_inputs
import goal_run
from goal_store import LIVE, Store, binding, changed, last_pending, mandate, now, process_start, set_phase, specialist


def parser():
    p = argparse.ArgumentParser(prog="wf goal", description="只读指定材料，交本机内部稿。用项目主模型起草、次模型独立复核。")
    commands = p.add_subparsers(dest="op", required=True)
    commands.add_parser("status", help="只看进度、结论和原请求号")
    start = commands.add_parser("start", help="提出目标，立即探索一次。指定观察时间后后台跟进")
    entry = start.add_mutually_exclusive_group(required=True)
    entry.add_argument("--text", help="目标原话")
    entry.add_argument("--stdin", action="store_true", help="从标准输入读 JSON 对象（text、criteria、note）")
    start.add_argument("--criteria", default="", help="效果判据、保护条件和保留决定")
    start.add_argument("--source", action="append", default=[], help="本项目内的材料文件或专用目录（仅一层），可多次指定")
    start.add_argument("--measure", default="", help="效果观测 JSON 文件，须与 --below 并用")
    start.add_argument("--below", type=int, help="达标要求严格低于这个百分数")
    start.add_argument("--responsibility", metavar="岗位ID", help="明确委托本项目专业岗位，只在新证据到达时重评。须指定判据、材料、期限和额度")
    start.add_argument("--max-rounds", type=int, help="最多 1 至 6 批，每批至多四次模型调用。普通目标默认 3 批")
    start.add_argument("--watch-minutes", type=int, default=0, help="在指定分钟内后台观察新证据，最多 1440 分钟")
    start.add_argument("--background", action="store_true", help="交给后台执行")
    start.add_argument("--after", help="只在上一目标仍为这个编号且已结束时开始。首次填 empty")
    for op, label in (("note", "从标准输入补充材料，不作为本人答复"), ("answer", "只记录指定问题的一次答复"),
                      ("pause", "暂停并停止本轮"),
                      ("close", "结束本次委托，保留历史"), ("resume", "恢复暂停的目标，沿用原额度"),
                      ("run", "检查新证据或从原回执恢复"), ("show", "只读某轮原件、完整交件和复核"),
                      ("plan", "导出已通过的本机版本草案，不立项或开工")):
        sub = commands.add_parser(op, help=label)
        sub.add_argument("--id", required=True, help="目标号")
        if op in ("note", "resume", "run"):
            sub.add_argument("--background", action="store_true")
        if op in ("note", "plan", "answer"):
            sub.add_argument("--revision", required=True, help="刚刚查看的结果修订号")
        if op == "answer":
            sub.add_argument("--question", required=True, help="待答问题号")
        if op == "show":
            sub.add_argument("--turn", type=int, required=True)
        if op == "plan":
            sub.add_argument("--markdown", action="store_true", help="直接输出草案原文，便于交给本机演练")
    return p


def clean(value, limit, required=False):
    if (not isinstance(value, str) or len(value) > limit or "\0" in value or required and not value.strip()):
        raise ValueError(f"请检查文字是否有效，最多 {limit} 字。")
    return value.strip()


def start(store, args):
    if args.responsibility is not None and args.max_rounds is None:
        raise ValueError("持续职责须用 --max-rounds 明确本次额度。")
    budget = args.max_rounds if args.max_rounds is not None else 3
    if not 1 <= budget <= 6 or not 0 <= args.watch_minutes <= 1440:
        raise ValueError("最多 1 至 6 轮，观察时间 0 至 1440 分钟。")
    if len(args.source) > 12 or bool(args.measure) != (args.below is not None) or (
            args.measure and not 1 <= args.below <= 100):
        raise ValueError("最多指定 12 处材料。效果观测文件需同时指定 1 到 100 的严格百分比上限。")
    data = args.data if args.stdin else dict(text=args.text, criteria=args.criteria)
    if not isinstance(data, dict) or set(data) - {"text", "criteria", "note"}:
        raise ValueError("只接受目标、判据和补充材料。")
    note = clean(data.get("note", ""), 12000)
    created = now()
    g = dict(schema=1, id=secrets.token_hex(10), binding=binding(store.wf), created=created, events=[],
             text=clean(data.get("text"), 2000, True), criteria=clean(data.get("criteria", ""), 4000),
             sources=args.source, notes=[note] if note else [], measure=args.measure, below=args.below,
             watch=bool(args.watch_minutes), until=created + (args.watch_minutes or 1440) * 60,
             budget=budget, rounds=[], questions=[], retired=0)
    if args.responsibility is not None:
        if not g["watch"] or not g["criteria"] or not (g["sources"] or g["measure"]):
            raise ValueError("持续职责须明确判据和边界、观察期限及指定的材料或观测文件。")
        g.update(schema=2, responsibility=specialist(store.wf, args.responsibility), runtime_id=store.wf.RUNTIME_ID)
        g["mandate"] = mandate(g)
    goal_inputs.collect(store.wf.ROOT, g)
    set_phase(g, "ready", "已记下目标和本次范围。")
    return g


def change(store, g, args):
    if args.op == "start":
        if g and g["phase"] != "closed":
            raise ValueError("已有目标，请先查看或结束它。")
        previous = store.previous(g)
        if args.after is not None and args.after != previous:
            raise ValueError("上次查看后目标已更换，请刷新核对。")
        new = start(store, args)
        if g:
            store.archive(g)
        g.clear()
        g.update(new)
        return True
    if not store.local(g):
        raise ValueError("请回发起目标的检出。")
    if args.op in ("pause", "close"):
        if args.op == "close" or g["phase"] in (*LIVE, "paused", "uncertain"):
            g.pop("runner", None)
            if args.op == "close":
                set_phase(g, "closed", "本人已结束目标。")
                # 关闭后无法再接续。保留完整历史，让回退到旧版的项目也能归档并另开普通目标。
                g["schema"] = 1
            else:
                set_phase(g, "paused", "本人已暂停。恢复后只跟进新证据。")
        return False
    if now() >= g["until"] or changed(store.wf, g):
        raise ValueError("本次授权已过期或检出、分支、配置、岗位已变化。请核对原目标。")
    if args.op == "answer":
        current = store.public(g)
        question = next((q for q in current["pending"] if q["id"] == args.question), None)
        if question and question.get("unverified"):
            raise ValueError("原问题回执缺失或不符，不能用其他轮次代答。")
        if not question or args.revision != current["revision"] or not current["current"]:
            raise ValueError("问题已答复或原件已更新，请重读后再回答。")
        if g["phase"] not in ("waiting", "exhausted", "met", "stopped"):
            raise ValueError("请先等本轮核对完成。")
        question.update(answer=args.note, answered=now())
        return False  # 本次原话随问题存档，不送入下一班，也不当成行动许可
    if args.op == "resume" and g["phase"] == "paused":
        set_phase(g, "ready", "沿用原目标和剩余额度。")
    elif args.op == "run" and g["phase"] == "uncertain":
        call = last_pending(g)
        if not call or not store.receipt(call).exists():
            raise ValueError("原回执仍不明确，不能重派。")
        set_phase(g, "ready", "查到原回执，继续核对。")
    elif g["phase"] not in LIVE:
        raise ValueError("当前目标已停止或暂停，请查看进度。")
    if args.op == "note":
        note = args.note
        if note in g["notes"]:
            return False
        if store.public(g)["revision"] != args.revision:
            raise ValueError("目标结果已更新，请重读后再补充。")
        if len(g["notes"]) >= 12 or sum(map(len, g["notes"])) + len(note) > 24000:
            raise ValueError("最多补充 12 次，总计 24000 字。")
        g["notes"].append(note)
        set_phase(g, "ready", "已收到补充，将用新材料核对。")
    return not store.busy(g)


def launch(store, g, args):
    token = secrets.token_hex(16)
    worker = args.background or g["watch"]
    pid = os.getpid()
    if worker:
        cmd = [sys.executable, "-I", str(store.wf.HERE / "wf"), "goal", "_watch", g["id"], token]
        pid = subprocess.Popen(cmd, cwd=store.wf.ROOT, start_new_session=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid
    start = process_start(pid)
    if not start:
        raise ValueError("无法核实执行进程，请查看目标状态。")
    g["runner"] = dict(pid=pid, start=start, token=token)
    return "" if worker else token


def display(store):
    g = store.read()
    result = store.public(g)
    if "history" in result and g["rounds"]:
        import goal_plan
        trials = goal_plan.trials(store, g, result)
        if trials:
            result["trials"] = trials
    return result


def execute(store, argv):
    if len(argv) == 3 and argv[0] == "_watch":
        goal_run.run(store, *argv[1:])
        return
    args = parser().parse_args(argv)
    if args.op == "status":
        return display(store)
    if args.op == "plan":
        import goal_plan
        g = store.read()
        if g.get("id") != args.id or not store.local(g):
            raise ValueError("目标已更换，请重新查看。")
        return goal_plan.render(store.wf, g, args.revision)
    if args.op == "show":
        g = store.read()
        if g.get("id") != args.id or not store.local(g) or not 1 <= args.turn <= len(g["rounds"]):
            raise ValueError("请核对目标号和轮次。")
        return store.history(g["rounds"][args.turn - 1])
    if args.op == "start" and args.stdin:
        args.data = json.loads(sys.stdin.read(64000))
    if args.op in ("answer", "note"):
        args.note = clean(sys.stdin.read(12001), 12000, True)
    token = ""
    with store.update(getattr(args, "id", None)) as g:
        if change(store, g, args):
            token = launch(store, g, args)
    if token:
        goal_run.run(store, g["id"], token)
    return display(store)


def command(wf, argv):
    if os.environ.get("WF_TASK"):
        raise SystemExit("任务副本不能查看或改变项目目标。")
    try:
        result = execute(Store(wf), argv or ["--help"])
        if isinstance(result, str) and argv[0] == "plan" and "--markdown" in argv:
            sys.stdout.write(result)
        elif result is not None:
            print(json.dumps(result, ensure_ascii=False))
    except (OSError, csv.Error, UnicodeError, json.JSONDecodeError):
        raise SystemExit("请核对目标材料及本机记录是否存在、可读且格式正确。") from None
    except ValueError as e:
        raise SystemExit(str(e)) from None
