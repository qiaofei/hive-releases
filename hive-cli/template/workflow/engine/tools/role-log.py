#!/usr/bin/env python3
"""岗位流水：后台任务里 planner 派了谁、做什么、用了多久和多少、交回的第一句。只读，给复盘用。

  python3 workflow/engine/tools/role-log.py            每条任务一行：各岗位派了几次、成员合计用时和用量
  python3 workflow/engine/tools/role-log.py <短名>…    这几条按先后逐次列（几点起、谁、做什么），末尾给原文在哪
  加 --json 出同样的东西给复盘读

只读本机 wf 的状态目录（<仓>.wt/.state/<短名>/）：会话日志 s<n>.jsonl 和跨家审的 review-<家>-<时分秒>.md。
派活原话和交回全文留在原日志里，这里不另存。现在只认 Claude 当主的会话日志，别家的报原文在哪。
成员合计 = 各次派活的用时、用量直接相加：并行的会重叠，planner 自己和跨家审不算在内，不是整条任务的成本。
"""
import json, re, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def state_dir():
    git = subprocess.run(["git", "rev-parse", "--git-common-dir"], capture_output=True, text=True)
    if git.returncode:
        sys.exit("不在 git 仓里：到项目里跑")
    main = Path(git.stdout.strip()).resolve().parent  # 跟 wf 一样认主检出：状态一个仓一份
    return main.parent / f"{main.name}.wt" / ".state"


def first_line(text):
    line = next((l.replace("**", "").strip(" #*>-\t") for l in str(text or "").splitlines() if l.strip(" #*>-\t")), "")
    return line[:80] + ("…" if len(line) > 80 else "")


REVIEW = re.compile(r"review-(claude|codex|gemini)-(\d+)\.md")  # 跨家审的原文：planner 照 reviewer 卡起审时按时分秒命名，存在 $WF_LOGS


def launched(name, ref):
    """起审时刻：文件名的时分秒（起审那台机器的本地时间）配上 ref（之后的某个时刻）那天，晚于 ref 的算前一天。"""
    if ref is None:
        return None
    hms, t = REVIEW.fullmatch(name).group(2), ref
    if len(hms) == 6 and int(hms[:2]) < 24 and int(hms[2:4]) < 60 and int(hms[4:]) < 60:
        t = ref.replace(hour=int(hms[:2]), minute=int(hms[2:4]), second=int(hms[4:]), microsecond=0)
        t = t - timedelta(days=1) if t > ref else t
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def local(at):
    try:
        return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()
    except (AttributeError, ValueError):
        return None


def row(task, n, role, what, at, said=""):
    return {"task": task, "session": n, "at": at, "role": role, "what": what, "status": "",
            "duration_ms": None, "tokens": None, "tool_uses": None, "said": said}


def session(task, n, p, d, seen):
    """一份会话日志 → 派活和跨家审的行；认不出是 Claude 的日志返回 None。seen 是前面几份会话已记过的 review-*.md，
    续跑的会话（派 reporter、写报告时）还会再提到它们，照它跳过，一份审只记一次。"""
    evs = []
    for line in p.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        evs += [e] if isinstance(e, dict) else []
    if not any(e.get("type") == "system" and e.get("subtype") == "init" for e in evs):
        return None
    rows, by_id, at = [], {}, None
    for e in evs:
        at = e.get("timestamp") or at  # 只有对话事件带时刻：派活、起审就用它前面最近的一个
        if e.get("type") in ("assistant", "user") and isinstance(e.get("message"), dict):
            for c in e["message"].get("content") or []:
                if not (isinstance(c, dict) and c.get("type") == "tool_use"):
                    continue
                for m in REVIEW.finditer(json.dumps(c.get("input"), ensure_ascii=False)):
                    name, vendor = m.group(0), m.group(1)
                    if name in seen:
                        continue
                    if vendor == "claude":  # 主那家自己的：次家审不成、改派 reviewer 留的原文，已按派活记过
                        seen.add(name)
                    elif not e.get("parent_tool_use_id") and (f := d / name).exists():  # planner 头一回写出全名：起审或读结果
                        seen.add(name)
                        rows.append(row(task, n, f"reviewer({vendor})", name, launched(name, local(at)),
                                        first_line(f.read_text(errors="replace"))))
        if e.get("type") != "system":
            continue
        if e.get("subtype") == "task_started" and e.get("task_type") == "local_agent" and not e.get("parent_task_id"):
            r = by_id[e.get("tool_use_id")] = row(task, n, e.get("subagent_type") or "?", e.get("description", ""), at)
            r["status"] = "没交回"
            rows.append(r)
        elif e.get("subtype") == "task_notification" and (r := by_id.get(e.get("tool_use_id"))):
            use = e.get("usage") if isinstance(e.get("usage"), dict) else {}
            r.update(status=e.get("status", ""), duration_ms=use.get("duration_ms"), tokens=use.get("total_tokens"),
                     tool_uses=use.get("tool_uses"), said=first_line(e.get("summary")))
    return rows


