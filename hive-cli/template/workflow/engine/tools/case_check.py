"""只读核对报告里的本轮用例摘要。按轮次反查问题，不从历史备注、日期和链接中猜编号。"""
import json
import re
import sys
from pathlib import Path

from records_common import CASE, ENUMS, RESULTS, check_result, die, split_mods


def ids(values, where):
    if not isinstance(values, list) or any(not re.fullmatch(r"[0-9]+", str(n)) for n in values):
        die(f"{where} 要给编号数组")
    found = set(map(str, values))
    if len(found) != len(values):
        die(f"{where} 有重复编号，请按用例汇总")
    return found


def summary(a):
    try:
        data = json.loads(sys.stdin.read() if a.check == "-" else Path(a.check).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        die(f"本轮摘要不可读，{exc}")
    if not isinstance(data, dict) or data.get("模块") != a.module or data.get("测试版本") != a.build:
        die("本轮摘要与指定模块或测试版本不符")
    tag = data.get("轮次")
    if not isinstance(tag, str) or not re.fullmatch(r"[\w.-]+", tag):
        die("轮次用本模块唯一的短名，限文字、数字、下划线、点和短横线")
    if (not isinstance(data.get("实测"), list) or any(not isinstance(row, dict) for row in data["实测"])
            or not isinstance(data.get("未执行"), dict) or not isinstance(data.get("补测", {}), dict)):
        die("本轮摘要要给实测数组、未执行原因对象，另可给问题对应的补测用例")
    return data


def check_round(a, cases, issues, points):
    data = summary(a)
    tag = data["轮次"]
    original = ids(data.get("原计划"), "原计划")
    added = ids(data.get("追加"), "追加")
    done = ids([r.get("编号") for r in data["实测"]], "实测")
    skipped = ids(list(data["未执行"]), "未执行")
    planned = original | added
    notes, links = [], {}

    def note(label, numbers):
        if numbers:
            notes.append(label + " " + "、".join(sorted(numbers, key=int)))

    note("原计划与追加重叠", original & added)
    note("实测与未执行重叠", done & skipped)
    note("计划内没有交代", planned - done - skipped)
    note("未记入原计划或追加", (done | skipped) - planned)
    note("未执行缺原因", {n for n, why in data["未执行"].items() if not isinstance(why, str) or not why.strip()})
    for issue, more in data.get("补测", {}).items():
        if not re.fullmatch(r"[0-9]+", issue) or not more:
            die("补测按问题编号给出非空用例编号数组")
        links[issue] = ids(more, "补测")
    tracked = planned | done | skipped | set().union(*links.values())
    note("本模块找不到用例", tracked - cases.keys())
    note("在用清单含已停用用例", {n for n in tracked & cases.keys() if cases[n].get("执行策略") == "已停用"})
    if points is not None:
        note("缺主覆盖点", {n for n in tracked & cases.keys() if not cases[n].get("主覆盖点")})
        offline = {str(p["编号"]) for p in points if p.get("规则状态") == "已下线"}
        note("主覆盖点已下线", {n for n in tracked & cases.keys() if cases[n].get("主覆盖点") in offline})
    for row in data["实测"]:
        n = str(row["编号"])
        if not isinstance(row.get("证据"), str) or not row["证据"].strip():
            notes.append(f"用例 {n} 缺本轮证据位置")
        expect = {k: row.get(k, "") for k in RESULTS}
        if (any(not isinstance(v, str) for v in expect.values()) or expect["测试版本"] != a.build
                or expect["结果"] not in ENUMS[CASE]["结果"]):
            die(f"用例 {n} 实测摘要的版本、结果或列值不符")
        check_result(expect)
        if n in cases:
            diff = sorted(k for k, v in expect.items() if v != (cases[n].get(k) or ""))
            if diff:
                notes.append(f"用例 {n} 与最近实测不符，核原件和时间，勿覆盖新记录 · " + "、".join(diff))
        raw = expect["证据索引"].strip()
        if not raw and expect["结果"] == "有问题":
            notes.append(f"用例 {n} 未关联问题，核实登记权限或待确认原因")
        elif raw:
            if not re.fullmatch(r"#?[0-9]+(?:\s*[,，、]\s*#?[0-9]+)*", raw):
                notes.append(f"用例 {n} 证据索引需人工核实")
                continue
            for issue in re.findall(r"[0-9]+", raw):
                links.setdefault(issue, set()).add(n)

    observed = issue_links(a.module, tag, issues, notes)
    reverse = {}
    for issue in sorted(links.keys() | {i for i, s in observed.items() if s}, key=int):
        expected, seen = links.get(issue, set()), observed.get(issue, set())
        if issue not in observed:
            notes.append(f"本模块找不到问题 {issue}，先核对归属")
        elif not seen:
            note(f"问题 {issue} 缺明确的本轮索引，按原件核用例", expected)
        else:
            note(f"问题 {issue} 漏列用例", expected - seen)
        note(f"问题 {issue} 多列用例", seen - expected)
        reverse[issue] = {"应关联": sorted(expected, key=int), "已列": sorted(seen, key=int)}
    return {"轮次": tag, "原计划": len(original), "追加": len(added), "实测": len(done), "未执行": len(skipped),
            "问题反查": reverse, "待核": notes}


def issue_links(module, tag, issues, notes):
    # 不同模块可以同名开轮。共享问题的旧短标记不能证明本模块的关联。
    scoped = re.compile(r"【" + re.escape(f"{module}｜{tag}") + r" 用例([^】]*)】")
    short = re.compile(r"【" + re.escape(tag) + r" 用例([^】]*)】")
    observed = {}
    for issue, row in issues.items():
        modules = set(split_mods(row.get("模块", "")))
        if module not in modules:
            continue
        text = (row.get("备注") or "") + "\n" + (row.get("复测") or "")
        matches = scoped.findall(text)
        if len(modules) == 1:
            matches.extend(short.findall(text))
        elif not matches and short.search(text):
            notes.append(f"问题 {issue} 跨模块，旧索引归属不明，核实后用【{module}｜{tag} 用例…】")
        observed[issue] = set()
        if matches:
            if not re.fullmatch(r"[0-9]+", issue):
                die("请核对问题编号")
            listed = matches[0].split(",")
            if len(matches) != 1 or len(set(listed)) != len(listed) or not re.fullmatch(r"[0-9]+(?:,[0-9]+)*", matches[0]):
                notes.append(f"问题 {issue} 本轮索引重复或格式不清")
            else:
                observed[issue] = set(listed)
    return observed
