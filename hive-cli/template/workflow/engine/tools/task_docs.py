"""Repository-local task ledger and delivery snapshots."""
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
import re
import sys
from urllib.parse import quote

ROW = re.compile(r"\s*[-*]\s+`?([a-z0-9]+(?:-[a-z0-9]+)*)`?(?=\s|·|$)(.*)")
CUT = re.compile(r"\s*·\s*状态[：:].*")


def regular_path(path):
    if path.resolve() != path:
        raise SystemExit(f"任务文档路径含符号链接：{path}")
    return path


def replace_bytes(path, data):
    regular_path(path.parent)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(data)
            file.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def append_lines(path, original, lines):
    if lines:
        separator = "\n" if original and not original.endswith("\n") else ""
        replace_bytes(path, (original + separator + "\n".join(lines) + "\n").encode())


def row_fields(match):
    """短名后可以直接写「并回」，也可以用 · 隔开。状态段只给人看。"""
    return [s.strip() for s in CUT.sub("", match[2]).split("·")] if match else []


class Queue(dict):
    """沿用每行的 (目标, 前件, 起点)，另保留演练约束，重名行不能抹掉它。"""
    def __init__(self):
        super().__init__()
        self.trials = set()
        self.ambiguous = set()
        self.requests = {}

    def add(self, match):
        fields = row_fields(match)
        if any(field.startswith("委托号 ") for field in fields):
            self.requests.setdefault(match[1], []).append(CUT.sub("", match[0]))
        targets = [s for s in fields if s.startswith(("并回 ", "演练起点 "))]
        if any(s.startswith("演练起点") for s in fields):
            self.trials.add(match[1])
        if match[1] in self or len(targets) != 1:
            self.ambiguous.add(match[1])
        target = targets[0].partition(" ")[2].strip() if targets else ""
        after = next((m[1] for s in fields if (m := re.fullmatch(r"在\s*`?([a-z0-9-]+)`?\s*之后", s))), None)
        source = next((s.removeprefix("起于 ") for s in fields if s.startswith("起于 ")), target)
        self[match[1]] = target, after, source


def queue(path, *, read=Path.read_text):
    result = Queue()
    for line in read(path).splitlines() if path.exists() else []:
        if match := ROW.fullmatch(line):
            result.add(match)
    return result


def publish(root, name, st, status):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "queue.md"
    trial = st.get("goal_local")
    work = root / name / "work"
    if trial:
        work = work / "development"
    for label, file in (("进度", "progress.md"), ("spec", "spec.md"), ("报告", "report.md")):
        relative = work / file
        if relative.is_file():
            status += f" · [{label}]({quote(relative.relative_to(root).as_posix())})"
    lines = path.read_text().splitlines() if path.exists() else []
    for i, line in enumerate(lines):
        if (match := ROW.fullmatch(line)) and match[1] == name:
            prefix = CUT.sub("", line)
            if trial and st.get("phase") == "starting":
                prefix = re.sub(r"\b并回 +(?=" + re.escape(st["into"]) + r"(?:\s|·|$))", "演练起点 ", prefix, count=1)
            lines[i] = prefix + f" · 状态：{status}"
            break
    else:
        dep = f"在 {st['after']} 之后" if st.get("after") else "并发"
        if (request := (st.get("night") or st.get("night_history") or {}).get("request")) and request != name:
            dep += f" · 委托号 {request}"
        destination = "演练起点" if trial else "并回"
        lines.append(f"- {name} · {destination} {st['into']} · {dep} · 状态：{status}")
    replace_bytes(path, ("\n".join(lines) + "\n").encode())


