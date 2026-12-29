"""qa-inc 人判页。只展示本轮交付并读回的待审行，导入只通过记录工具改状态。"""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote

from records_common import MAXLEN_COL


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def identity(row):
    # 回归会复用指纹，崩溃时可能没有截图。备注和归属允许人在池里补。
    return digest(*(row.get(k) or "" for k in ("指纹", "本机截图", "版本", "原话")))


def image(rd, src):
    try:
        path = Path(src).resolve()
        relative = path.relative_to(rd.resolve())
        if path.is_file():
            return quote(relative.as_posix())
    except (OSError, ValueError, RuntimeError):
        pass
    return ""


def recordings(rd):
    """只读正式场的驱动账。每次启动、每个窗口各有时间轴；录像、账任一损坏都不影响出牌。"""
    takes, complete = {}, True
    try:
        for hand in (rd / "hand", *rd.glob(f"{rd.name}-*/hand")):
            if not (hand / "video").is_dir():
                complete = False
                continue
            seen, log = {}, hand / "driver-ops.jsonl"
            for line in log.read_text(errors="replace").split("\n") if log.is_file() else []:
                if not line:
                    continue
                try:
                    op = json.loads(line)
                    name, ms, take = op["video"], op["ms"], op["take"]
                    if type(ms) is not int or not 0 <= ms <= 2**53 or not isinstance(take, str) or not re.fullmatch(r"[\w@.-]+\.webm", name):
                        raise ValueError
                    if name not in seen:
                        path = hand / "video" / name
                        seen[name] = image(rd, path)
                        if seen[name]:
                            with path.open("rb") as stream:
                                if stream.read(4) != b"\x1a\x45\xdf\xa3" or path.stat().st_size < 512:
                                    seen[name] = ""
                    if seen[name]:
                        takes.setdefault(take, []).append(dict(op, src=seen[name]))
                    else:
                        complete = False
                except (TypeError, KeyError, ValueError, OSError):
                    complete = False
            if not seen or (hand / "video.failed").exists():
                complete = False
    except OSError:
        complete = False
    return takes, complete


def segment(ops, photos, shot_tok=None):
    """尺子的图即使没截成也有请求记号。同一格可能重启过，绝不拿别的窗口顶上。"""
    names = {Path(p).name for p in photos.splitlines()}
    for stop, op in enumerate(ops or []):
        if op.get("op") == "shot" and (op.get("tok") == shot_tok if shot_tok else str(op.get("shot")) in names):
            break
    else:
        return None
    end = start = ops[stop]
    for op in reversed(ops[:stop + 1]):
        if op["src"] != end["src"]:
            break
        if op.get("op") in ("click", "dblclick", "rclick", "drag", "type", "press", "upload", "hover"):
            start = op
            break
    at = max(0, start["ms"] / 1000 - 0.8)
    return dict(src=end["src"], start=at, end=min(at + 12, end["ms"] / 1000 + 1.8))


def sequence(rd, frames, photos, caption, ops, shot_tok=None):
    shots = [image(rd, f["截图"]) for f in frames]
    captions = [f["did"] for f in frames]
    for p in photos.splitlines():
        shots.append(image(rd, p))
        captions.append(caption)
    return dict(shots=shots, captions=captions, video=segment(ops, photos, shot_tok))


