"""深测的范围、组合、取证和跨轮回查。只处理本地轮次，不读产品或远端。"""
from itertools import combinations, product
from math import prod
import re

from records_common import die

AXES = ("角色", "状态", "数据", "时序", "模块", "环境")
RULE = "编号 目标 依据 损失 风险 预期 反例 对照 判据 维度"
OBS = "执行人 实际角色 实际环境 身份依据 核对 反查 对照结果 补测 疑问 原件"
REVIEW = "预测 回查 挑战 无预测原因 判读"
MAX_COMBINATIONS = 4096


def check(row, required, optional="", nested=""):
    if not isinstance(row, dict):
        die("要给 JSON 对象")
    extra = row.keys() - set((required + " " + optional).split())
    if extra:
        die("不认的列：" + "、".join(sorted(extra)))
    for k in set(required.split()) | row.keys():
        if k in nested.split() and k in row:
            continue
        v = row.get(k)
        if not isinstance(v, str) or not v.strip() or len(v) > 1000:
            die(f"「{k}」要填 1–1000 字文本")
        row[k] = v.strip()


def choices(values, label):
    if (not isinstance(values, list) or not values or
            not all(isinstance(v, str) and v == v.strip() and 0 < len(v) <= 1000 for v in values)
            or len(set(values)) != len(values)):
        die(f"「{label}」要给非空、无重复的文本数组")


def facts(data):
    if not isinstance(data, dict) or not data:
        die("判据和核对用非空的「检查项→值」对象")
    for name, value in data.items():
        if (not name.strip() or name != name.strip() or len(name) > 80 or not isinstance(value, str)
                or not value.strip() or value != value.strip() or len(value) > 1000):
            die("核对项名称最多 80 字，值填 1–1000 字文本，两端不留空格")


def pairwise(rows):
    """先过滤不可行组合，再覆盖所有仍可行的维度值对。并列时取原顺序。"""
    pairs = [set(combinations(enumerate(row), 2)) for row in rows]
    remaining = {}
    for i, group in enumerate(pairs):
        for pair in group:
            remaining.setdefault(pair, []).append(i)
    scores = list(map(len, pairs))
    selected = []
    while remaining:
        best = scores.index(max(scores))
        selected.append(rows[best])
        for pair in pairs[best]:
            for i in remaining.pop(pair, ()):
                scores[i] -= 1
    return selected


def expand(rule):
    axes = rule["维度"]
    if not isinstance(axes, dict) or set(axes) != set(AXES):
        die("维度要列全 " + "、".join(AXES))
    for name in AXES:
        choices(axes[name], name)
    size = prod(len(v) for v in axes.values())
    if size > MAX_COMBINATIONS:
        die(f"一条规则超过 {MAX_COMBINATIONS} 种组合，请按业务分支拆开，不自动丢弃组合")
    rows = list(product(*(axes[name] for name in AXES)))
    excluded = rule.get("排除", [])
    if not isinstance(excluded, list):
        die("排除要给数组")
    for entry in excluded:
        check(entry, "条件 理由", nested="条件")
        condition = entry["条件"]
        if (not isinstance(condition, dict) or not condition or
                any(k not in axes or v not in axes[k] for k, v in condition.items())):
            die("排除条件要用已声明的维度和取值")
        tests = [(AXES.index(k), v) for k, v in condition.items()]
        rest = [row for row in rows if not all(row[i] == v for i, v in tests)]
        if not rest or len(rest) == len(rows):
            die("排除条件重复或排除了整条规则")
        rows = rest
    selected = rows if rule["风险"] == "高" else pairwise(rows)
    rule.update(原组合=size, 可行=len(rows), 入选=len(selected))
    return selected


