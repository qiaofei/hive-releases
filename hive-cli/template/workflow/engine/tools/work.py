"""只读查看同仓的工作与交接单。另可为跨会话的委托登记进展。"""
import argparse
import json
from datetime import datetime
import sys
import time
import tomllib

import work_records as records
import work_sources as sources

LIMITS = "仅本机同仓。未自动纳入自由会话、独立圆桌、旧测试轮次、同步迁移及其他机器。"
PRIVATE = ("details", "chat", "terminal", "home", "agent", "resume", "reopened", "stamp", "evidence", "ask", "stage", "ticket")
CAUTION = "记录只供核对。先查原授权、版本、原件、在途执行者和回执，结果不明不重做。"


def parser():
    root = argparse.ArgumentParser(prog="wf work", description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest="cmd", required=True)

    def command(name, help_text):
        cmd = commands.add_parser(name, help=help_text, allow_abbrev=False)
        cmd.add_argument("--json", action="store_true")
        return cmd

    command("options", "按原件和项目等级核对可做事项。只读，不发起开发")
    read = command("list", "查看未结工作和近七天交件")
    read.add_argument("--all", action="store_true", help="含更早的已交出记录")
    read.add_argument("--markdown", action="store_true", help="给新会话的一份交接文档，含原件位置和逐项经过")
    read.add_argument("--limit", type=int, help="限制摘要条数，优先列待核和未结项")
    read.add_argument("--desk", action="store_true", help=argparse.SUPPRESS)  # Adds what only the workbench needs.
    show = command("show", "按完整编号查看交接单，例如 dev:filter")
    show.add_argument("id")
    draft = command("create", "创建可在工作台继续的 Work 草稿，不启动岗位")
    draft.add_argument("--goal", required=True)
    draft.add_argument("--material", action="append", default=[], help="材料或原件位置，可重复")
    draft.add_argument("--done-when", default="", help="交付条件")
    draft.add_argument("--level", type=int, choices=(1, 2, 3))
    draft.add_argument("--record", help="接入既有执行记录，例如 dev:filter，只核对同一轮回执")
    flow = command("flow", "本轮 Orca 会话接手 Work 或登记进度，交件由工作台按原请求收取")
    flow.add_argument("verb", choices=("accept", "progress"))
    flow.add_argument("id")
    flow.add_argument("--request", required=True)
    flow.add_argument("--note", default="")
    begin = command("begin", "兼容已有执行器，登记 job 回执。新交办请用 create")
    begin.add_argument("key", help="唯一短名")
    begin.add_argument("--goal", required=True)
    begin.add_argument("--owner", required=True)
    begin.add_argument("--next", required=True)
    begin.add_argument("--evidence", default="")
    stage = commands.add_parser("stage", help="按已确认的原委托启动分工试点，只交本机候选", allow_abbrev=False)
    stage.add_argument("key", help="原委托 job:编号")
    stage.add_argument("--rev", required=True)
    stage.add_argument("--task", required=True, help="队列中明确标注原委托号的开发任务")
    stage.add_argument("--evidence", required=True, help="原型、验收场景和本次执行授权的依据")
    stage.add_argument("--part", nargs=2, action="append", metavar=("实例", "文件"), help="同一实例可重复列文件")
    stage.add_argument("--lead", choices=["tech-lead"], help="按需请技术负责人协调依赖，仍由原 planner 调度")
    repair = stage.add_mutually_exclusive_group()
    repair.add_argument("--repair", action="store_true", help="按核实的失败回执明确授权修复一次")
    repair.add_argument("--auto-repair", action="store_true", help="预先授权一次按独立实测原件定位到单个实例的修复")
    note = command("note", "留进展或结果，不会执行、签收或重开任务")
    note.add_argument("key")
    note.add_argument("--rev", required=True, help="交接单里的当前修订")
    note.add_argument("--state", choices=sorted(records.PHASES.keys() - {"dispatch", "refused", "reclaimed"}),
                      required=True)
    note.add_argument("--summary", required=True)
    note.add_argument("--next", required=True)
    note.add_argument("--owner", default="")
    note.add_argument("--evidence", default="")
    note.add_argument("--why", default="")
    note.add_argument("--reconcile", action="store_true", help="已核原件，附上回执或在途结果的核对依据")
    take = command("reclaim", "本人核实执行者已停和结果后，接回本地委托。不停止进程、不重派")
    take.add_argument("key")
    take.add_argument("--rev", required=True)
    take.add_argument("--evidence", required=True)
    take.add_argument("--confirmed-stopped", action="store_true", required=True)
    take.add_argument("--seen", help=argparse.SUPPRESS)
    return root


