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
PRIVATE = ("details", "chat", "terminal", "home", "agent", "resume", "reopened", "stamp")
CAUTION = "记录只供核对。先查原授权、版本、原件、在途执行者和回执，结果不明不重做。"


def parser():
    root = argparse.ArgumentParser(prog="wf work", description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest="cmd", required=True)

    def command(name, help_text):
        cmd = commands.add_parser(name, help=help_text, allow_abbrev=False)
        cmd.add_argument("--json", action="store_true")
        return cmd

    read = command("list", "查看未结工作和近七天交件")
    read.add_argument("--all", action="store_true", help="含更早的已交出记录")
    read.add_argument("--markdown", action="store_true", help="给新会话的一份交接文档，含原件位置和逐项经过")
    read.add_argument("--limit", type=int, help="限制摘要条数，优先列待核和未结项")
    show = command("show", "按完整编号查看交接单，例如 dev:filter")
    show.add_argument("id")
    begin = command("begin", "登记独立长任务，开发任务已有记录")
    begin.add_argument("key", help="唯一短名")
    begin.add_argument("--goal", required=True)
    begin.add_argument("--owner", required=True)
    begin.add_argument("--next", required=True)
    begin.add_argument("--evidence", default="")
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


def document(item, *, full=True):
    facts = [f"{item['kind']} · {item['title']} · {item['id']}", f"{item['status']} · {item['owner']} · {item['updated']}",
             "最近进展 · " + item["summary"], "下一步 · " + item["next"], *item["details"]]
    # Untrusted excerpts stay literal even when the handover is pasted into Markdown.
    captured = datetime.now().astimezone().isoformat(timespec="seconds")
    heading = f"# Hive 工作交接单\n\n生成于 {captured}。{CAUTION}\n\n" if full else ""
    return heading + "\n\n".join("    " + f for f in facts) + "\n"


def show(wf, args):
    rows, warnings = sources.collect(wf)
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
    rows = [r for r in rows if args.all or not r["closed"] or r["attention"] or
            time.time() - datetime.fromisoformat(r["updated"]).timestamp() <= sources.RECENT]
    total = len(rows)
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit 需要正整数")
        rows = rows[:args.limit]
        if total > len(rows):
            warnings.append(f"共 {total} 条，已列前 {len(rows)} 条。用 wf work list 查看其余记录。")
        if len(warnings) > 10:
            warnings = warnings[:10] + ["更多异常请查 wf work list。"]
    if args.json:
        if args.markdown:
            raise ValueError("--json 与 --markdown 请选择一种格式")
        summaries = [{k: v for k, v in r.items() if k not in PRIVATE} for r in rows]
        return dict(total=total, rows=summaries, warnings=warnings, coverage=LIMITS, captured=records.now())
    print("# Hive 工作进展\n\n" + LIMITS)
    if args.markdown:
        captured = datetime.now().astimezone().isoformat(timespec="seconds")
        print(f"\n截至 {captured}，列出 {len(rows)} 条。{CAUTION}转交前核对本机路径和共享范围。")
    for warning in warnings:
        print("\n    待核 · " + warning)
    for index, item in enumerate(rows, 1):
        if args.markdown:
            print(f"\n## 交接单 {index}\n")
            print(document(item, full=False), end="")
            continue
        print(f"\n    {item['id']} · {item['title']} · {item['status']} · {item['owner']} · {item['updated']}")
        print(f"    {item['summary']}\n    下一步 · {item['next']}")
    print("\n用 wf work show <完整编号> 查交接单。" if rows else
          "\n未能读全，请先核实。" if warnings else "\n暂无未结工作和近期交件。")


def execute(wf, args):
    if args.cmd in ("list", "show"):
        return show(wf, args)
    if args.cmd == "begin":
        return records.begin(wf, args.key, args.goal, args.owner, args.next, evidence=args.evidence)
    key = args.key.removeprefix("job:")
    if args.cmd == "reclaim":
        return records.note(wf.STATE, key, args.rev, "reclaimed", "本人已核实并接回", "由本人决定后续安排",
                            evidence=args.evidence, owner="本人", reconcile=True, seen=args.seen)
    return records.note(wf.STATE, key, args.rev, args.state, args.summary, args.next,
                        owner=args.owner, evidence=args.evidence, why=args.why, reconcile=args.reconcile)


def command(wf, argv):
    # Internal panel operations use the bundled engine in an isolated interpreter.
    panel = argv == ["_panel"]
    try:
        if panel:
            import work_dispatch
            result = work_dispatch.handle(wf, json.load(sys.stdin))
        else:
            args = parser().parse_args(argv or ["list"])
            result = execute(wf, args)
        if result is not None:
            if panel or args.json:
                print(json.dumps(dict(schema=records.SCHEMA, **result), ensure_ascii=False))
            else:
                print(f"已记 job:{result['key']} · 当前修订 {result['rev']}")
    except records.ERRORS as exc:
        if isinstance(exc, SystemExit) and isinstance(exc.code, int):
            raise
        if isinstance(exc, (ValueError, SystemExit)) and not isinstance(exc, (json.JSONDecodeError, UnicodeError)):
            raise SystemExit(str(exc)[:240]) from None
        raise SystemExit("无法核实本机工作记录。请检查原件和目录权限，勿重复派工。") from None