def probes(goals):
    """从业务目标提出待验证的问题。独立选样后再跑，不推断规则或测试结果。"""
    if not isinstance(goals, list) or not goals:
        die("探查要给非空目标数组")
    questions = {}
    for g in goals:
        check(g, "编号 目标 动作 决定 入口 来源 状态", nested="状态")
        choices(g["状态"], "状态")
        code = g["编号"]
        if len(g["状态"]) < 2 or not re.fullmatch(r"[\w-]{1,24}", code) or code in questions:
            die("探查编号须唯一，状态按顺序至少列出两步")
        action, view, source = g["动作"], g["入口"], g["来源"]
        items = {
            "在途": f"第一次{action}还没返回就重复触发。按同一意图核{source}和下游份数，再正常办另一件。",
            "失联": f"{source}已产生结果，{view}没收到回执。按原提示不改内容再试，另测重开后换人接手。是否重复{action}？",
            "退场": f"办完后按同一 ID 对照{source}和{view}的条目及总数。未办和重办的另一件是否还在？",
            "旁观": f"同级第三人既非发起人也非经办人。对照本人负责、本人交出、团队共享和指定给他人的事项，{view}分别显示什么？",
            "撤销": f"撤销、换人后从旧页面继续。旧经办人会据{view}重复办理吗？从{source}核实际后果。",
        }
        for i, (a, b) in enumerate(zip(g["状态"], g["状态"][1:]), 1):
            items["阶段" + str(i)] = f"停在「{a}」，尚未到「{b}」。仅看{view}会误判吗？取{source}对照已到下一步的对象。"
        questions[code] = {code + "." + key: (g["目标"], g["决定"], question) for key, question in items.items()}
    return {key: value for group in questions.values() for key, value in group.items()}


def probe_report(goals, rules=()):
    questions = probes(goals)
    used = {}
    for rule in rules:
        key = rule.get("探查点")
        if not key:
            continue
        if key not in questions or questions[key][0] != rule["目标"]:
            die("探查点不存在或目标不符：" + key)
        used.setdefault(key, []).append(rule["编号"])
    lines = ["探查问题（仅列选样去向，未选的风险仍未知，关联规则不代表已测）"]
    for key, (goal, decision, question) in questions.items():
        dest = "、".join(used.get(key, [])) or "未选"
        lines.append(f"{key}　{dest}　{goal}　{decision}　{question}")
    return lines


def add_rules(run, rules, extra=False):
    if not isinstance(rules, list) or not rules:
        die("矩阵要给非空规则数组")
    choices(run["范围"], "范围")
    known = {r["编号"] for r in run["矩阵"]}
    cases = []
    for rule in rules:
        if isinstance(rule, dict) and "清点" in rule:
            die("规则里的「清点」已移除，请删去这一项，按原判据照常核对")
        check(rule, RULE + (" 追加原因" if extra else ""), "排除 用例 联测 探查点", "维度 排除 判据 联测")
        code = rule["编号"]
        if not re.fullmatch(r"[\w.-]{1,32}", code) or code in known:
            die(f"规则编号不合法或重复：{code}")
        known.add(code)
        if rule["风险"] not in ("高", "常规"):
            die("风险填高或常规")
        facts(rule["判据"])
        if not extra and rule["目标"] not in run["范围"]:
            die("规则目标未在范围列出：" + rule["目标"])
        for i, row in enumerate(expand(rule), 1):
            role, state, sample, timing, module, env = row
            case = {k: rule[k] for k in ("目标", "预期", "用例", "追加原因") if k in rule}
            cases.append(dict(case, 编号=f"{code}-{i:03}", 规则=code, 账号=role, 状态=state,
                              样本=sample, 时序=timing, 模块=module, 环境=env))
        run["矩阵"].append(rule)
    missing = set(run["范围"]) - {r["目标"] for r in run["矩阵"]}
    if missing:
        die("范围内缺规则，缺资源也要保留场景：" + "、".join(sorted(missing)))
    if "探查" in run or any("探查点" in r for r in rules):
        probe_report(run.get("探查"), run["矩阵"])
    return cases


def discrepancies(rule, obs):
    actual = obs.get("核对", {})
    return [f"{k} 应为 {v}，实见 {actual[k]}" for k, v in rule["判据"].items()
            if k in actual and v != actual[k]] + (["对照不符"] if obs.get("对照结果") == "不符" else [])


def substantive(text):
    return text.casefold() not in {"", "-", "无", "暂无", "未核", "未取得", "未核实", "待补", "未知", "n/a", "none"}


def measured(case, obs):
    return (obs["结果"] in ("通过", "部分通过", "有问题") and obs["界面"] in ("实装", "源码", "测试包")
            and ("联测" not in case or "联测核对" in obs)
            and obs["实际角色"] == case["账号"] and obs["实际环境"] == case["环境"]
            and all(substantive(obs.get(k, "")) for k in ("身份依据", "反查", "证据", "执行人"))
            and obs.get("对照结果") in ("一致", "不符")
            and "疑问" not in obs)