def sync(name, wt, shared, tasks, git, run, reopen, report):
    """同步共享 PRD 和原型，只提交这条任务的文件。"""
    src, dst = shared / name, Path(wt) / tasks / name
    if not (f := src / "prd.md").exists():
        raise SystemExit(f"缺少共享 PRD：{f}")
    regular_path(dst).mkdir(parents=True, exist_ok=True)
    replace_bytes(dst / f.name, regular_path(f).read_bytes())
    prototype = regular_path(dst / "prototype")
    if prototype.exists():
        shutil.rmtree(prototype)
    if (src / "prototype").is_dir():
        shutil.copytree(src / "prototype", prototype)
    mine = [f"{tasks}/{name}/prd.md", f"{tasks}/{name}/prototype"]
    if not any(p.is_file() for p in prototype.rglob("*")) and not git("ls-files", "--", mine[1], cwd=wt):
        mine.pop()
    git("add", "--", *mine, cwd=wt, tries=5)
    own = [f for f in run(["git", "diff", "--cached", "--no-renames", "--name-only", "-z", "--", *mine], wt).stdout.split("\0") if f]
    if own:
        reopen(report)
        git("commit", "-q", "--no-verify", "-m", f"wf: {name} 任务夹照人那份同步", "--", *own, cwd=wt, tries=5)
    return own


def prepare_report(shared, snapshot, template):
    if not regular_path(shared).exists():
        source = regular_path(snapshot) if snapshot.is_file() else template
        replace_bytes(shared, source.read_bytes())


PROCESS = ("spec.md", "progress.md")  # 过程文档：跟报告一起存档，但只多了它们不算有新东西要交
ARCHIVED = ("report.md", *PROCESS)  # 交付提交里跟 PRD、原型放一起：交出后看任务夹一处就全了


def wan(n):
    return f"{n:,.0f}" if n < 10000 else f"{n / 10000:.1f} 万" if n < 100000 else f"{n / 10000:,.0f} 万"


def tokens(logs):
    """只读 claude 会话日志末条 result 的 modelUsage（各模型相加，含子代理）。只记数量，不记金额。
    口径：续同一会话（--resume）时 CLI 接着上一段往上累计（下游两段续跑的日志对过：各项只增不减、没再用的模型数一模一样），
    所以同一会话号只取最后一段，不同会话号相加。不改 wf_ai.read_log：qa-inc 在用。"""
    last = {}
    for log in sorted((p for p in logs.glob("s*.jsonl") if p.stem[1:].isdigit()), key=lambda p: int(p.stem[1:])):
        with open(log, errors="replace") as f:
            for line in f:
                if '"modelUsage"' in line and '"result"' in line:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "result" and isinstance(ev.get("modelUsage"), dict):
                        last[ev.get("session_id") or log.name] = ev["modelUsage"]
    keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
    sums = [sum(m.get(k) or 0 for u in last.values() for m in u.values() if isinstance(m, dict)) for k in keys]
    return "输入 {} / 输出 {} / 缓存读 {} / 缓存写 {}".format(*map(wan, sums)) if last else "—"


def ledger(st, logs, primary):
    """存档那份 progress.md 的末行：这条任务到这次出口为止的累计（会话、门、续跑、审和 qa 份数、token）。
    门用时只算之前跑完的门：存档提交在这次门之前做，门跑的就是它。"""
    t = st.get("total", {})
    reviews = [p for p in logs.glob("review-*.md") if not p.name.endswith(".prompt.md")]
    return (f"累计 · 会话 {st.get('sessions', 0)} · 会话用时 {t.get('run_secs', 0) / 60:.0f} 分 · "
            f"进门 {t.get('gates', 0)} 次（此前的门共 {t.get('gate_secs', 0) / 60:.0f} 分）· 门退回 {t.get('gate_backs', 0)} · "
            f"集成补审触发 {t.get('integration', 0)} 次 · 人续跑 {t.get('restarts', 0)} · 审 {len(reviews)} 份 · "
            f"qa {len(list(logs.glob('qa-*.md')))} 份 · token {tokens(logs) if primary == 'claude' else '—'}")


