"""The small, fixed set of local operations available to a Work. No command strings."""
from datetime import datetime, timezone
from hashlib import sha256
from base64 import b64encode
import os
import stat

import work_flow as flow
import work_records as records
import work_store as store
from work_plan import find, path, require, string


OPERATIONS = {"perform", "probe", "document", "preview", "history", "chat"}


def report_path(wf, work, step):
    return wf.SHARED / ".deliveries" / work["id"] / f"{step['id']}-{step['attempt']}.md"


def report(work, step):
    lines = ["# " + work["goal"], "", work["id"] + " · " + step["goal"], ""]
    if work["doneWhen"]:
        lines += ["交付要求 · " + work["doneWhen"], ""]
    for s in flow.executable(work):
        if s["id"] == step["id"]:
            break
        if "output" not in s or s.get("proposal"):
            continue
        out = s["output"]
        lines += ["## " + s["goal"], "", out["summary"], ""]
        lines.extend("- " + item["title"] + " · " + item["ref"] for item in out["artifacts"])
        if proof := out["verification"]["summary"]:
            lines.extend(["", "核验 · " + proof])
        lines.extend("待补 · " + gap for gap in out["gaps"])
        lines.append("")
    for q in work["steps"]:
        if q["kind"] == "decision" and q["phase"] == "returned":
            lines += ["- " + q["goal"] + "　" + q["output"]["answer"]]
    return ("\n".join(lines) + "\n").encode()