def observe(run, case, row):
    state = row["结果"]
    rule = next(r for r in run["矩阵"] if r["编号"] == case["规则"])
    if "执行人" not in row or row.get("界面") not in ("实装", "源码", "测试包", "接口", "集成", "单元", "模拟", "无"):
        die("写执行人，界面填实装、源码、测试包、接口、集成、单元、模拟或无")
    if state != "通过" and "补测" not in row:
        die("未通过的写补测办法")
    if state != "有问题" and "Bug" in row:
        die("只有已证实的问题能关联 Bug")
    if state in ("阻塞", "未执行"):
        if row["界面"] != "无" or row.keys() & {"核对", "对照结果", "反查"}:
            die("阻塞或未执行填界面无，已有局部证据请单记")
        return
    if row["界面"] == "无" or not {"实际角色", "实际环境", "身份依据"} <= row.keys():
        die("实测或局部证据要写实际角色、实际环境和身份依据")
    if row.get("对照结果", "未核") not in ("一致", "不符", "未核"):
        die("对照结果填一致、不符或未核")
    if "核对" in row:
        facts(row["核对"])
        if row["核对"].keys() - rule["判据"].keys():
            die("核对项不在预先写定的判据里")
    mismatch = discrepancies(rule, row)
    if state in ("通过", "有问题"):
        if not measured(case, row):
            die("须按计划角色、环境实走并独立反查、核对对照，疑问和局部证据不能定案")
        if state == "通过" and row.get("核对") != rule["判据"]:
            die("通过必须逐项核对全部判据且完全相符")
        if (state == "有问题") != bool(mismatch):
            die("问题要有判据差异或对照不符，差异不能判通过")
    elif mismatch and measured(case, row):
        die("实测差异要记有问题，规则仍有疑义请写疑问")


def carry(previous, base):
    if previous.get("目标表") != base or previous.get("状态") != "已收尾":
        die("上轮须同表且已收尾，纯本地轮次也要匹配")
    unresolved = {r["编号"] for r in previous.get("回查", []) if r["状态"] == "待验证"}
    keep = [p for p in previous.get("待回查", []) if p["编号"] in unresolved]
    return keep + [dict(p, 来源=previous["轮次号"]) for p in previous.get("预测", [])]


def review_round(run, review):
    challenge = review.get("挑战")
    check(challenge, "场景 受影响人 损失 其他解释 最小验证 结论")
    if challenge["场景"] not in run["场景"] or challenge["结论"] not in ("规则疑问", "待验证", "已有保护"):
        die("挑战要指回本轮场景，结论填规则疑问、待验证或已有保护")
    predictions, checked = review.get("预测"), review.get("回查", [])
    if not isinstance(predictions, list) or len(predictions) > 3 or not isinstance(checked, list):
        die("预测填至多三项的数组，回查填数组")
    if bool(predictions) == ("无预测原因" in review):
        die("仅在预测为空时写无预测原因")
    pending = {p["编号"] for p in run["待回查"]}
    known = pending.copy()
    for item in predictions:
        check(item, "编号 场景 假设 依据 其他解释 证伪办法 建议")
        code = item["编号"]
        if not re.fullmatch(r"[\w.-]{1,40}", code) or code in known or item["场景"] not in run["场景"]:
            die("预测编号不能重复，场景须在本轮")
        known.add(code)
    for item in checked:
        check(item, "编号 场景 状态 证据")
        c = run["场景"].get(item["场景"])
        if item["编号"] not in pending or not c or item["状态"] not in ("已证实", "已排除", "待验证"):
            die("回查须指向一条上轮预测与本轮场景，状态填已证实、已排除或待验证")
        pending.remove(item["编号"])
        if item["状态"] != "待验证":
            obs = c["尝试"][-1]
            if not measured(c, obs) or (obs["结果"] != "有问题" and not complete(run, c, obs)):
                die("未实测或关键证据不全，回查留待验证")
            if item["状态"] == "已排除" and any(a["结果"] == "有问题" for a in c["尝试"]):
                die("未实测不能定案，有异常或缺判据不能排除")
    if pending:
        die("上轮预测逐项回查，没验证的也要保留：" + "、".join(sorted(pending)))


def complete(run, case, obs):
    rule = next(r for r in run["矩阵"] if r["编号"] == case["规则"])
    return obs.get("核对") == rule["判据"] and obs.get("对照结果") == "一致"


