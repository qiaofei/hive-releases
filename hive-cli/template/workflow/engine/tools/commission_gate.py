"""Build exact-file commits without moving a branch. Run the existing project
gate and independently pinned acceptance script outside the developer's checkout.
"""
import contextlib
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

import task_docs
import work_process
import work_records as records


def candidate(wf, name, base, original, files):
    """A private index, no working tree changes and no task branch, even on failure."""
    with tempfile.TemporaryDirectory(prefix="hive-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*args, data=None):
            return wf.run(["git", *args], wf.ROOT, input=data, env=env).stdout.strip()

        git("read-tree", base)
        for path, value in files.items():
            if original[path] == value:
                continue
            mode = git("ls-tree", base, "--", path).split()[0]
            oid = git("hash-object", "-w", "--stdin", data=value)
            git("update-index", "--cacheinfo", mode, oid, path)
        tree = git("write-tree")
        head = git("commit-tree", tree, "-p", base, "-m", f"feat({name}): 交付已确认原型需求的候选")
    changed = wf.git("diff", "--no-renames", "--name-only", "-z", base, head).rstrip("\0").split("\0")
    if not changed or not set(changed).issubset(original):
        raise ValueError("候选为空或超出原范围。")
    return head, wf.run(["git", "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                         base, head], wf.ROOT).stdout


def verify(wf, contract, head, path):
    if (wf.git("rev-parse", "HEAD", cwd=path) != head
            or wf.git("status", "--porcelain", "--untracked-files=no", cwd=path)
            or wf.git("rev-list", "--parents", "-1", head).split() != [head, contract["base"]]):
        raise ValueError("实际受测版本与候选不符。")


def run(wf, name, path, home, cmd, log, base, head, active, seconds, preview=None):
    env = {k: os.environ[k] for k in ("PATH", "LANG", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}
    directory = wf.STATE / name
    env.update(HOME=str(home), TMPDIR=str(home), WF_LOGS=str(directory), WF_TASK=name, WF_COMMISSION="1",
               WF_GATE_BASE=base, WF_GATE_HEAD=head, GIT_ALLOW_PROTOCOL="", PYTHONDONTWRITEBYTECODE="1",
               GIT_TERMINAL_PROMPT="0")
    if preview is not None:
        env["WF_WORK_PREVIEW"] = str(preview)
    end = time.monotonic() + seconds
    with records.regular(directory / log).open("xb") as fp:
        fp.write(f"HEAD={head}\n".encode())
        fp.flush()
        active()
        p = subprocess.Popen(cmd, cwd=path, env=env, stdin=subprocess.DEVNULL, stdout=fp,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            work_process.remember_shell(directory, p.pid)
            while p.poll() is None:
                if time.monotonic() >= end or fp.tell() > 2_000_000:
                    raise ValueError("检查超时或日志过大，结果待核。")
                active()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=.25)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            wf.sweep(name)
    active()
    return p.returncode, records.read(directory / log)


def verdict(head, rc, raw):
    rows = [line for line in raw.splitlines() if line.strip().startswith("WF_WORK")]
    found = re.fullmatch(r"WF_WORK (pass|revise) ([0-9a-f]+) (.+)", rows[0]) if len(rows) == 1 else None
    if (not found or not raw.startswith("HEAD=" + head + "\n") or found[2] != head
            or rc != (0 if found[1] == "pass" else 1) or not found[3].strip() or len(found[3]) > 2000):
        raise ValueError("独立验收缺少本候选唯一有效的结论，先核实，不自动返工。")
    return found[1], found[3]


def read_preview(path):
    """A trusted check may hand back one local demo, never a command or an arbitrary path."""
    if records.regular(path).stat().st_nlink != 1:
        raise ValueError("本机预览须为独立文件。")
    text = records.read(path)
    if ("\x00" in text or not re.match(r"^\ufeff?\s*(?:<!doctype\s+html>\s*)?<html(?:\s[^>]*)?>", text, re.I)
            or not re.search(r"</html\s*>\s*$", text, re.I)):
        raise ValueError("请核实本机预览是否为完整 HTML 单页。")
    return text.encode("utf-8")


def preview_path(folder, head):
    return records.regular(folder / f"preview-{head}.html")


def check(wf, name, contract, head, attempt, active, keep):
    """The suite must test an isolated, unmodified checkout of exactly this head."""
    base, script = contract["base"], contract["profile"]["accept"]
    with tempfile.TemporaryDirectory(prefix="hive-test-") as tmp:
        home = Path(tmp).resolve()
        path = home / "repo"
        wf.run(["git", "init", "-q", "--template=", str(path)], home)
        wf.run(["git", "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", str(wf.ROOT), head], path)
        wf.run(["git", "checkout", "-q", "--detach", head], path)
        verify(wf, contract, head, path)
        result, demo = {}, None
        for role, cmd in (("gate", ["/bin/sh", "-c", wf.GATE["command"]]),
                          ("accept", [sys.executable if script.endswith(".py") else "node", script])):
            active(online=True)
            path_name = f"{role}-{attempt}.log"
            target = None
            if role == "accept":
                target = Path(tempfile.mkdtemp(dir=home)) / "preview.html"
            rc, raw = run(wf, name, path, home, cmd, path_name, base, head, active,
                          wf.GATE.get("timeout_min", 30) * 60, target)
            verify(wf, contract, head, path)
            if target and rc == 0 and os.path.lexists(target):
                demo = read_preview(target)
            keep(path_name, raw, rc, head, hashlib.sha256(demo).hexdigest() if demo else None)
            if role == "gate":
                if rc:
                    raise ValueError("项目完成门未通过，缺少独立退回依据，已保留日志。")
                result[role] = dict(head=head, output=raw[-2400:], exit=rc)
            else:
                choice, summary = verdict(head, rc, raw)
                result[role] = dict(head=head, output=raw[-8000:], exit=rc, decision=choice, summary=summary)
        return result, demo


def publish(wf, contract, head, folder, demo):
    original = contract["source"]
    ref = "refs/hive-work/" + original["key"]
    row = "refs/hive-work/" + original["row"]
    target = "refs/heads/" + contract["branch"]
    # Never fast-forward the user's checkout. Git verifies the frozen base and
    # the absence of a previous receipt for both the number and the source row.
    edits = [f"verify {target} {contract['base']}", f"create {ref} {head}", f"create {row} {head}"]
    proof = dict(ref=ref, row=row, head=head, base=contract["base"])
    if demo:
        path = preview_path(folder, head)
        with path.open("xb") as fp:
            os.fchmod(fp.fileno(), 0o600)
            fp.write(demo)
        proof["preview"] = hashlib.sha256(demo).hexdigest()
    wf.run(["git", "update-ref", "--no-deref", "--stdin"], wf.ROOT, input="\n".join(edits) + "\n")
    return proof