def snapshot(work, folder, git, wt, report, total=""):
    """Archive the shared report, spec and progress into the delivered task folder, in one commit.
    累计那行只进存档那份 progress.md：共享目录那份不动，wf wait 照旧读进度。单起一节，免得续跑时被当成「做到哪」的进度。"""
    paths = []
    for name in ARCHIVED:
        if name == "report.md" or regular_path(work / name).is_file():
            # 固定为本轮核过的正文。报告在交付途中变动由出口拦住。
            data = report.encode() if name == "report.md" else regular_path(work / name).read_bytes()
            if name == "progress.md" and total is None:  # 确认续交只重验原候选：照候选里存的那行，别让累计改了候选
                total = (folder / name).read_text().partition("\n\n## 累计\n\n")[2].strip() if (folder / name).is_file() else ""
            if name == "progress.md" and total:
                data = data.rstrip(b"\n") + f"\n\n## 累计\n\n{total}\n".encode()
            replace_bytes(folder / name, data)
            paths.append(str(folder / name))
    git("add", "--", *paths, cwd=wt)
    if git("diff", "--cached", "--name-only", "--", *paths, cwd=wt):
        git("commit", "--only", "--no-verify", "-qm", "wf: 保存交付文档", "--", *paths, cwd=wt)


def request_id(row):
    """只看 pm 写的委托号，状态、报告链接和任务描述都不能指定另一份余额。"""
    fields = row_fields(ROW.fullmatch(row))
    start = next((i + 1 for i, s in enumerate(fields) if s.startswith("并回 ")), len(fields))
    keys = [s for s in fields[start:] if s == "委托号" or s.startswith("委托号 ")]
    if not keys:
        return None
    if len(keys) != 1 or not (m := re.fullmatch(r"委托号 ([a-z0-9]+(?:-[a-z0-9]+)*)", keys[0])):
        raise SystemExit(f"委托号只写一个英文短名：{row}")
    return m[1]


def enqueue(path, lines, branch, source):
    """Append a PM batch under the same lock as status updates; retries are idempotent."""
    existing = path.read_text() if path.exists() else ""
    known = {m[1]: CUT.sub("", line) for line in existing.splitlines() if (m := ROW.fullmatch(line))}
    batch, keys = {}, set()
    for line in lines.splitlines():
        if not line.strip():
            continue
        match = ROW.fullmatch(line)
        fields = row_fields(match)
        targets = [s for s in fields if s.startswith("并回 ")]
        if not branch or targets != [f"并回 {branch}"] or CUT.search(line):
            raise SystemExit(f"队列行需要短名和当前目标分支（并回 {branch}）：{line}")
        if source != branch:
            line += f" · 起于 {source}"
        name = match[1]
        if key := request_id(line):
            keys.add(key)
        if name in known:
            original = request_id(known[name])
            keys.add(original or name)
            if not key and original:
                line += f" · 委托号 {original}"
            if known[name] != line:
                raise SystemExit(f"队列里已经有 {name}，请核对原行")
            continue
        if name in batch and batch[name] != line:
            raise SystemExit(f"队列里已经有 {name}，请核对原行")
        batch[name] = line
    if not batch:
        return
    # 先核完整批，次序变了也沿用已有委托号。单条没交接就用自己的短名，不添字段。
    if len(keys) > 1:
        raise SystemExit("这批任务有不同的委托号，请按委托分批入队")
    if keys or len(batch) > 1:
        key = next(iter(keys or batch))
        for name, line in batch.items():
            if not request_id(line):
                batch[name] = f"{line} · 委托号 {key}"
    append_lines(path, existing, list(batch.values()))