def describe(fields):
    return "　".join(f"{k} {display(v)}" for k, v in fields.items())


def display(value):
    if isinstance(value, dict):
        return describe(value)
    if isinstance(value, list):
        return "、".join(map(display, value))
    return str(value)


def matrix_report(run, result):
    cases = list(run["场景"].values())
    by_id = {r["编号"]: r for r in run["矩阵"]}

    def evidence(c):
        state = result(c)
        return next((a for a in reversed(c["尝试"]) if a["结果"] == state), {})

    def exercised(c):
        obs = evidence(c)
        return obs and measured(c, obs) and (obs["结果"] == "有问题" or complete(run, c, obs))

    done = {c["编号"] for c in cases if exercised(c)}

    def summary(group):
        counts = dict(计划=len(group), 实测=0, 实装通过=0, 有问题=0, 仅局部=0, 阻塞=0, 未执行=0, 待执行=0)
        for c in group:
            state = result(c)
            if state in ("阻塞", "未执行", "待执行"):
                counts[state] += 1
            elif c["编号"] in done:
                counts["实测"] += 1
                counts["有问题"] += state == "有问题"
                counts["实装通过"] += state == "通过"
            else:
                counts["仅局部"] += 1
        return describe(counts)

    note = "实测含源码端和已证实的异常，实装通过另计"
    if any(a.get("界面") == "测试包" for c in cases for a in c["尝试"]):
        note = "实测含测试包、源码端和已证实的异常，实装通过另计"
    lines = ["", f"一、事前范围与追加（{note}）"]
    for risk in ("高", "常规"):
        group = [c for c in cases if "追加原因" not in c and by_id[c["规则"]]["风险"] == risk]
        lines.append(f"事前{risk}风险　" + summary(group))
    lines.append("追加探索　" + summary([c for c in cases if "追加原因" in c]))
    lines += ["", "二、缺口与差异"]
    for axis, key in zip(AXES, ("账号", "状态", "样本", "时序", "模块", "环境")):
        missing = {c[key] for c in cases} - {c[key] for c in cases if c["编号"] in done}
        if missing:
            lines.append(f"{axis}尚无实测　" + "、".join(sorted(missing)))
    for c in cases:
        if result(c) == "通过":
            continue
        rule = by_id[c["规则"]]
        obs = evidence(c)
        lines.append(f'{c["编号"]}　{result(c)}　{obs.get("界面", "无")}　{obs.get("边界", "未采证")}　'
                     f'损失 {rule["损失"]}　补测 {obs.get("补测", rule["反例"])}')
        if "疑问" in obs:
            lines.append("  规则疑问　" + obs["疑问"])
        lines.extend("  " + d for d in discrepancies(rule, obs))
        if obs and result(c) == "部分通过":
            missing = rule["判据"].keys() - obs.get("核对", {}).keys()
            if missing:
                lines.append("  缺判据 " + "、".join(sorted(missing)))
    lines += ["", "三、业务挑战、预测与回查"]
    if "判读" in run:
        lines.append("独立判读　" + run["判读"]["摘要"])
        for code, decision in run["判读"]["逐项"].items():
            lines.append("  " + code + "　" + describe(decision))
    if "挑战" in run:
        lines.append("需求照做仍可能受损　" + describe(run["挑战"]))
    for p in run.get("预测", []):
        lines.append("预测　" + describe(p))
    if "无预测原因" in run:
        lines.append("无预测原因　" + run["无预测原因"])
    for p in run["待回查"]:
        lines.append("原预测　" + describe(p))
    for item in run.get("回查", []):
        lines.append("回查　" + describe(item))
    lines += ["", "四、规则与取样（常规仅覆盖可行值对，未选的多项组合没有结论）"]
    if "探查" in run:
        lines.extend(probe_report(run["探查"], run["矩阵"]))
    for code, rule in by_id.items():
        lines.append(f'{code}　{rule["风险"]}风险　{rule["目标"]}　原组合 {rule["原组合"]}　可行 {rule["可行"]}　入选 {rule["入选"]}')
        lines.append("  " + summary([c for c in cases if c["规则"] == code]))
        for k in ("依据", "损失", "预期", "反例", "对照", "判据", "联测", "维度", "排除", "追加原因"):
            if k in rule:
                lines.append(f"  {k}　{display(rule[k])}")
    lines += ["", "五、逐项证据"]
    return lines
