"""测试覆盖与用例只靠原编号关联。plan 只做清点和选测，不替人判断产品预期、覆盖充分或通过。"""
import json
import re

from case_check import check_round
from records_common import CASE, CASE_LINKS, COVER, ENUMS, die, md, numbers, split_mods


def index(table, rows):
    out = {}
    for row in rows:
        n = str(row.get("编号") or "").strip()
        if not n or n in out:
            die(f"{table}编号 {n} 缺失或重复，先核对原表")
        out[n] = row
    return out


def check_links(row, points):
    main = split_mods(row.get("主覆盖点", ""))
    related = split_mods(row.get("相关覆盖点", ""))
    if len(main) > 1:
        die(f"用例 {row.get('编号', '')} 有多个主覆盖点，请拆分或核对")
    if set(main) & set(related) or len(set(related)) != len(related):
        die("主覆盖点和相关覆盖点之间不能重复")
    for n in main + related:
        if n not in points:
            die(f"找不到覆盖点 {n}，请核对同一份表的编号")
    if main and not set(split_mods(row.get("模块", ""))).intersection(split_mods(points[main[0]].get("模块", ""))):
        die(f"主覆盖点 {main[0]} 和用例的模块不符，跨模块线索放相关覆盖点")


# 调整优先级等排程信息不改变测法。改了判据或所保障的结果，原实测仍属旧条件。
DESIGN = {"可复测用例", "模块", "主覆盖点", "角色与环境", "前置与样本", "操作步骤", "预期与对照", "判定依据", "适用版本"}


def validate_cases(changes, points, cases):
    """每对 (旧行, 变更) 在写入前一起核实，不能只查单个参数。"""
    by_id = index(COVER, points)
    source = index(CASE, cases)
    for old, patch in changes:
        if old.get("结果") and any(old.get(k, "") != patch[k] for k in DESIGN.intersection(patch)):
            if patch.get("维护状态") == "可用":
                die("已实测用例的判据或主关联变更，先待复审。不同业务结果请新建用例并关联原号")
            patch["维护状态"] = "待复审"
        row = {**old, **patch}
        check_links(row, by_id)
        for n in split_mods(row.get("原用例", "")):
            if n not in source or n == row.get("编号"):
                die(f"原用例 {n} 应是本表的另一条已有用例")
        if row.get("执行策略") == "已停用" and not row.get("维护依据", "").strip():
            die("停用用例要保留维护依据")
        if row.get("维护状态") == "可用" and not row.get("主覆盖点"):
            die("可用的用例需要一个主覆盖点")


def check_reassignment(points, cases, ids, patch):
    """改覆盖点的模块也要检查已有主关联，避免从反方向破坏关系。"""
    after = index(COVER, points)
    for n in ids:
        if n not in after:
            die(f"找不到覆盖点 {n}")
        after[n] = {**after[n], **patch}
    for row in cases:
        if row.get("主覆盖点") in ids:
            check_links(row, after)


def reverse(points, cases):
    """文件版从唯一的正向关系现算，飞书版 plan 也用它检查有效主关联。"""
    by_id = index(COVER, points)
    links = {n: {v: [] for v in CASE_LINKS.values()} for n in by_id}
    for cid, case in index(CASE, cases).items():
        check_links(case, by_id)
        for key, back in CASE_LINKS.items():
            for n in split_mods(case.get(key, "")):
                links[n][back].append(cid)
    return [{**row, **{k: ",".join(v) for k, v in links[n].items()}} for n, row in by_id.items()]


def design_gaps(row):
    """字段齐全也不能推定设计充分。只提示还需核实的事实。"""
    if row.get("执行策略") == "已停用":
        return [] if row.get("维护依据") else ["维护依据"]
    required = ["主覆盖点", "角色与环境", "前置与样本", "操作步骤", "预期与对照", "判定依据", "执行策略"]
    if row.get("执行策略") in ("风险触发", "专项测试"):
        required.append("触发条件")
    return [k for k in required if not str(row.get(k) or "").strip()]


def choose(row, mode, include, installed=False):
    strategy = row.get("执行策略")
    if strategy == "已停用":
        return "已停用", row.get("维护依据") or "核对停用依据"
    if strategy == "专项测试":
        if include or mode == "全量" or row.get("历史高发") == "是" or row.get("结果") == "有问题":
            return "专项待核", "先核触发依据、范围、环境和预算"
        return "未触发", row.get("触发条件") or "需补触发条件"
    if mode == "全量" or include:
        return "纳入", "逐项回归" if mode == "全量" else "本轮点名或触发"
    if strategy == "核心必测":
        return "纳入", strategy
    if row.get("历史高发") == "是":
        return "纳入", "历史高发"
    outcome = row.get("结果")
    if outcome == "有问题":
        return "纳入", "上轮有问题"
    if outcome in ("阻塞", "部分通过", "未执行"):
        # 仅承认明确写下的唯一限制。旧文案、未分类或已换判据的记录都不能靠猜测延期。
        kind, _, why = (row.get("未覆盖或证据边界") or "").partition("｜")
        if strategy and row.get("维护状态") != "待复审" and why.strip() and outcome != "未执行":
            if kind == "仅缺实装" and outcome == "部分通过":
                return ("纳入", "补实装证据") if installed else ("待实装", why)
            if kind in ("待环境", "待规则"):
                return kind, why
        return "纳入", "补完业务路径" if kind == "待补路径" else "上轮未完成，核对原因"
    if strategy == "风险触发":
        return "未触发", row.get("触发条件") or "需补触发条件"
    if mode == "回归":
        return "纳入", "常规回归" if strategy else "未分策略，保留原号"
    return ("待复盘", "旧行未分策略") if not strategy else ("待筛选", "核对变更与相邻影响")