def import_docs(checkout, shared, state):
    """Import one old checkout while its tasks are stopped. Keep originals for rollback."""
    source = checkout / "workflow/proposals"
    archive = checkout / "workflow/tasks"
    copies = {}
    for folder in sorted(source.iterdir()) if source.is_dir() else []:
        if folder.is_dir():
            for file in folder.rglob("*"):
                if file.is_file():
                    copies[shared / file.relative_to(source)] = file
    for folder in sorted(archive.iterdir()) if archive.is_dir() else []:
        if not (folder / "prd.md").is_file() or not (folder / "report.md").is_file():
            continue
        for file in folder.rglob("*"):
            if file.is_file():
                relative = file.relative_to(folder)
                destination = shared / folder.name
                if relative.parts[0] not in ("prd.md", "prototype"):
                    destination /= "work"
                if relative.as_posix() in PROCESS and (destination / relative).exists():
                    continue  # 存档的 spec、进度可能比共享那份旧（PR 合过后续上又记了几行）：以共享那份为准，不算冲突
                copies.setdefault(destination / relative, file)
    for folder in source.iterdir() if source.is_dir() else []:
        old_report = state.parent / folder.name / "workflow/tasks" / folder.name / "report.md"
        if folder.is_dir() and old_report.is_file():
            copies[shared / folder.name / "work/report.md"] = old_report
        saved = state / folder.name / "report.md"
        if folder.is_dir() and saved.is_file():
            copies.setdefault(shared / folder.name / "work/report.md", saved)
    # 13.0.1 kept work/ under .state, linked from the originating checkout.
    for saved_work in state.glob("*/work"):
        for file in saved_work.rglob("*"):
            if file.is_file():
                dst = shared / file.relative_to(state)
                if dst in copies and copies[dst].read_bytes() != file.read_bytes():
                    raise SystemExit(f"同名内容不同，请先核对：{file} 和 {copies[dst]}")
                copies[dst] = file
    conflicts = [str(dst) for dst, src in copies.items() if dst.exists() and dst.read_bytes() != src.read_bytes()]
    path = shared / "queue.md"
    ledger = path.read_text() if path.exists() else ""
    known = {m[1]: CUT.sub("", line) for line in ledger.splitlines() if (m := ROW.fullmatch(line))}
    extra = []
    old_queue = source / "queue.md"
    for line in old_queue.read_text().splitlines() if old_queue.exists() else []:
        match = ROW.fullmatch(line)
        if not match:
            if line not in ledger.splitlines():
                extra.append(line)
            continue
        if match[1] not in known:
            if status := CUT.search(line):
                # Status links used to point from proposals/ into a temporary worktree or .state.
                suffix = re.sub(r" · \[报告\]\([^)]*\)", "", status[0])
                relative = f"{match[1]}/work/report.md"
                if shared / relative in copies or (shared / relative).is_file():
                    suffix += f" · [报告]({relative})"
                line = line[:status.start()] + suffix
            extra.append(line)
            known[match[1]] = CUT.sub("", line)
        elif known[match[1]] != CUT.sub("", line):
            conflicts.append(f"queue.md · {match[1]}")
    if conflicts:
        raise SystemExit("同名内容不同，请先核对：" + "、".join(conflicts))
    for dst, src in copies.items():
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            replace_bytes(dst, src.read_bytes())
    append_lines(path, ledger, extra)
    print(shared)
    if source.is_dir():
        print(f"{source} 已导入。引擎 13.1 起不再读它，留着只为回滚：再跑一次 import-docs 不报冲突就能删"
              "（报「同名内容不同」多半是导入后你在共享目录改过、旧稿过时了，看一眼再删；顶层除 queue.md 外的文件不导入）。"
              "各检出的都删了，再去掉 .gitignore 里的 workflow/proposals/。", file=sys.stderr)


def command(action, checkout, shared, state, lock):
    if action == "docs":
        print(shared)
    elif action == "import-docs":
        with lock("queue"):
            import_docs(checkout, shared, state)


def pending(rows, tasks, branch, checkout, load, ended, supervisor, source):
    result = []
    for name in dict.fromkeys([*rows, *tasks]):
        st = load(name)
        if st:
            if st["home"] != str(checkout) or st.get("phase") in ended:
                continue
            live = supervisor(name, st)
            if live is None:
                print(f"跳过 {name}，无法核实原监督进程，未续跑。请查 wf work show dev:{name}。")
            if live is not False:
                continue
        elif rows[name][0] not in ("", branch) or rows[name][2] not in ("", source):
            continue
        result.append((name, ""))
    return result


def dependency(name, st, rows, branch, source):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise SystemExit(f"无效任务短名：{name}")
    target, after, launch = rows.get(name, (branch, st.get("after"), source))
    if not st and launch and launch != source:
        raise SystemExit(f"{name} 排给了 {launch}，请到该分支起跑")
    if not st and name in rows and not target:
        raise SystemExit(f"queue.md：{name} 缺少「并回 分支」")
    if not st and target != branch:
        raise SystemExit(f"{name} 并回 {target}，请到该分支起跑")
    return after
