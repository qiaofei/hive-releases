#!/usr/bin/env python3
"""按一条需求已核过的原件推导下一步。纯本地；读写需求行由 needs-lark.py 负责。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from lark_common import plain
from records_common import die, split_mods


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def pr_id(url):
    """按站点、仓、编号认同一个 PR。非标准历史链接保留原样。"""
    match = re.fullmatch(r"https?://([\w.-]+(?::\d+)?/[\w.-]+/[\w.-]+)/pull/([1-9]\d*)(?:[/?#]\S*)?", url, re.I)
    return (match[1].casefold(), match[2]) if match else url


def lines(s):
    return [x.strip() for x in plain(s).splitlines() if x.strip()]


def items(col, s):
    return split_mods(plain(s)) if col == "任务" else lines(s)


def append_unique(col, old, additions):
    key = pr_id if col == "PR" else str
    seen = {key(x) for x in items(col, old)}
    values = [plain(old).strip()] if plain(old).strip() else []
    for x in items(col, additions):
        if key(x) not in seen:
            seen.add(key(x))
            values.append(x)
    return ("," if col == "任务" else "\n").join(values)


def distinct(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        die("核对材料里有重复键，请核对任务和场景")
    return data


def fields(data, allowed):
    if not isinstance(data, dict):
        die("核对材料要用 JSON 对象")
    extra = data.keys() - set(allowed.split())
    if extra:
        die("核对材料里不认的列：" + "、".join(sorted(extra)))


def text(data, key):
    s = data.get(key, "")
    if not isinstance(s, str) or len(s.splitlines()) > 1 or len(s) > 1000:
        die(f"「{key}」请给一行脱敏原件引用或短说明")
    return s.strip()


# 引用不能拿待办、撤回或缺证说明充数。旧行中出现缺口只能降低结论。
MISSING = re.compile(r"(?:未能?|待|无法)(?:执行|覆盖|测试|验证|交付|合入|合并|装包|装入|安装|核实|复核)"
                     r"|缺(?:少)?(?:账号|账户|环境|样本|证据|原件|包)|(?:账号|账户|环境|样本|证据|原件)(?:缺失|不足)")
REVERTED = re.compile(r"已(?:经)?(?:回退|回滚|撤回|撤销)|^(?:回退|回滚)(?:\W|$)")
EMPTY = {"", "无", "未知", "待核", "待补", "暂无", "未核", "未取得", "自查", "n/a", "-", "?", "未合", "待合", "未交", "待交"}
# 只认整栏的占位词和结论，避免把「初测未通过，复测见录像 B」当作本轮失败。
NO_PROOF = re.compile(r"(?:(?:暂无|无|没有|未提供|待补)(?:证据|原件)|(?:证据|原件)待补|"
                      r"(?:复测|测试|验证|回归|验收|复核)?(?:失败|[未没不]通过|[未没]过|有问题)|fail(?:ed)?|none|null|no evidence)")
# 交付和合入须有可定位的报告或提交。仅有“已完成”或 PR 链接不够。
REVISION = re.compile(r"[\w./-]+@[\w.-]+|(?<![a-z\d])[a-f\d]{7,64}(?![a-z\d])", re.I)


def usable(value, *, history=False):
    # 明确回退可作退出本轮的理由，不能作现行交付依据。
    entry = value.strip().casefold().rstrip("。.")
    return (entry not in EMPTY and not NO_PROOF.fullmatch(entry) and not MISSING.search(value)
            and (history or not REVERTED.search(value)))


# 引号里是界面上的原文，如「待复核」，不是测的人的结论。
QUOTED = re.compile(r"「[^」]*」|“[^”]*”")
# 说测试本身没做的话。界面上不会这么写，放在引号里也算。
TESTS = "(?:测试|用例|复测|回归|实测)"
UNDONE = re.compile(
    r"(?:未能?|没有?|无法|没法|尚未)(?:能|实际|真的|真正|来得及)*"
    rf"(?:(?:执行|运行|跑)(?:过|完|了|任何|全部)*(?:{TESTS}|验证|验收)|(?:进行|完成|做)(?:过|完|了|任何|全部)*{TESTS})"
    r"|(?:^|[，。；、,;\s])(?:未能?|没有?|无法|没法)(?:能|实际)*(?:执行|运行|跑|测试?|验证)(?:过|到|成|了)?(?=$|[，。；、,;）)\s])"
    r"|(?:没有?|未)能?[测跑][过到成]|[只仅]是?[读看查][了过]?(?:一遍)?代码|缺少?(?:测试)?环境(?!变量)|环境(?:缺失|不足)")
# hive 交回时写在最上面的那行，是它自己的交付记录，谁也还没测。
DELIVERED = re.compile(r"Hive [0-9a-f]{16}(?: · |$)")


def proven(value):
    """表里那格验收证据算不算测过：空的、占位的、写着没测到的都不算。「已撤回」多半是业务状态，不在这里拦。"""
    return not (DELIVERED.match(value) or UNDONE.search(value)) and usable(QUOTED.sub("", value), history=True)


def tested(row):
    """这条需求有没有人测过：证据站得住，也写了谁测的。"""
    return proven(plain(row.get("验收证据")).strip()) and bool(plain(row.get("复核人")).strip())


# 只在观测中略去明确的业务状态。不能用「单据已撤回」盖住同一栏的「截图已撤回」。
BUSINESS_STATE = re.compile(r"(?:(?:单据|合同|申请|审批|订单|消息|通知|邮件|邀请|预约|工单|请求|定时任务)"
                            r"(?:\s*[@#a-z0-9._/-]+)?\s*(?:的?状态(?:为|是|变为))?|(?:界面|页面)显示)"
                            r"\s*[「“]?(?:已(?:经)?(?:撤回|撤销)|待复核|未执行)", re.I)
SOURCE = r"(?:截图|图|录屏|录像|视频|日志|报告|记录|原件|附件|清单)"
LABEL = r"\s*[#：:]?\s*(?:[a-z0-9][a-z0-9_.-]*|[一二三四五六七八九十]+)"
# 产品核对可直接指向定稿的具体行或页。定位明确的原件也可能仍待补。
LOCATOR = re.compile(
    rf"{SOURCE}{LABEL}|(?:用例|场景|步骤){LABEL}\s*{SOURCE}|T\d{{8}}-[a-f0-9]{{12}}/[\w.-]+"
    r"|(?:定稿|原文|文档|设计稿|需求表|报告|日志|清单)\s*第\s*(?:[1-9]\d*|[一二三四五六七八九十]+)\s*[行页段节条]"
    r"|https?://[^\s，。]+|[\w.-]+\.(?:log|txt|md|jsonl?|csv|html?|pdf|png|jpe?g|webp|gif|mp4|mov|webm)(?![a-z0-9])", re.I)
ARTIFACT = rf"(?:本轮|本次|附件)?(?:实测|测试|验证|复测)?(?:证据(?:{LABEL})?|{SOURCE}|{LOCATOR.pattern})"
ABSENT = re.compile(rf"(?:暂无|没有|无|缺少|未提供|待补){ARTIFACT}|{ARTIFACT}\s*(?:待补|未提供|已丢失|缺失|未上传)", re.I)
CASE = re.compile(rf"^(?:本次|当前|本轮)?(?:测试)?(?:用例|场景|case){LABEL}\s*", re.I)
ROUND = r"(?:本次|当前|本轮)?(?:复测|实测|测试|验证|回归|验收|复核)?(?:的?结果)?\s*"
FAILURE = re.compile(ROUND + rf"(?:尚?未通过|不通过|失败|有问题|fail(?:ed)?)了?(?=$|\s|详见|见|{ARTIFACT})", re.I)
NOT_RUN = re.compile(ROUND + r"(?:" + MISSING.pattern + r")")
VERDICT = re.compile(ROUND + r"(?:已?通过|已完成|已验证|已复核|pass(?:ed)?|ok)", re.I)


def observation_text(value):
    # 只改用于判定的副本，验收记录保留原话。
    return BUSINESS_STATE.sub("状态", value)


def consistent(value, *, failed=False):
    # 不把「审批未通过」「初测未通过，复测符合约定」当作本轮失败。失败实证只可支持有问题。
    for part in re.split(r"[，,。；;：:！!（(]", value):
        part = CASE.sub("", part.strip().rstrip("."))
        if ABSENT.fullmatch(part) or NOT_RUN.match(part) or (not failed and FAILURE.match(part)):
            return False
    return True


def supports_pass(seen):
    # 所见可以直接摘录界面状态，原件另核。只拦本轮未执行等结论，不在业务句中搜索「未执行」。
    value = observation_text(seen.strip())
    return value in {"已撤回", "已撤销"} or (bool(value) and not REVERTED.search(value) and consistent(value))


def observed(value, *, delivery=False, failed=False):
    ref = value if delivery else observation_text(value)
    return usable(ref) and consistent(ref, failed=failed)


def has_proof(value, *, delivery=False, failed=False):
    # 构建、版本、装入凭据一律核回退。即使确有问题，单写结论也不算原件。
    entry = value.strip().rstrip("。.!！")
    return (observed(value, delivery=delivery, failed=failed)
            and not VERDICT.fullmatch(entry) and not FAILURE.fullmatch(entry))


def pass_reference(value, *, attached=False):
    """矩阵轮次可另附原件并核摘要，其余通过项须给出脱敏引用。"""
    return has_proof(value) and bool(attached or LOCATOR.search(value))


def independent_people(reviewer, executors):
    """核对每次实际执行人，也兼容手填的多人名单。"""
    def names(entries):
        return {name.strip().casefold() for entry in entries for name in re.split("[,，、;；/／]", entry)}

    reviewers, testers = names([reviewer]), names(executors)
    unknown = {"本人", "自己", "自核"}
    return bool(testers and reviewers.isdisjoint(testers)
                and all(name not in unknown and usable(name) for name in reviewers | testers))


def gap_text(data):
    gap = text(data, "缺口")
    return "" if gap.casefold() in ("无", "n/a", "-") else gap


def reference(data, key, *, commit=False):
    value = text(data, key)
    if not has_proof(value, delivery=True):
        return ""
    if commit or key in ("交付", "合入"):
        return value if REVISION.search(value) and isinstance(pr_id(value), str) else ""
    if key == "装入依据" and not isinstance(pr_id(value), str):
        return ""
    return value


def load(file, directory, base=""):
    try:
        raw = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8")
        data = json.loads(raw, object_pairs_hook=distinct)
        fields(data, "编号 需求 验收场景 任务 历史任务 历史PR 构建 装入依据 验收 轮次场景")
        if directory:
            import test_runs
            root = Path(directory)
            if not re.fullmatch(test_runs.ID, root.name):
                die("请给 test_runs.py start 打印的轮次目录")
            run = test_runs.load_run(root, require_checksum=True)
            if base and run.get("目标表") and run["目标表"] != base:
                die("轮次属于另一份表，请核对原件和目标")
            if "验收" in data:
                die("给了 --run 就只用轮次原件，不同时给「验收」")
            data["验收"] = from_run(run, data)
            data["轮次所属版本"] = run["所属版本"]
            data["轮次摘要"] = digest(run)
        elif "轮次场景" in data:
            die("给了「轮次场景」还要带 --run <轮次目录>")
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        die(f"核对材料或轮次原件读不了：{e}")


def from_run(run, data):
    """只读该 NO 明确对应的场景。保留同轮失败，不把整轮建议当成覆盖证明。"""
    import test_runs
    if data.get("编号") not in run.get("需求", "").split(","):
        die("轮次没有这条需求，请核对编号")
    link = data.get("轮次场景")
    if not isinstance(link, dict) or not link:
        die("请用「轮次场景」把需求原场景逐条指到轮次里的场景编号")
    checks, used = {}, set()
    for goal, ids in link.items():
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in run["场景"] for i in ids):
            die(f"「{goal}」请给轮次里已有的场景编号数组")
        if used.intersection(ids):
            die(f"「{goal}」重复引用同一个轮次场景，请逐项核对覆盖")
        used.update(ids)
        bad, passed, missing = [], [], []
        for i in dict.fromkeys(ids):
            case = run["场景"][i]
            result = test_runs.result(case)
            # 通过只认最后一次尝试。失败保留所有实证，不让后一次通过抹掉原失败。
            candidates = case["尝试"][-1:] if result == "通过" else case["尝试"]
            attempts = [a for a in candidates if a["结果"] == result and a.get("界面") == "实装"
                        and a["编号"] == i and a["测试版本"] == run["测试版本"]
                        and all(a.get(k, "").strip() for k in ("操作", "所见"))
                        and (test_runs.pass_evidence(run, a) if result == "通过" else has_proof(a.get("证据", ""), failed=result == "有问题"))]
            if attempts and result == "有问题":
                bugs = sorted({a["Bug"] for a in attempts if a.get("Bug")})
                bad.append(i + (" bug " + ",".join(bugs) if bugs else ""))
            elif attempts and result == "通过":
                passed.append(i)
            else:
                missing.append(i)
        # 分开保存。同一目标下一个子场景实证失败、另一个未执行，不能相互抹掉。
        refs = bad + passed
        checks[goal] = {"结果": "有问题" if bad else "未覆盖" if missing else "通过",
                        "证据": run["轮次号"] + "/" + ",".join(refs) if refs else "",
                        "缺口": run["轮次号"] + "/" + ", ".join(i + " 未覆盖" for i in missing) if missing else ""}
    out = {k: run.get(k, "") for k in ("类型", "测试版本", "实装核实", "建议", "独立复核", "复核人", "复核说明")}
    out["复核说明"] = " ".join(out["复核说明"].split())
    if run["构建依据"].strip() != text(data, "装入依据"):
        out["实装核实"] = "否"
    if run["状态"] != "已收尾" or any(test_runs.result(c) != "通过" for c in run["场景"].values()):
        out["建议"] = "证据不足"
    return dict(out, 场景=checks, 执行人="、".join(sorted(test_runs.executors(run))))


def acceptance(data, goals):
    """返回下一步、各场景可复查的结论、独立复核人。缺少实证不能报失败或建议签收。"""
    review = data["验收"]
    fields(review, "类型 测试版本 实装核实 场景 独立复核 复核人 复核说明 建议 执行人")
    if text(review, "类型") != "验收" or text(review, "测试版本") != data["构建"] or text(review, "实装核实") != "是":
        return "补证据", "需要当前实装构建的验收原件", ""
    checks = review.get("场景", {})
    if not isinstance(checks, dict) or checks.keys() - set(goals):
        die("请按需求行的「验收场景」原文逐行对应，额外发现另记")
    if not goals or len(set(goals)) != len(goals):
        return "待核对", "验收场景为空或重复", ""
    results, notes = [], []
    for goal in goals:
        case = checks.get(goal, {})
        fields(case, "结果 证据 缺口")
        proof, gap = text(case, "证据"), gap_text(case)
        result = text(case, "结果")
        supported = (not gap and pass_reference(proof)) if result == "通过" else has_proof(proof, failed=result == "有问题")
        if not supported:
            result = "未覆盖"
        results.append(result)
        notes.append(" ".join(filter(None, [f"{goal} → {result}", proof, gap])))
    reviewer, tester = (text(review, k) for k in ("复核人", "执行人"))
    detail = text(review, "复核说明")
    independent = (text(review, "独立复核") == "是" and has_proof(detail)
                   and independent_people(reviewer, [tester]))
    if independent:
        notes.append(f"{reviewer} 复核 {detail}")
    elif detail and not has_proof(detail):
        notes.append(f"复核待核 · {detail}")
    if "有问题" in results:
        phase = "验收未过"
    elif set(results) != {"通过"} or MISSING.search(observation_text(detail)):
        phase = "补证据"
    elif not independent:
        phase = "待复核"
    else:
        phase = "等人收" if text(review, "建议") == "建议签收本范围" else "补证据"
    return phase, " · ".join(notes), reviewer if independent else ""


NEXT = {"进行中": "PM 跟缺项", "阻塞": "PM 核实阻塞是否解除", "等合并": "按授权等合，先别测", "等装入": "核实各端装入目标构建",
        "待核对": "PM 对照范围和交付原件", "等测试": "确认合回装上后交测试负责人测原场景", "补证据": "等待补充条件，测试负责人补缺口，先别验收",
        "待复核": "请独立复核人核原件", "等人收": "测过了，产品经理对照原需求验收，人看过说过了也行", "验收未过": "保留失败，确认修复范围后重开",
        "已验收": "验收决定已记录", "不做": "已明确不做"}
PENDING = ("等合并", "等装入", "待核对", "补证据", "待复核")
CHECKING = ("待测试", "待验收")  # 做完了还没收的两个状态：待测试是测试负责人的，待验收是测过了、产品经理的
RENAMED = {"等验收": "等测试"}  # 15.17.0 之前写进进度的叫法，读到照新的说
STAMP = re.compile(r"^\d{4}-\d\d-\d\d 交付核对 · ([^ ]+) · (.+) 〔([a-f0-9]{20})〕$")


def scope(row):
    return (plain(row.get("编号")), plain(row.get("需求")).strip(), lines(row.get("验收场景")),
            sorted(set(items("任务", row.get("任务")))))


SIGNOFF = "delivery-v4"
OLD_SIGNOFF = ("delivery-v2", "delivery-v3")


def stamp(row, phase, summary, *, signoff=SIGNOFF):
    # 旧版允许占位或缺失原件，只让尚未签收的建议失效。
    schema = signoff if phase == "等人收" else "delivery-v2"
    return digest([schema, scope(row), sorted({str(pr_id(x)) for x in lines(row.get("PR"))}),
                   *(plain(row.get(k)) for k in ("版本", "排期", "负责人", "模块", "来源", "前置", "状态", "验收证据", "复核人")),
                   plain(row.get("还差什么")) if phase == "等人收" else "", phase, summary])


def last(row):
    return next((s for s in reversed(lines(row.get("进度"))) if re.match(r"^\d{4}-\d\d-\d\d 交付核对 · ", s)), "")


def current(row, line, *, signoff=SIGNOFF):
    m = STAMP.fullmatch(line)
    if m and (m[1] in NEXT or m[1] in RENAMED) and m[3] == stamp(row, m[1], m[2], signoff=signoff):
        return RENAMED.get(m[1], m[1])
    return ""


def altered(row, line):
    """核到「等人收」之后，行又被改过。之后重开或退回重测过的不算，那是上一轮的核对。"""
    return bool(re.match(r"\S+ 交付核对 · 等人收 · ", line)) and " 上轮记录 · " not in plain(row.get("进度")).rpartition(line)[2]


def phase(row):
    """快照只读。版本摘要不查远端，过期和被改过的凭据不能提示签收。"""
    state = plain(row.get("状态"))
    if state not in CHECKING:
        return state
    line = last(row)
    if step := current(row, line):
        return step
    proof = plain(row.get("验收证据")).strip()
    proof = "" if DELIVERED.match(proof) else proof
    if proof and not proven(proof):
        return "补证据"
    if state == "待验收" and tested(row) and not altered(row, line):
        return "等人收"  # 证据和复核人都在才写得进「待验收」，就是测过了
    if line or proof or row.get("复核人") or len(scope(row)[3]) > 1:
        return "待核对"
    return "等测试"


def archive(row, day):
    before = " · ".join(plain(row[k]) for k in ("状态", "验收证据", "复核人") if row.get(k))
    return day + " 上轮记录 · " + " / ".join(before.splitlines())


def targets(task, links):
    """多 PR 逐条核目标，单 PR 或直接交付沿用一条提交依据。"""
    proof = task.get("合入", "")
    if not isinstance(proof, dict):
        if len(links) > 1 and proof:
            die("同一任务有多个 PR，请把「合入」按 PR 链接逐个给出")
        ref = reference(task, "合入")
        return [*links, ref], not ref
    known = {pr_id(link) for link in links}
    found = {}
    for link in proof:
        if pr_id(link) not in known or pr_id(link) in found:
            die(f"「合入」链接重复或不属于这项任务：{link}")
        found[pr_id(link)] = reference(proof, link, commit=True)
    refs = [found.get(pr_id(link)) for link in links]
    return [f"{link} {ref or '待合'}" for link, ref in zip(links, refs)], not refs or not all(refs)


def plan(row, data, day):
    """输入是 PM 从原件确认的整份活动任务清单。历史项不删，缺了旧项也不能默认为已撤下。"""
    key, title, goals, known = scope(row)
    if key != data.get("编号", "") or (key and not re.fullmatch(r"NO\.\d+", key)):
        die("核对材料要指向当前需求编号")
    if "需求" in data and text(data, "需求") != title or "验收场景" in data and lines(data["验收场景"]) != goals:
        die("核对材料与当前需求或验收场景不同，请先核对范围")
    tasks, history = data.get("任务"), data.get("历史任务", {})
    if not tasks or not isinstance(tasks, dict) or not isinstance(history, dict):
        die("缺少完整任务清单，分母待核")
    missing = set(known) - tasks.keys()
    if missing != history.keys() or any(not usable(text(history, k), history=True) for k in history):
        die("活动任务不全或历史项不符，请逐项说明「历史任务」的替代或撤下依据：" + "、".join(sorted(missing)))
    refs, prs, left, waiting, unknown = [], [], [], [], []
    for name, task in sorted(tasks.items()):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            die(f"任务要用完整短名：{name}")
        fields(task, "PR 交付 合入 缺口")
        links = task.get("PR", [])
        if not isinstance(links, list) or any(not isinstance(x, str) or isinstance(pr_id(x), str) for x in links):
            die(f"{name} 的 PR 要用完整 PR 链接数组")
        links = lines(append_unique("PR", "", "\n".join(links)))
        prs.extend(links)
        sent, gap = reference(task, "交付"), gap_text(task)
        commits, pending = targets(task, links)
        merged = task.get("合入", "")
        receipts = merged.values() if isinstance(merged, dict) else [merged]
        if REVERTED.search(text(task, "交付")) or any(REVERTED.search(v) for v in receipts):
            gap = gap or "已回退，需核对交付"
        if not sent or gap:
            left.append(name)
        elif pending:
            (waiting if links else unknown).append(name)
        refs.append(" ".join(filter(None, [name, gap or sent or "未交", *commits])))
    refs.extend(k + " 已退出本轮 " + history[k] for k in sorted(history))
    # 漏掉一项旧 PR 与确认它被替代是两件事。以完整仓库和号对账，历史仍留表里。
    unlisted = {pr_id(link) for link in lines(row.get("PR"))} - {pr_id(link) for link in prs}
    previous_prs = data.get("历史PR", {})
    if (not isinstance(previous_prs, dict) or len(previous_prs) != len(unlisted)
            or {pr_id(link) for link in previous_prs} != unlisted
            or any(not usable(text(previous_prs, link), history=True) for link in previous_prs)):
        die("请逐条核对原 PR，未纳入本轮的用「历史PR」写明替代或撤下依据")
    refs.extend(link + " 已退出本轮 " + previous_prs[link] for link in sorted(previous_prs))
    build, installed = reference(data, "构建"), reference(data, "装入依据")
    old = plain(row.get("状态"))
    evidence = reviewer = ""
    if left:
        step = "阻塞" if old == "阻塞" else "进行中"
    elif unknown:
        step = "待核对"
    elif waiting:
        step = "等合并"
    elif not (build and installed):
        step = "等装入"
    elif "验收" not in data:
        step = "等测试"
    elif "轮次所属版本" in data and row.get("版本") and data["轮次所属版本"] != plain(row["版本"]):
        step, evidence = "补证据", "轮次所属版本与当前需求不同，请核对本版验收原件"
    else:
        step, evidence, reviewer = acceptance(data, goals)
    state = step if step in ("进行中", "阻塞", "验收未过") else "待验收" if step == "等人收" else "待测试"
    if old == "阻塞" and not left:
        die("仍在阻塞，先核实已解除并恢复进行中")
    count = f"已交 {len(tasks) - len(left)}/{len(tasks)}"
    summary = " · ".join([count] + [label + "、".join(names) for names, label in
                                 [(left, "缺 "), (waiting, "待合 "), (unknown, "目标待核 ")] if names]
                         + refs + [x for x in (build, installed) if x])
    previous = last(row)
    verified = current(row, previous)
    legacy = not verified and any(current(row, previous, signoff=v) == "等人收" for v in OLD_SIGNOFF)
    if "验收" not in data and (verified or legacy) and STAMP.fullmatch(previous)[2] == summary:
        # 接手同一份交付不覆盖原件。旧建议要带原件按新规则核过才能恢复。
        return verified or "待核对", summary, plain(row.get("验收证据")), {}
    new = {"状态": state, "任务": append_unique("任务", row.get("任务"), ",".join(sorted(tasks))),
           "PR": append_unique("PR", row.get("PR"), "\n".join(prs))}
    saved_proof = row.get("验收证据") or row.get("复核人")
    if evidence or verified:
        new.update(验收证据=f"{build} · {evidence}" if evidence else "", 复核人=reviewer)
    elif saved_proof and step == "等测试":
        step = "待核对"  # 没法判断老项目证据是否仍适用，保留原件
    line = f"交付核对 · {step} · {summary} 〔{stamp({**row, **new}, step, summary)}〕"
    patch = {k: v for k, v in new.items() if v != plain(row.get(k))}
    if not patch and previous[11:] == line:
        return step, summary, evidence, {}
    if old not in ("阻塞", "进行中", *CHECKING):
        die(f"当前{old or '状态未定'}，保留原记录，先确认是否开工或重开")
    if step == "等人收":
        prior = {f"交付核对 · {step} · {summary} 〔{stamp({**row, **new}, step, summary, signoff=v)}〕" for v in OLD_SIGNOFF}
        history = {s[11:] for s in lines(row.get("进度"))}
        if line in history or (prior & history and not (legacy and not patch and previous[11:] in prior)):
            die("这份签收建议属于历史交付，请用重开后的验证原件")
    progress = [plain(row.get("进度")).rstrip()]
    if saved_proof and ("验收证据" in patch or "复核人" in patch):
        progress.append(archive(row, day))
    progress.append(day + " " + line)
    patch["进度"] = "\n".join(filter(None, progress))
    if step == "验收未过":
        patch["还差什么"] = "\n".join(filter(None, [plain(row.get("还差什么")), new["验收证据"]]))
    return step, summary, evidence, patch


def describe(step, summary, evidence):
    print(f"{step} · {summary}\n下一步 · {NEXT[step]}")
    if evidence:
        print(evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--run")
    args = parser.parse_args()
    data = load(args.file, args.run)
    local = {k: data.get(k) for k in ("编号", "需求", "验收场景")}
    describe(*plan(dict(local, 状态="进行中"), data, "")[:3])