def collect(sd, task):
    d = sd / task
    rows, unread, seen = [], [], set()
    for p in sorted(d.glob("s*.jsonl"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)):
        got = session(task, int(re.sub(r"\D", "", p.stem) or 0), p, d, seen)
        if got is None:
            unread.append(str(p))
        else:
            rows += got
    # Claude 会话里没提到的（别家当主时起的审，包括次家是 Claude 的）照文件名的时分秒算起审时刻
    for p in (p for p in d.glob("review-*-*.md") if REVIEW.fullmatch(p.name) and p.name not in seen):
        at = launched(p.name, datetime.fromtimestamp(p.stat().st_mtime).astimezone())
        rows.append(row(task, None, f"reviewer({REVIEW.fullmatch(p.name).group(1)})", p.name, at, first_line(p.read_text(errors="replace"))))
    # 按几点起排（审常和 qa 并行，读结果才写出全名）；没时刻的跟着前一行
    keyed, last = [], datetime.min.replace(tzinfo=timezone.utc)
    for r in rows:
        last = local(r["at"]) or last
        keyed.append((last, r))
    return [r for _, r in sorted(keyed, key=lambda k: k[0])], unread


def clock(at):
    return t.strftime("%H:%M") if (t := local(at)) else ""


def size(row):
    bits = []
    if row["duration_ms"] is not None:
        bits.append(f"{max(1, round(row['duration_ms'] / 60000))} 分钟")
    if row["tokens"] is not None:
        bits.append(f"{row['tokens'] / 10000:.0f} 万 token" if row["tokens"] >= 10000 else f"{row['tokens']} token")
    return bits


def tally(rows):
    count = {}
    for r in rows:
        count[r["role"]] = count.get(r["role"], 0) + 1
    total = {k: sum(r[k] or 0 for r in rows) or None for k in ("duration_ms", "tokens")}
    return " · ".join(f"{k} ×{v}" for k, v in count.items()) or "没派过人", size(total)


def main(argv):
    as_json = "--json" in argv
    names = [a for a in argv if a != "--json"]
    sd = state_dir()
    if bad := [a for a in names if a.startswith("-")]:
        sys.exit(f"不认 {' '.join(bad)}。{__doc__}")
    have = sorted(p.name for p in sd.iterdir() if (p / "state.json").exists()) if sd.exists() else []
    if not have:
        sys.exit(f"本机没有 wf 任务的状态（{sd}）：任务在别的机器跑的，到那台机器上看") if names else print(
            f"本机没有 wf 任务的状态（{sd}）：任务在别的机器跑的，到那台机器上看")
        return
    if missing := [n for n in names if n not in have]:
        sys.exit(f"本机没有任务 {'、'.join(missing)} 的状态（{sd}）。有的：{'、'.join(have) or '无'}")
    out = []
    for task in names or have:
        rows, unread = collect(sd, task)
        out.append({"task": task, "rows": rows, "unread": unread, "log": str(sd / task)})
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    for t in out:
        roles, total = tally(t["rows"])
        head = f"{t['task']} · {roles}" + (f" · 成员合计 {' · '.join(total)}" if total else "")
        if not names:
            print(head + (f" · {len(t['unread'])} 份日志不认" if t["unread"] else ""))
            continue
        print(head)
        for i, r in enumerate(t["rows"], 1):
            bits = [clock(r["at"]), r["role"], r["what"], *size(r)] + ([r["status"]] if r["status"] not in ("completed", "") else [])
            print(f"  {i}. {' · '.join(b for b in bits if b)}" + (f" · 交回：{r['said']}" if r["said"] else ""))
        for p in t["unread"]:
            print(f"  认不出是 Claude 的会话日志（别家当主，或会话没起来），岗位流水不认，原文：{p}")
        print(f"  原文：{t['log']}/s<n>.jsonl（派活原话、交回全文）· review-*.prompt / review-<家>-*.md（跨家审）")


if __name__ == "__main__":
    main(sys.argv[1:])