def proof_gaps(row):
    if row.get("维护状态") == "待复审" or row["本版记录"] in ("未验证", "未执行", "阻塞", "部分通过"):
        return True
    return row["本版记录"] == "通过" and any(
        not str(row.get(k) or "").strip() for k in ("实际操作路径", "已验证结果", "测试时间"))


def gap_hints(points):
    groups = {}
    for point in points:
        if point.get("规则状态") == "已下线":
            continue
        gap = re.sub(r"\s+", "", point.get("缺口") or "").rstrip("。.")
        if gap:
            groups.setdefault(gap, []).append(point)
        elif point.get("规则状态") == "待确认" or point.get("设计状态") in ("缺用例", "部分覆盖"):
            point["提示"].append("说明还需确认的规则或补测动作")
    for group in groups.values():
        if len({p.get("覆盖点") for p in group}) > 1:
            for point in group:
                point["提示"].append("多处缺口相同，核对是否共用同一条件")


def plan(a, points, cases, issues=None):
    """先对照全部关系，再限于本模块。空表、未启用、读取失败不能互相冒充。"""
    linked = points is not None
    if not linked and any(row.get("主覆盖点") or row.get("相关覆盖点") for row in cases):
        die("有用例关联却找不到测试覆盖表，先核对目标和读取权限")
    by_id = index(CASE, cases)

    def relevant(row):
        return a.module in split_mods(row.get("模块") or "")

    selected = {n: row for n, row in by_id.items() if relevant(row)}
    include = set(numbers(a.include)) if a.include is not None else set()
    if include - set(selected):
        die(f"本模块找不到用例 {'、'.join(sorted(include - set(selected)))}")
    result = {"模块": a.module, "模式": a.mode, "目标版本": a.build or "", "覆盖表": "已启用" if linked else "未启用",
              "未归模块用例": [n for n, r in by_id.items() if not split_mods(r.get("模块") or "")],
              "覆盖点": [], "用例": []}
    split = {}
    for n, row in by_id.items():
        for source in split_mods(row.get("原用例", "")):
            split.setdefault(source, []).append(n)
    for n, row in selected.items():
        strategy = row.get("执行策略")
        if strategy and strategy not in ENUMS[CASE]["执行策略"]:
            die(f"用例 {n} 执行策略不明，请核对原表")
        action, reason = choose(row, a.mode, n in include, getattr(a, "installed", False))
        record = "未指定版本"
        if a.build:
            record = (row.get("结果") or "未验证") if row.get("测试版本") == a.build else "未验证"
        result["用例"].append({**row, "安排": action, "理由": reason, "本版记录": record,
                             "设计待核": design_gaps(row), "拆分用例": split.get(n, [])})
    current = {str(r["编号"]): r for r in result["用例"]}
    for point in reverse(points or [], cases):
        if not relevant(point):
            continue
        active = [n for n in split_mods(point["关联用例"]) if n in selected and selected[n].get("执行策略") != "已停用"]
        hints = []
        if point.get("规则状态") == "已下线":
            hints.append("核对旧入口和历史数据")
            if active:
                hints.append("仍有在用主用例")
        else:
            if point.get("规则状态") != "已明确":
                hints.append("规则待确认")
            elif not (point.get("规则依据") or "").strip():
                hints.append("缺规则依据")
            if not active:
                hints.append("缺主用例")
            elif point.get("设计状态") != "充分" or any(
                    current[n].get("维护状态") != "可用" or current[n]["设计待核"] for n in active):
                hints.append("设计待复审")
        missing = [cid for cid in active if proof_gaps(current[cid])] if a.build else []
        if missing:
            hints.append("本版缺完整实测")
        if any(current[cid]["本版记录"] == "有问题" for cid in active):
            hints.append("本版有问题")
        result["覆盖点"].append({**point, "在用主用例": active, "本版缺完整实测": missing, "提示": hints})
    gap_hints(result["覆盖点"])
    if getattr(a, "check", None):
        # 共用用例的主覆盖点可能属于另一模块。核下线状态须查全表，展示仍限本模块。
        result["收尾核对"] = check_round(a, current, index("Bug与优化", issues), points)
    if a.json:
        return print(json.dumps(result, ensure_ascii=False))
    if "收尾核对" in result:
        print(json.dumps(result["收尾核对"], ensure_ascii=False, indent=2))
    print(f"{a.module} · {a.mode} · 覆盖表{result['覆盖表']} · 目标版本 {a.build or '未指定'}。仅供复盘，不判充分或通过。")
    if result["未归模块用例"]:
        print("另有未归模块用例，请按原号核实归属 " + "、".join(result["未归模块用例"]))
    print(md(["编号", "覆盖点", "风险", "规则", "设计", "在用主用例", "提示", "缺口"],
             [[p.get("编号"), p.get("覆盖点", ""), p.get("风险等级", ""), p.get("规则状态", ""), p.get("设计状态", ""),
               ",".join(p["在用主用例"]), "、".join(p["提示"]), p.get("缺口", "")] for p in result["覆盖点"]]))
    cols = ["编号", "可复测用例", "主覆盖点", "复测优先级", "执行策略", "安排", "理由", "本版记录", "维护状态", "未覆盖或证据边界", "设计待核"]
    print(md(cols, [[r.get(c, "") for c in cols[:-1]] + ["、".join(r["设计待核"])] for r in result["用例"]]))