def progress(item):
    parts = [item["status"]]
    if item.get("responsible"):
        parts.append("负责交回 " + item["responsible"])
    if item.get("handler"):
        parts.append("当前经办 " + item["handler"])
    if not item["id"].startswith("job:") and item.get("owner") != item.get("responsible"):
        parts.append(item["owner"])
    return " · ".join([*parts, item["updated"]])


def document(item, *, full=True):
    facts = [f"{item['kind']} · {item['title']} · {item['id']}", progress(item),
             "最近进展 · " + item["summary"], *(["下一步 · " + item["next"]] if item["next"] else []), *item["details"]]
    # Untrusted excerpts stay literal even when the handover is pasted into Markdown.
    captured = datetime.now().astimezone().isoformat(timespec="seconds")
    heading = f"# Hive 工作交接单\n\n生成于 {captured}。{CAUTION}\n\n" if full else ""
    return heading + "\n\n".join("    " + f.replace("\n", "\n    ") for f in facts) + "\n"


def show(wf, args):
    key = getattr(args, "id", "")
    rows, warnings = sources.collect(wf, with_duty=key.startswith("night:"), cycles={key: ""})
    try:
        import work_flow
        rows.extend(work_flow.rows(wf, getattr(args, "id", None)))
        rows.sort(key=lambda r: (not r["attention"], r["closed"], -datetime.fromisoformat(r["updated"]).timestamp(), r["id"]))
    except records.ERRORS as exc:
        if args.cmd == "show" and args.id.startswith("W-"):
            raise
        warnings.append("Work 库未能读全，请先核对本机记录。 " + str(exc)[:120])
    for path in (wf.ROOT / wf.CONF, wf.MAIN / wf.LOCAL):
        try:
            if path.exists():
                tomllib.loads(records.read(path))
        except records.ERRORS:
            warnings.append(f"{path.name} 无法解析。已保留本机记录，开工前请核实配置。")
    if args.cmd == "show":
        item = next((v for v in rows if v["id"] == args.id), None)
        if not item:
            raise ValueError("未找到可读的工作记录，请用 wf work list --all 核对编号和告警。")
        if args.json:
            return dict(item=item, document=document(item), warnings=warnings)
        print(document(item), end="")
        for warning in warnings:
            print("\n    待核 · " + warning)
        return
    rows = [r for r in rows if "stageJob" not in r]
    if not args.desk:
        import work_links
        rows = work_links.group(rows)
    rows = [r for r in rows if args.all or not r["closed"] or r["attention"] or
            args.desk and r.get("phase") == "dropped" or
            time.time() - datetime.fromisoformat(r["updated"]).timestamp() <= sources.RECENT]
    total = len(rows)
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit 需要正整数")
        # 进行中保留唯一的观察控制入口，即使前面堆满了待核工作。
        if args.desk:
            for r in rows[args.limit:]:
                if r["id"].startswith("goal:") and not r["closed"]:
                    rows.insert(args.limit - 1, r)
                    break
        rows = rows[:args.limit]
        if total > len(rows):
            warnings.append(f"共 {total} 条，已列前 {len(rows)} 条。用 wf work list 查看其余记录。")
        if len(warnings) > 10:
            warnings = warnings[:10] + ["更多异常请查 wf work list。"]
    if args.json:
        if args.markdown:
            raise ValueError("--json 与 --markdown 请选择一种格式")
        summaries = [{k: v for k, v in r.items() if k not in PRIVATE or args.desk and k in ("chat", "ask")} for r in rows]
        return dict(total=total, rows=summaries, warnings=warnings, coverage=LIMITS, captured=records.now())
    print("# Hive 工作进展\n\n" + LIMITS)
    if args.markdown:
        captured = datetime.now().astimezone().isoformat(timespec="seconds")
        print(f"\n截至 {captured}，列出 {len(rows)} 条。{CAUTION}转交前核对本机路径和共享范围。")
    for warning in warnings:
        print("\n    待核 · " + warning)
    for index, item in enumerate(rows, 1):
        if args.markdown:
            if item.get("flow"):
                item, = work_flow.rows(wf, item["id"])
            print(f"\n## 交接单 {index}\n")
            print(document(item, full=False), end="")
            continue
        print(f"\n    {item['id']} · {item['title']} · {progress(item)}")
        print(f"    {item['summary']}" + (f"\n    下一步 · {item['next']}" if item["next"] else ""))
    print("\n用 wf work show <完整编号> 查交接单。" if rows else
          "\n未能读全，请先核实。" if warnings else "\n暂无未结工作和近期交件。")