def render(rd, base, submitted, listed, wait, save, passed=None):
    """用交付时的原件取图，绝不把表里给的路径拼进 HTML。"""
    if not submitted and not passed:
        return "本轮 0 条待判"
    if listed is None:
        return "待审池未读回，暂未生成人判页"
    matches = {}
    for row in listed:
        matches.setdefault(identity(row), []).append(row)
    clips, _ = recordings(rd)
    cards, missing = [], 0
    for key, src in submitted.items():
        hit = matches.get(key, [])
        if len(hit) != 1 or not (rid := str(hit[0].get("编号") or "")).isdigit():
            missing += 1
            continue
        if hit[0].get("状态") != wait:
            continue
        detail = src.get("人判", {})
        reel = sequence(rd, detail.get("连环画", []), src["本机截图"], "问题截图",
                        clips.get(str(detail.get("take") or "")), detail.get("shot_tok"))
        cards.append(dict(id=rid, key=key, module=src["模块"], severity=src["严重度"], pr=src["关联PR"],
                          said=src.get("人判", src)["原话"], steps=src.get("人判", {}).get("复现步骤", ""), location=src["原文位置"],
                          note=src["备注"], **reel))
    extra = f"，另有 {missing} 条未能核对编号，请核对待审池" if missing else ""
    if not cards and not passed:
        return "本轮 0 条可判" + extra
    index = {c["id"]: c["key"] for c in cards}
    if len(index) != len(cards):
        return "待审编号重复，未生成人判页，请核对待审池"
    pool = digest(str(rd), base)
    cells = []
    for leaf, src in (passed or {}).items():
        key = digest(pool, leaf, src)
        reel = sequence(rd, src["frames"], src["photo"], "盖章截图", clips.get(str(src.get("take"))))
        cells.append(dict(id=leaf, key=key, module=src["module"], pr=src["pr"], said=src["said"], steps=src["steps"],
                          note="人判不过时，请写明哪里有问题。导入后会新增一条待审问题。", **reel))
    data = json.dumps(dict(id=rd.name, pool=pool, cards=cards, passes=cells), ensure_ascii=False).replace("<", r"\u003c")
    html = Path(__file__).with_name("qa-review.html").read_text().replace("__QA_REVIEW__", data)
    # 补传截图时可能已有部分行被判过，先前下载的结果仍能重试。
    receipt = rd / "review.json"
    if receipt.exists():
        previous = json.loads(receipt.read_text())
        if previous.get("pool") == pool:
            index = {**previous["rows"], **index}
    save(receipt, dict(pool=pool, rows=index, passes={c["id"]: c["key"] for c in cells}))
    page = rd / "review.html"
    tmp = page.with_suffix(".html.tmp")
    tmp.write_text(html)
    tmp.replace(page)
    more = f"，另有 {len(cells)} 个通过的格可复核" if cells else ""
    return f"人判页 {page}（{len(cards)} 条待判{more}{extra}）"


def decisions(file, runs, base):
    """先核完整份导出。行号只在本机留底的这一轮、这一个池内有效。"""
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "qa-inc-review-v1":
        raise ValueError("请用人判页导出的 JSON")
    name = data.get("round")
    if not isinstance(name, str) or not re.fullmatch(r"[\w+-]+", name):
        raise ValueError("轮名不对")
    rd = runs / name
    index = json.loads((rd / "review.json").read_text())
    if not isinstance(index, dict) or not isinstance(index.get("rows"), dict):
        raise ValueError("本轮人判页的记录不完整")
    if data.get("pool") != digest(str(rd), base) or data["pool"] != index.get("pool"):
        raise ValueError("轮次或待审池不匹配")
    items = data.get("cards")
    if not isinstance(items, list) or not items:
        raise ValueError("缺少判定记录")
    passed = json.loads((rd / "passes.json").read_text()) if index.get("passes") else {}
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("判定记录格式不对")
        rid, verdict, why = entry.get("id"), entry.get("verdict"), entry.get("why")
        cell = isinstance(rid, str) and rid in passed
        key = index.get("passes", {}).get(rid) if cell else index["rows"].get(rid) if isinstance(rid, str) and rid.isdigit() else None
        if not key or entry.get("key") != key or rid in seen or cell and key != digest(data["pool"], rid, passed[rid]):
            raise ValueError(f"编号 {rid} 重复或与本轮人判页不符")
        allowed = ("pass", "fail") if cell else ("bug", "false")
        seen.add(rid)
        if (verdict not in (*allowed, "unsure", "") or not isinstance(why, str)
                or len(why) > 200 or "\x00" in why or verdict in ("false", "fail", "unsure") and not why.strip()):
            raise ValueError(f"第 {rid} 条判法或原因不对，请回页面补全再导出")
    return items, rd, passed


