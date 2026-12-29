#!/usr/bin/env python3
"""比较两份同口径的体验记录。只读本地 JSON，逐场景比较，不判正式验收。"""
import argparse
import json
import math
import re
from pathlib import Path

CONDITIONS = ("任务", "角色", "样本", "环境", "起止")
OPTIONAL_CONDITIONS = ("已知线索",)
METRICS = ("操作数", "用时秒", "误操作数", "重试数")
UNKNOWN = ("受阻", "未测")
UNSPECIFIED = {"未知", "不明", "不详", "待核", "待核实", "未核", "未核实", "未验证", "未确认", "待确认",
               "未记录", "未提供", "待补", "待补充", "?", "？", "—", "-", "unknown", "n/a", "tbd"}
NO_EVIDENCE = UNSPECIFIED | {"无", "暂无", "未留证", "无证据", "暂无证据", "缺失", "none"}


def unverified(field, value):
    if value.casefold() in UNSPECIFIED:
        return True
    # 相同的「桌面，解析开关未知」也不能证明运行条件相同。不要误伤任务「找回未知联系人」。
    return field in ("环境", "已知线索") and re.search(
        r"(?:未知|不明|不详|[待未]核实?|未验证|未记录|未提供|[待未]确认|\bunknown)\s*(?:$|[，,。；;、）)])", value, re.I) is not None


def required(row, field, where):
    value = row.get(field) if isinstance(row, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 缺少{field}或不是非空文本")
    return value.strip()


def load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    version = required(data, "版本", path.name)
    medium = required(data, "形态", path.name)
    if medium not in ("安装版", "源码版", "原型", "接口"):
        raise ValueError(f"{version} 形态要写安装版、源码版、原型或接口")
    if not isinstance(data.get("场景"), list) or not data["场景"]:
        raise ValueError(f"{version} 场景要给非空数组")
    cases = {}
    for i, raw in enumerate(data["场景"], 1):
        key = required(raw, "编号", f"{version} 第 {i} 条")
        where = f"{version} {key}"
        if key in cases:
            raise ValueError(f"{where} 编号重复")
        row = {k: required(raw, k, where) for k in (*CONDITIONS, "结果", "证据")}
        for k in OPTIONAL_CONDITIONS:
            if k in raw:
                row[k] = required(raw, k, where)
        if row["结果"] not in ("达成", "未达成", *UNKNOWN):
            raise ValueError(f"{where} 结果要写达成、未达成、受阻或未测")
        for k in METRICS:
            if k not in raw:
                continue
            v = raw[k]
            valid = type(v) is int or (k == "用时秒" and type(v) is float and math.isfinite(v))
            if not valid or v < 0:
                raise ValueError(f"{where} {k}要给非负数，次数限整数，未测就不填")
            row[k] = v
        cases[key] = {"版本": version, "形态": medium, **row}
    return {"版本": version, "形态": medium}, cases


def compare(key, before, after):
    result = {"编号": key}
    for name, row in (("基线", before), ("本次", after)):
        if row:
            result[name] = {k: row[k] for k in ("结果", "证据", *OPTIONAL_CONDITIONS, *METRICS) if k in row}
    if not before or not after:
        return {**result, "判断": "缺本次记录" if before else "缺基线"}
    # 兼容两份旧记录。只有一边交代了线索时，不能假定另一边拿到了相同提示。
    conditions = CONDITIONS + tuple(k for k in OPTIONAL_CONDITIONS if k in before or k in after)
    unknown = [k for k in ("版本", *conditions) if any(k not in r or unverified(k, r[k]) for r in (before, after))]
    if unknown:
        return {**result, "判断": "不可比", "条件未核": unknown}
    changed = [k for k in ("形态", *conditions) if before[k] != after[k]]
    if changed:
        return {**result, "判断": "不可比", "条件不同": changed}
    old, new = before["结果"], after["结果"]
    if old in UNKNOWN or new in UNKNOWN:
        return {**result, "判断": "未验证"}
    missing = [name for name in ("基线", "本次") if result[name]["证据"].casefold() in NO_EVIDENCE]
    if missing:
        return {**result, "判断": "未验证", "缺少证据": missing}
    if old != new:
        return {**result, "判断": "回退" if old == "达成" else "本次达成"}
    if new == "未达成":
        return {**result, "判断": "仍未达成"}
    delta = {k: round(after[k] - before[k], 6) for k in METRICS if k in before and k in after}
    return {**result, "判断": "均达成", "本次减基线": delta, "代价增加": [k for k, v in delta.items() if v > 0]}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("before", type=Path, help="基线 JSON")
    ap.add_argument("after", type=Path, help="本次 JSON")
    args = ap.parse_args()
    try:
        base, old = load(args.before)
        current, new = load(args.after)
    except (ValueError, OSError) as error:
        ap.error(str(error))
    rows = [compare(key, old.get(key), new.get(key)) for key in dict.fromkeys([*old, *new])]
    print(json.dumps({"基线": base, "本次": current, "逐项": rows}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
