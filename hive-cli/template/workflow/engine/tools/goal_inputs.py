"""目标只观察本人指定的项目材料。内容决定一批证据的身份，文件名只作出处。"""
import csv
import hashlib
import io
import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path

FORMATS = {".md", ".txt", ".csv", ".tsv", ".json"}
LIMIT = 96 * 1024


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def check_name(name):
    path = Path(name)
    if (not path.parts or path.is_absolute() or len(name) > 256 or any(
            part.startswith(".") or "\n" in part or "\r" in part for part in path.parts)):
        raise ValueError("请指定项目内的相对路径，不含隐藏文件或上级目录。")
    return path


@contextmanager
def opened(root, name):
    # 从目录描述符逐级打开，正在更换的文件也不能借上一级链接读出项目。
    path = check_name(name)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts:
            child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read(root, name, limit):
    with opened(root, name) as fd:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("目标材料必须是普通文件，不读链接和设备。")
        with open(fd, "rb", closefd=False) as f:
            raw = f.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("一批目标材料合计最多 96 KiB，请缩小范围。")
        if meta.st_mtime_ns != os.fstat(fd).st_mtime_ns or len(raw) != meta.st_size:
            raise ValueError("材料正在改写，请等原件写完。")
    text = raw.decode("utf-8-sig").strip()
    if not text or "\x00" in text:
        raise ValueError("目标材料为空或不是纯文本。")
    return text, len(raw)


def files(root, names):
    for name in names:
        path = check_name(name)
        with opened(root, name) as fd:
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                for child in sorted(os.listdir(fd)):
                    if not child.startswith(".") and Path(child).suffix.lower() in FORMATS:
                        yield str(path / child)
            elif path.suffix.lower() in FORMATS:
                yield str(path)
            else:
                raise ValueError("请选择文本材料（md、txt、csv、tsv、json）或专用材料目录。")


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("观测文件有重复字段，请先核对原件。")
    return dict(pairs)


def signal(text, below):
    """判据随目标固定。只有本人指定的观测文件能提供计数与保护条件。"""
    obj = json.loads(text, object_pairs_hook=unique)
    if not isinstance(obj, dict) or set(obj) - {"count", "total", "version", "window", "closed", "protected"}:
        raise ValueError("观测文件只接受 count、total、version、window、closed、protected。")
    n, total = obj.get("count"), obj.get("total")
    for key in ("protected", "closed"):
        if key in obj and type(obj[key]) is not bool:
            raise ValueError("closed 和 protected 须为布尔值。")
    for key in ("version", "window"):
        if key in obj and (not isinstance(obj[key], str) or len(obj[key]) > 160):
            raise ValueError("版本和观察期请用简短文字。")
    for key in ("count", "total"):
        if key in obj and (type(obj[key]) is not int or not 0 <= obj[key] <= 10**12):
            raise ValueError("count 和 total 须为非负整数。")
    if n is not None and total is not None and n > total:
        raise ValueError("count 不能超过 total。")
    status = "wait"
    if obj.get("protected") is False:
        status = "stop"
    elif (obj.get("protected") and obj.get("closed") and obj.get("version", "").strip()
          and obj.get("window", "").strip() and total and n is not None):
        status = "met" if 100 * n < below * total else "continue"
    return dict(obj, below_percent=below, status=status)


def collect(root, goal):
    """留原文供复核。按表头和行内容识别 CSV 观察集合，重排、拆表和重复投递不加轮次。"""
    return collect_with_previous(root, goal, None)[0]


def entries(name, text):
    """一套表格口径供快照和重评共用。序号从表头后第一条记录算起，None 不单独触发。"""
    ext = Path(name).suffix.lower()
    if ext not in (".csv", ".tsv"):
        yield digest(text), 0
        return
    reader = csv.reader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t", strict=True)
    header = next(reader, None)
    if not header:
        raise ValueError("表格材料缺少表头。")
    yield digest([header]), None
    for n, row in enumerate(reader, 1):
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError("表格材料列数不一致。")
        yield digest([header, row]), n if any(cell.strip() for cell in row) else None


def additions(goal, evidence):
    """只从留存的原件还原已用事实。无需第二套索引，撤回、重组、改名或暂停都不重置。"""
    def facts(batch):
        for src in batch["sources"]:
            name = src["name"].removesuffix("（不代表答复或授权）")
            for key, number in entries(name, src["text"]):
                if number is not None:
                    yield key, name, number
        metric = batch["signal"]
        if metric and metric["status"] != "wait":
            normalized = dict(metric, version=metric.get("version", "").strip(), window=metric.get("window", "").strip())
            yield digest(normalized), goal["measure"], 0

    seen = {key for turn in goal["rounds"] for key, _, _ in facts(turn)}
    fresh = {}
    for key, name, number in facts(evidence):
        if key not in seen:
            seen.add(key)
            rows = fresh.setdefault(name, [])
            if number:
                rows.append(number)
    return fresh


def collect_with_previous(root, goal, previous):
    """同一批材料只换了观测时，核对上次记录。对照只进模型输入，不改本轮身份。"""
    sources, identities, rows = [], set(), set()
    remaining = LIMIT
    for index, name in enumerate(files(root, goal["sources"])):
        if index >= 24:
            raise ValueError("一批最多 24 个材料文件。")
        if "responsibility" in goal and goal["measure"] and Path(name) == Path(goal["measure"]):
            continue  # 观测文件也在资料目录里时只算一次，不能靠改 JSON 排版唤醒。
        text, used = read(root, name, remaining)
        remaining -= used
        key = digest(text)
        if key in identities:
            continue
        identities.add(key)
        rows.update(item for item, _ in entries(name, text))
        sources.append(dict(name=name, text=text))
    for i, note in enumerate(goal["notes"]):
        sources.append(dict(name=f"补充材料 {i + 1}（不代表答复或授权）", text=note))
    metric = {}
    if goal["measure"]:
        raw, _ = read(root, goal["measure"], 4096)
        metric = signal(raw, goal["below"])
    fixed = [sorted(rows), goal["notes"]]
    current = dict(stamp=digest([*fixed, metric]), sources=sources, signal=metric)
    prior = previous.get("signal") if previous else None
    # 把上版数字代回当前材料，须能重现上轮的原始标记。更正同一窗口不算新样本。
    if (metric.get("status") in ("continue", "met")
            and isinstance(prior, dict) and prior.get("status") == "continue"
            and prior.get("below_percent") == goal["below"]
            and previous["stamp"] == digest([*fixed, prior])
            and any(prior[k].strip() != metric[k].strip() for k in ("version", "window"))):
        return current, prior
    return current, {}