def read(file):
    with os.fdopen(os.open(records.regular(file), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        before = os.fstat(handle.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= 16_000_000,
                "只能核对不超过 16 MB 的普通文件")
        content = handle.read(16_000_001)
        after = file.stat()
        require(os.path.samestat(before, after) and len(content) == before.st_size == after.st_size
                and before.st_mtime_ns == after.st_mtime_ns,
                "文件在核对时发生变化，请重新核实")
        return content


def check_delivery(wf, work, step, result, gaps):
    """Pin required local evidence at handback. Re-check against those exact bytes on acceptance."""
    previous = (work.get("result") or {}).get("checks", {})
    checks = {}
    for index, artifact in enumerate(result["artifacts"]):
        ref = artifact["ref"]
        label = artifact["title"]
        if ref.startswith("https://") or artifact["type"] == "commit":
            if work.get("requireArtifact") and not any(result["verification"].get(k) for k in ("summary", "evidence")):
                gaps.append(f"{label} · 原件只登记了位置，请打开核对")
            continue
        version = artifact.get("version", "").lower()
        declared = version if len(version) == 64 and all(c in "0123456789abcdef" for c in version) else ""
        if not (work.get("requireArtifact") or declared):
            continue
        key = str(index)
        expected = previous.get(key, declared)
        try:
            if step["kind"] == "tool" and step["target"] == "document":
                file = report_path(wf, work, step)
                require(str(file) == ref, "交件位置不符")
            else:
                file = wf.ROOT / path(ref)
            content = read(file)
            require(content or not work.get("requireArtifact"), "没有内容")
            actual = sha256(content).hexdigest()
            checks[key] = expected if key in previous or expected else actual
            if expected and actual != expected:
                gaps.append(f"{label} · 原件与交付版本不符")
            elif key in previous and not expected:
                gaps.append(f"{label} · 交件时未核实原件，需确认当前版本")
        except records.ERRORS:
            checks[key] = expected
            gaps.append(f"{label} · 未能核实本机交付物，请检查文件和位置")
    if checks:
        result["checks"] = checks


def available(wf, condition):
    if "path" in condition:
        return records.regular(wf.ROOT / path(condition["path"])).exists()
    return datetime.fromisoformat(condition["at"]) <= datetime.now(timezone.utc)


def file_result(wf, work, s):
    generated = s["target"] == "document"
    if generated:
        file = report_path(wf, work, s)
        value = report(work, s)
        records.regular(file).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(records.regular(file), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                               0o600), "wb") as out:
            out.write(value)
            out.flush()
            os.fsync(out.fileno())
        require(read(file) == value, "文档写入后读回不一致，请先核实原件")
        title, ref = "本机交付文档", str(file)
    else:
        ref = path(s["path"])
        file = wf.ROOT / ref
        title, value = file.name, read(file)
    version = sha256(value).hexdigest()
    prior = []
    for item in flow.executable(work):
        if item["id"] == s["id"]:
            break
        if item.get("output") and not item.get("proposal"):
            prior.append(item)
    direct = (item["output"]["summary"] for item in prior if item["id"] in s["requires"])
    summary = ("\n".join(direct)[:1600] or "已整理文档并读回核对") if generated else "已核对 " + ref
    gaps = list(dict.fromkeys(gap for item in prior for gap in item["output"]["gaps"])) if generated else []
    if len(gaps) > 8:
        gaps = [*gaps[:7], "更多缺口见各步交件"]
    verification = dict(summary=f"读回 {len(value)} 字节，已记录 SHA-256", version=version, evidence=ref)
    result = dict(type="document" if generated else "file", title=title, ref=ref, version=version, scope="本机")
    return dict(summary=summary, artifacts=[result], verification=verification, gaps=gaps)


def inspect(wf, key):
    import work_sources
    rows, warnings = work_sources.collect(wf)
    rows.extend(flow.rows(wf))
    rows = [row for row in flow.links.group(rows) if row["id"] != key]
    pending = [r for r in rows if r["attention"]]
    opened = [r for r in rows if not r["closed"]]
    sample = "、".join(f"{r['id']} {r['status']}" for r in pending[:6])
    return dict(summary=f"本机同仓有 {len(opened)} 件未结，{len(pending)} 件待核对。" + sample[:750],
                verification="已读取本机交接记录，不含未登记会话和飞书原件。",
                gaps=[str(line)[:360] for line in warnings[:6]])


def preview(wf, work, data):
    """An explicit click selects a recorded artifact. Never accept a path or a URL from the frame."""
    s = find(work, data["step"])
    index = data.get("index")
    require(s["phase"] == "returned" and s["request"] == data.get("request") and
            type(index) is int and 0 <= index < len(s["output"]["artifacts"]), "交件已变化，请刷新核实")
    artifact = s["output"]["artifacts"][index]
    file = wf.ROOT / path(artifact["ref"])
    suffix = file.suffix.lower()
    require(suffix in (".md", ".txt", ".png", ".jpg", ".jpeg", ".webp"), "请从原件查看这种文件")
    content = read(file)
    version = artifact.get("version", "")
    checked = len(version) == 64 and all(c in "0123456789abcdefABCDEF" for c in version)
    if checked:
        require(sha256(content).hexdigest() == version.lower(), "原件已改变，请核对交付版本。")
    if suffix in (".md", ".txt"):
        require(len(content) <= 160_000 and b"\x00" not in content, "仅可预览 160 KB 内的文本。请打开原件。")
        return dict(text=content.decode("utf-8"), checked=checked)
    require(len(content) <= 400_000, "这张截图较大，请从原件查看。")
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif content.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        mime = "webp"
    else:
        raise ValueError("未能核实图片格式。")
    return dict(image=f"data:image/{mime};base64," + b64encode(content).decode("ascii"), checked=checked)


def run(wf, data):
    flow.guard(wf)
    with store.connect(wf.STATE) as db:
        require(db is not None, "请核实本机 Work 库")
        store.check(db, store.identity(wf))
        work = store.get(db, data.get("workId"))
        if data["op"] == "history":
            before = data.get("before")
            require(type(before) is int and 0 < before < (1 << 63), "请刷新后查看更早的交接记录。")
            return store.events(db, work["id"], before=before)
        if data["op"] == "chat":
            require(work["home"] == str(wf.ROOT), "请在原工作区打开会话。")
            request = string(data.get("request"), 40)
            row = db.execute("""SELECT json_extract(body,'$.chat') FROM event
                WHERE work=? AND json_extract(body,'$.action')='launch' AND json_extract(body,'$.request')=?
                LIMIT 1""", (work["id"], request)).fetchone()
            require(row and records.LOCATOR.fullmatch(row[0]), "请核对本轮接手会话。")
            return dict(chat=row[0])
    require(work["home"] == str(wf.ROOT), "请回到原项目核实委托")
    if data["op"] == "preview":
        return preview(wf, work, data)
    if data["op"] == "document":
        s = find(work, data["step"])
        require(s["kind"] == "tool" and s["target"] == "document" and s["phase"] == "returned",
                "没有可核对的交付文档")
        content = read(report_path(wf, work, s))
        require(len(content) <= 200_000 and sha256(content).hexdigest() == s["output"]["verification"]["version"],
                "原文档已变化，无法按交付版本打开")
        return dict(text=content.decode("utf-8"))
    require(data.get("client") == work["client"], "请从原工作台继续")
    if data["op"] == "probe":
        if data.get("revision", work["revision"]) != work["revision"]:
            return flow.operate(wf, dict(data, op="inspect"))
        request = next((s["request"] for s in flow.executable(work) if s.get("wait") and available(wf, s["wait"])), None)
        if not request and any(s["kind"] == "record" and s["phase"] == "ready" for s in work["steps"]):
            return flow.operate(wf, dict(data, op="observe", revision=work["revision"]))
        return flow.operate(wf, dict(data, op="wake", request=request)) if request else dict(waiting=True)
    s = flow.matching(work, data)
    require(s["kind"] == "tool" and s["phase"] == "reserved" and not flow.hold(work) and
            data.get("revision") == work["revision"], "工具请求有变，勿重复执行")
    target = s["target"]
    if target in ("timer", "file") and not available(wf, s):
        return flow.operate(wf, dict(data, op="wait"))
    if target in ("file", "document"):
        result = file_result(wf, work, s)
    elif target == "inspect":
        result = inspect(wf, work["id"])
    elif target == "timer":
        result = dict(summary="已到约定时间", verification=store.now())
    else:
        raise ValueError("未知的 Work 工具")
    return flow.operate(wf, dict(data, op="tool-result", result=result))
