"""开发起点和本地分支同步。查询默认只用已有引用，只有点名 --ff-only 才可改本地。"""
import argparse
import json
import os
import re
import secrets
import time
from collections import Counter
from pathlib import Path


def tip(repo, ref):
    return repo.git("rev-parse", "--verify", "-q", ref, check=False)


def inspect(repo, branch, refresh):
    local_ref, remote_ref = f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"
    local = tip(repo, local_ref)
    upstream = repo.git("for-each-ref", "--format=%(upstream)", local_ref) if local else ""
    ok = not refresh or repo.fetch(branch)
    remote = tip(repo, remote_ref) if ok else ""
    state = dict(branch=branch, local=local, remote=remote, upstream=upstream, checked_at=int(time.time()),
                 source="origin" if refresh else "cache")
    if not remote:
        state["status"] = "远端不可用" if refresh else "缺少远端缓存"
    elif not local:
        state["status"] = "无本地分支"
    elif local == remote:
        state["status"] = "一致"
    else:
        counts = repo.git("rev-list", "--left-right", "--count", f"{local}...{remote}").split()
        ahead, behind = map(int, counts)
        state.update(ahead=ahead, behind=behind, status="分叉" if ahead and behind else ("领先" if ahead else "落后"))
    return state


def check_local(state):
    name = state["branch"]
    if state["upstream"] and state["upstream"] != f"refs/remotes/origin/{name}":
        raise SystemExit(f"{name} 上游不是 origin/{name}，请先核对项目配置")
    if state["status"] != "一致":
        raise SystemExit(f"开发起点 {name} 与 origin/{name} 不一致（{state['status']}），"
                         f"先核对 wf baseline {name} --fetch，保留本地改动，确认同步后再起")