def execute(wf, args):
    if args.cmd in ("list", "show"):
        return show(wf, args)
    if args.cmd == "create":
        import work_flow
        spec = dict(goal=args.goal, materials=args.material, doneWhen=args.done_when, draft=True)
        if args.level is not None:
            spec["level"] = args.level
        if args.record:
            spec["steps"] = [dict(kind="record", record=args.record)]
        value = work_flow.operate(wf, dict(op="create", client=work_flow.token(), spec=spec, roles=["assistant"]),
                                  source={"cliDraft": True})
        return dict(item=value["item"])
    if args.cmd == "flow":
        import work_flow
        return work_flow.cli(wf, args)
    if args.cmd == "begin":
        return records.begin(wf, args.key, args.goal, args.owner, args.next, evidence=args.evidence)
    key = args.key.removeprefix("job:")
    if args.cmd == "stage":
        records.label(key)
        records.label(args.task)
        with wf.lock("start"):
            wf.start([args.task], division=args)
        return
    if args.cmd == "reclaim":
        return records.note(wf.STATE, key, args.rev, "reclaimed", "本人已核实并接回", "由本人决定后续安排",
                            evidence=args.evidence, owner="本人", reconcile=True, seen=args.seen, wf=wf)
    return records.note(wf.STATE, key, args.rev, args.state, args.summary, args.next,
                        owner=args.owner, evidence=args.evidence, why=args.why, reconcile=args.reconcile, wf=wf)


def before_config(wf, argv):
    """Ordinary work records remain available offline even if project setup broke."""
    if argv[:1] == ["stage"]:
        if wf.ROOT.parent == wf.WT.resolve():
            raise SystemExit("请回到发起检出安排分工。")
        return {}  # A launch needs the full project configuration and all normal start guards.
    pending = command(wf, argv)
    if pending is None:
        raise SystemExit()
    return pending


def command(wf, argv, pending=None):
    # Internal panel operations use the bundled engine in an isolated interpreter.
    panel = argv in (["_panel"], ["_flow"])
    try:
        if argv == ["_flow"]:
            import work_flow
            import work_tools
            data = json.load(sys.stdin)
            result = (work_tools.run(wf, data) if data["op"] in work_tools.OPERATIONS
                      else work_flow.operate(wf, data))
        elif panel:
            import work_dispatch
            if pending is None:
                data = json.load(sys.stdin)
                if work_dispatch.needs_project(wf, data):
                    return data
                result = work_dispatch.handle(wf, data)
            else:
                result = work_dispatch.handle(wf, pending, project=True)
        else:
            args = parser().parse_args(argv or ["list"])
            result = execute(wf, args)
        if result is not None:
            if panel or args.json or args.cmd == "flow":
                print(json.dumps(dict(schema=records.SCHEMA, **result), ensure_ascii=False))
            elif args.cmd == "create":
                print(f"已存草稿 {result['item']['id']} · 回原工作区在「最近讨论与草稿 → 草稿」核对后交办。")
            else:
                print(f"已记 job:{result['key']} · 当前修订 {result['rev']}")
    except records.ERRORS as exc:
        if isinstance(exc, SystemExit) and isinstance(exc.code, int):
            raise
        if isinstance(exc, (ValueError, SystemExit)) and not isinstance(exc, (json.JSONDecodeError, UnicodeError)):
            raise SystemExit(str(exc)[:240]) from None
        raise SystemExit("无法核实本机工作记录。请检查原件和目录权限，勿重复派工。") from None