def reject_pass(rd, item, src, base, rows, tool, save):
    """本轮每格只加一次。回执丢了先按本机指纹找行，已建但没传上图的只补图。"""
    leaf, why = item["id"], item["why"].strip()
    receipt = rd / f"rejected-{leaf}.json"
    ack = json.loads(receipt.read_text()) if receipt.is_file() else {}
    if ack and ack.get("key") != item["key"]:
        raise ValueError("本轮原件变了，请核对")
    if ack.get("done"):
        return False
    # 优先取盖章画面，丢了再取该次操作的最后一张。路径只认本轮原件。
    candidates = [src["photo"], *(f["截图"] for f in reversed(src["frames"]))]
    photo = ack.get("photo") or next((p for p in candidates if image(rd, p)), "")
    if not photo or not image(rd, photo):
        raise ValueError("本轮截图已丢失，无法交付")
    fp = item["key"][:24]
    def lookup():
        listed = rows("review", "--base", base, strict=True)
        if listed is None:
            raise ValueError("待审池列不出来，恢复后重试")
        matches = [r for r in listed if r.get("指纹") == fp]
        if len(matches) > 1 or matches and matches[0].get("本机截图") != photo:
            raise ValueError("同指纹的行和原件对不上，请核对")
        return matches[0] if matches else {}
    current = lookup()
    if not current and not ack:
        row = {"模块": src["module"], "原话": why, "原文位置": f"人判 · 格 {leaf} · {src['steps']}"[:120],
               "备注": f"[关联PR: {src['pr']}] 人判不过 · 格 {leaf} · AI 盖章说明：{src['said']}"[:600],
               "关联PR": src["pr"], "版本": src["version"], "严重度": "中", "指纹": fp, "本机截图": photo}
        if src["inferred"]:
            row["归属"] = "-"
        added = tool("add", "review", "-", "--base", base, stdin=json.dumps([row], ensure_ascii=False), check=False)
        if added.returncode:
            raise ValueError("新增待审失败，请核对后重试")
        save(receipt, dict(key=item["key"], photo=photo))
        current = lookup()
    rid = str(current.get("编号") or "")
    if not rid.isdigit():
        raise ValueError("未读回待审编号，请稍后重试")
    if photo not in str(current.get("截图") or "").splitlines():
        if tool("attach", "review", rid, photo, "--base", base, check=False).returncode:
            raise ValueError(f"待审第 {rid} 条已建，截图未传上，重试可补图")
    save(receipt, dict(key=item["key"], done=True, id=rid))
    return True


def apply(items, base, pool, rows, tool, say, rd, passed, save):
    written = skipped = errors = 0
    for item in items:
        rid, verdict = item["id"], item["verdict"]
        if verdict == "fail":
            try:
                if reject_pass(rd, item, passed[rid], base, rows, tool, save):
                    written += 1
                    say(f"格 {rid} 人判不过，新增为待审问题")
                else:
                    skipped += 1
            except (ValueError, OSError) as exc:
                say(f"格 {rid}：{exc}")
                errors += 1
            continue
        if verdict in ("", "unsure", "pass"):
            skipped += 1
            continue
        # 逐条写前回读，别拿批头读的旧备注、旧状态覆盖人刚做的决定。
        current = rows("review", "--base", base, "--id", rid, strict=True)
        if current is None:
            say("待审池列不出来，停止写回，恢复后可重试同一份文件")
            errors += 1
            break
        if len(current) != 1 or str(current[0].get("编号")) != rid or identity(current[0]) != item["key"]:
            say(f"待审第 {rid} 条找不到或与原行不符，跳过")
            errors += 1
            continue
        row = current[0]
        status = pool["ok" if verdict == "bug" else "no"]
        if row.get("状态") != pool["wait"]:
            if row.get("状态") == status or verdict == "bug" and row.get("状态") == pool["in"]:
                skipped += 1
            else:
                say(f"待审第 {rid} 条状态已变，未覆盖")
                errors += 1
            continue
        changes = [f"状态={status}"]
        if verdict == "false":
            note = row.get("备注") or ""
            reason = f"〔误报原因〕{item['why'].strip()}"
            if not note.endswith(reason):
                note = f"{note}\n{reason}".lstrip("\n")
            if len(note) > MAXLEN_COL["review"]["备注"]:
                say(f"待审第 {rid} 条备注放不下原因，保留原行，请先精简备注")
                errors += 1
                continue
            changes.append(f"备注={note}")
        out = tool("set", "review", rid, *changes, "--base", base, check=False)
        if out.returncode:
            say(f"待审第 {rid} 条写回失败，核对记录工具后可重试")
            errors += 1
        else:
            written += 1
    say(f"写回待审池 {written} 条，未改 {skipped} 条（未判、判不了或已处理）")
    if errors:
        raise SystemExit("✗ 有结果未能写回，见上面的提示")