def _changed(repo, old, new):
    """保留两端文件模式和对象号。路径按 NUL 分隔，改名仍拆成删、加两项。"""
    diff = repo.git("diff", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", "--no-abbrev", "--raw", "-z", old, new)
    fields = iter(diff.split("\0"))
    return {path: meta[1:].split()[:4] for meta, path in zip(fields, fields) if not re.fullmatch(
        r"workflow/tasks/[a-z0-9-]+/(?:prd|progress|spec|report)\.md", path)}


def dependency(repo, sha, archive, prior, *, preview=False):
    """分开返回缺失的依据和改过的交付文件。开工和远端仍须两者都空。"""
    if not sha or repo.git("show", f"{sha}:{archive}", check=False).partition("\n")[0] != "status: done":
        return "缺少完成报告", {}
    pushed = prior.get("pushed")
    original = prior.get("pushed_base") or prior.get("base")
    if not pushed:
        # 其他开发者的本地执行记录可能不在本机。至少核对同一归档的需求原件。
        present = preview or tip(repo, f"{sha}:{archive.removesuffix('report.md')}prd.md")
        return ("" if present else "缺少需求原件"), {}
    if not original or not tip(repo, f"{pushed}^{{commit}}") or not tip(repo, f"{original}^{{commit}}"):
        return "找不到前件的起点或交付提交", {}
    if pushed == sha:
        return "", {}
    folder = archive.rsplit("/", 1)[0]
    if tip(repo, f"{pushed}:{folder}") != tip(repo, f"{sha}:{folder}"):
        return "前件归档已变", {}
    first, later = _changed(repo, original, pushed), _changed(repo, pushed, sha)
    return "", {path: (first[path], later[path]) for path in first if path in later}


def contains(repo, sha, archive, prior, *, preview=False, later=False):
    problem, overlap = dependency(repo, sha, archive, prior, preview=preview)
    return not problem and (later or not overlap)


def _hunks(repo, old, new):
    """只比 Git 对象，不读副本。把两次修改都定位到前件交付版的行坐标。"""
    patch = repo.git("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-indent-heuristic",
                     "--diff-algorithm=myers", "--unified=0", old, new)
    spans, removed, added = [], Counter(), Counter()
    if "\ufffd" not in patch:
        for line in patch.split("\n"):
            if match := re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
                spans.append((_span(match[1], match[2]), _span(match[3], match[4])))
            elif spans and line.startswith(("-", "+")) and re.search(r"\w", line):
                # 括号等纯分隔符只按位置核对。别处新增一个 } 并不代表恢复了旧逻辑。
                counts = removed if line[0] == "-" else added
                counts[line[1:].strip()] += 1
    # 重复行可能对齐到另一份，保留净减少和净增加的内容，避免把纯移动算作恢复。
    return spans, removed - added, added - removed


def _span(start, length):
    # 零行的起点是插入点，其余从 1 开始。统一成左闭右开区间。
    size = int(length or 1)
    left = int(start) - bool(size)
    return left, left + size


def _retention(repo, first, later):
    """只对完全分开的纯插入自动放行。删掉前件行或恢复旧行，不能用确认放行。"""
    before, mode, old, delivered = first
    _, current, _, new = later
    if old == new or mode != current or mode not in ("100644", "100755") or before not in (mode, "000000"):
        return "blocked"
    changes, lost, added = _hunks(repo, delivered, new)
    if not changes:
        return "blocked"
    if before == "000000":  # 前件新建的文件，整份都是前件的交付。
        return "review" if all(a == b for (a, b), _ in changes) else "blocked"
    original, removed, gained = _hunks(repo, old, delivered)
    if not original or removed & added or gained & lost:
        return "blocked"
    result = "kept"
    for _, (left, right) in original:
        for (start, end), _ in changes:
            if max(left, start) < min(right, end):
                return "blocked"
            if start != end or left == right or left <= start <= right:
                result = "review"
    return result


def check_exit(repo, st, task, base, head, confirmed, gh_repo):
    """先核远端。只对本单候选里新增的重叠做细分，不能代替开工或值守授权。"""
    prior = repo.load(task) if repo.load else {}
    archive = f"workflow/tasks/{task}/report.md"
    target = f"origin/{st['into']}@{base[:10]}"
    prefix = f"前置 {task}"
    if st.get("after") == task and (not prior or (prior.get("pr_stage") is not None and not prior.get("pushed"))):
        return f"{prefix} 的本地交付记录已丢失，请先核对原件"
    problem, changed = dependency(repo, base, archive, prior)
    if problem or changed:
        why = problem or "交付文件有后续改动：" + "、".join(changed)
        return f"{prefix} 在 {target} 未核实，{why}。请核对远端合入与回退"
    if base != st.get("candidate", {}).get("base") or repo.git("merge-base", base, head, check=False) != base:
        return f"{prefix} 的目标 {target} 已变或未并入候选 {head[:10]}，重新集成验证后再交"
    problem, overlap = dependency(repo, head, archive, prior)
    if problem:
        return f"{prefix} 在候选 {head[:10]} 未核实，{problem}"
    if not overlap:
        return "前置核对依据已变，重新核对后再交" if confirmed else ""

    source = prior.get("pushed_base") or prior["base"]
    pushed = prior["pushed"]
    where = f"{prefix} {pushed[:10]}，目标 {target}，候选 {head[:10]}"
    if (st.get("night") or st.get("night_history") or st.get("after") != task
            or repo.git("merge-base", source, pushed, check=False) != source
            or repo.git("merge-base", pushed, base, check=False) != pushed):
        return f"{where}。请核对前件合入与重叠文件：{'、'.join(overlap)}"
    results = {path: _retention(repo, *pair) for path, pair in overlap.items()}
    if blocked := [p for p, result in results.items() if result == "blocked"]:
        return f"{where}。可能回退或无法核实原改动：{'、'.join(blocked)}。先查 git diff {base} {head}，核实前件并补测"
    if not confirmed and "review" not in results.values():
        return ""
    origin = repo.origin()
    if not origin or not gh_repo:
        return f"{where}。无法核实仓库，请核对 origin 和 PR 目标"
    evidence = dict(task=task, source=source, pushed=pushed, base=base, head=head, into=st["into"],
                    branch=st["branch"], stage=st["pr_stage"], paths=sorted(overlap), origin=origin, repository=gh_repo)
    if confirmed:
        return "" if confirmed == evidence else "前置、仓库、目标或候选已变，原确认已失效，请重新核对"
    token = secrets.token_hex(6)
    st["dependency_review"] = dict(token=token, evidence=evidence)
    name = st["branch"].split("/")[-1]
    return (f"{where}。同文件改动需复核：{'、'.join(overlap)}。"
            f"对照 git diff {source} {pushed} 和 git diff {base} {head}，"
            f"确认前件行为保留且相关验证通过后，执行 wf start {name} --confirm-after {token}")


def confirm_after(repo, st, after, args, root):
    """只有发起检出上的本次明确确认可以续交。普通续跑、进程中断均不继承。"""
    st.pop("confirmed_after", None)
    pending = st.pop("dependency_review", None)
    if not args or not args[0].startswith("--confirm-after"):
        return
    if (not pending or st.get("phase") != "need_human" or list(args) != ["--confirm-after", pending["token"]]
            or pending["evidence"]["task"] != after or st.get("after") != after):
        raise SystemExit("没有匹配的前置复核，确认只对本次暂停有效。用 wf wait 看最新提示")
    if (os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT") or st.get("night") or st.get("night_history")
            or str(root) != st["home"] or Path(repo.git("rev-parse", "--show-toplevel", cwd=Path.cwd())).resolve() != root):
        raise SystemExit("请由原接单人在发起检出确认前置，任务副本和值守中的项目助理不能代确认")
    if repo.origin() != pending["evidence"]["origin"]:
        raise SystemExit("远端仓库已变，原确认不适用。请核对 origin 的获取和推送地址")
    st["confirmed_after"] = pending["evidence"]


def integration_review(repo, st, reviewed, head, base):
    """合入目标或人推送的提交后，要求技术负责人重新确认受影响的代码和场景。"""
    st["candidate"] = dict(base=base, head=head)
    if reviewed == head:
        return ""
    changed = list(_changed(repo, reviewed, head))
    if not changed:
        return ""
    st["integration_review"] = dict(before=reviewed, after=head, paths=changed[:20], count=len(changed))
    total = st.setdefault("total", {})  # 累计触发次数，wf start 不清零
    total["integration"] = total.get("integration", 0) + 1
    if total["integration"] > 1:  # 补审过一次了：不再退回会话，交付时写明这次沿用
        fork = repo.git("merge-base", reviewed, base, check=False)
        mine = set(_changed(repo, fork, reviewed)) if fork else set()
        both = [p for p in changed if p in mine]
        shown = (both + [p for p in changed if p not in mine])[:5]
        st["integration_note"] = (f"出口并入了 {len(changed)} 个文件，其中 {len(both)} 个与本任务改过的文件相同；"
                                  f"本任务已补审过一次，这次沿用（{'、'.join(shown)}{' 等' if len(changed) > 5 else ''}）。")
        return ""
    return (f"出口集成改变了已审版本 {reviewed[:10]} → {head[:10]}（{len(changed)} 个文件，"
            f"{'、'.join(changed[:5])}）。核对 git diff {reviewed} {head}，独立补审受影响的实现，"
            "补测受影响的场景。无关文档写明沿用证据的理由，更新报告再交。")


def _assert_clean(repo, root):
    if repo.git("status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none", cwd=root):
        raise SystemExit("当前工作区有改动，不快进")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer"):
        if (root / repo.git("rev-parse", "--git-path", marker, cwd=root)).exists():
            raise SystemExit("当前工作区有未结束的合并、变基或挑取，不快进")


def _fast_forward(repo, root, state, busy):
    name, old, new = state["branch"], state["local"], state["remote"]
    ref = f"refs/heads/{name}"
    if state["status"] == "一致":
        return
    if state["status"] != "落后" or state["upstream"] != f"refs/remotes/origin/{name}":
        raise SystemExit(f"{name} 未跟踪同名 origin 分支或不是仅落后（{state['status']}），不快进")
    if busy():
        raise SystemExit("有在途任务，先确认分支占用，不快进")
    _assert_clean(repo, root)
    now = inspect(repo, name, True)
    if any(now[key] != state[key] for key in ("local", "remote", "upstream")) or busy():
        raise SystemExit(f"{name} 的占用、上游或提交已变化，重新核实后再同步")
    entries = repo.git("worktree", "list", "--porcelain", "-z").split("\0\0")
    owners = [Path(e.split("\0", 1)[0].removeprefix("worktree ")).resolve()
              for e in entries if f"branch {ref}" in e.split("\0")]
    _assert_clean(repo, root)
    if repo.git("symbolic-ref", "-q", ref, check=False):
        raise SystemExit("不更新符号引用")
    if owners:
        if owners != [root] or repo.git("symbolic-ref", "-q", "HEAD", cwd=root, check=False) != ref:
            raise SystemExit(f"{name} 被其他工作树占用，不快进")
        if tip(repo, ref) != old:
            raise SystemExit("分支已移动，重新核对后再快进")
        repo.git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", new, cwd=root)
    else:
        repo.git("update-ref", "-m", "wf baseline --ff-only", ref, new, old)
    if tip(repo, ref) != new:
        raise SystemExit(f"{name} 写后提交不符，保留现场核对")
    state["updated"] = new


def command(repo, args, root, busy):
    parser = argparse.ArgumentParser(prog="wf baseline", allow_abbrev=False,
                                     description="默认只读本地及远端缓存。获准后可刷新或点名快进，绝不代推。")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--fetch", action="store_true", help="仅刷新同名 origin 引用")
    group.add_argument("--ff-only", action="store_true", help="已确认无人占用，刷新并仅快进点名分支")
    parser.add_argument("branches", nargs="*", metavar="分支")
    opts = parser.parse_args(args)
    if opts.ff_only and not opts.branches:
        parser.error("--ff-only 需要点名获准快进的分支")
    if opts.ff_only or opts.fetch:
        here = Path(repo.git("rev-parse", "--show-toplevel", cwd=Path.cwd())).resolve()
        if os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT") or here != root:
            parser.error("任务副本不能操作共享分支")
    here = repo.git("symbolic-ref", "--short", "-q", "HEAD", cwd=root, check=False)
    names = opts.branches or [n for n in ("main", "dev", "develop", here) if n and tip(repo, f"refs/heads/{n}")]
    rows, failures = [], []
    for name in dict.fromkeys(names):
        if name.startswith("-") or name.startswith(("wf/", "ai/")) or name.startswith("refs/"):
            if not opts.branches:
                continue
            parser.error("只接受目标分支短名，不操作任务分支")
        repo.git("check-ref-format", f"refs/heads/{name}")
        state = inspect(repo, name, opts.fetch or opts.ff_only)
        if opts.ff_only:
            try:
                _fast_forward(repo, root, state, busy)
            except SystemExit as exc:
                state["blocked"] = str(exc)
                failures.append(f"{name} 未更新，{exc}")
        rows.append(state)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit("\n".join(failures))
    if opts.fetch and any(not row["remote"] for row in rows):
        raise SystemExit("无法核实部分远端分支，不能据旧缓存开工")
