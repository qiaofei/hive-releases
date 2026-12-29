"""深测的双端交付证据和只给原件的复核包。文件留在本地。"""
import hashlib
import json
import re
import tempfile
from pathlib import Path

from records_common import die
from test_matrix import check, choices, complete, facts, measured

STAGES = ("正常对照", "请求在途", "交付后记账前", "记账后回执前")
SIDES = ("甲", "乙")
FACTS = ("交付数", "记账数", "执行端", "两端所见", "观察期")
DIGEST = r"[0-9a-f]{64}"


def validate_rule(rule):
    if "联测" not in rule:
        return
    spec = rule["联测"]
    check(spec, "方式 甲 乙 中断点 观察秒 构建", nested="观察秒")
    if spec["方式"] not in ("同机双端", "双机") or spec["中断点"] not in STAGES:
        die("联测方式填同机双端或双机，中断点填 " + "、".join(STAGES))
    if spec["甲"].casefold() == spec["乙"].casefold() or not re.fullmatch(DIGEST, spec["构建"]):
        die("联测用两个账号别名，构建填同一受测包的 SHA-256")
    if type(spec["观察秒"]) is not int or spec["观察秒"] < 1:
        die("观察秒填正整数")
    if rule["风险"] != "高" or not set(FACTS) <= rule["判据"].keys():
        die("双端交付逐项列高风险，判据须含 " + "、".join(FACTS))
    expected = rule["判据"]
    actor = expected["执行端"]
    if actor not in SIDES or [expected[k] for k in FACTS] != ["1", "1", actor, actor + "/" + actor, "稳定"]:
        die("单次交付约定交付与记账各 1，执行端为甲或乙，两端所见同为该人，观察期稳定")


def endpoints(spec, pair, interface):
    check(pair, "甲 乙", nested="甲 乙")
    for side in SIDES:
        v = pair[side]
        check(v, "账号 主机 进程 目录 空间 构建 界面")
        if v["账号"] != spec[side] or v["界面"] != interface or v["构建"] != spec["构建"]:
            die("实际登录、两端界面与构建须和计划一致")
    a, b = pair["甲"], pair["乙"]
    same = a["主机"].casefold() == b["主机"].casefold()
    if same != (spec["方式"] == "同机双端") or a["空间"] != b["空间"]:
        die("同机进程不能证实双机，两个账号要在同一工作空间")
    if same and (a["进程"] == b["进程"] or a["目录"].casefold() == b["目录"].casefold()):
        die("同机联测须有不同进程和独立用户目录")


def trace(spec, data, observation):
    check(data, "场景 测试版本 对象 对照对象 终端 轨迹", nested="终端 轨迹")
    if data["场景"] != observation["编号"] or data["测试版本"] != observation["测试版本"]:
        die("联测原件的场景或测试版本不符")
    if data["对象"] == data["对照对象"]:
        die("对照要另用一个对象")
    endpoints(spec, data["终端"], observation.get("界面"))
    cut = spec["中断点"]
    stages = ["初始"] + ([] if cut == STAGES[0] else [cut]) + ["终态", "回看"]
    events = data["轨迹"]
    if not isinstance(events, list) or len(events) != len(stages):
        die("轨迹应为 " + "、".join(stages))
    previous = (-1, 0, 0)
    for stage, event in zip(stages, events):
        final = stage in ("终态", "回看")
        check(event, "阶段 对象 毫秒 交付数 记账数 依据" + (" 执行端 甲见 乙见" if final else ""),
              nested="毫秒 交付数 记账数")
        if event["阶段"] != stage or event["对象"] != data["对象"]:
            die("轨迹缺预定断点、顺序错误或混入了另一对象")
        values = (event["毫秒"], event["交付数"], event["记账数"])
        if not all(type(n) is int and n >= 0 for n in values) or values[0] <= previous[0]:
            die("毫秒应严格递增，累计数量填非负整数")
        if any(v < p for v, p in zip(values[1:], previous[1:])):
            die("累计交付和记账次数不能减少")
        previous = values
        _, delivered, booked = values
        if ((stage in ("初始", "请求在途") and (delivered or booked)) or
                (stage == "交付后记账前" and (not delivered or booked)) or
                (stage == "记账后回执前" and not (delivered and booked))):
            die("未到预定断点，保留局部证据或另开补测")
    settled, last = events[-2:]
    if last["毫秒"] - settled["毫秒"] < 1000 * spec["观察秒"]:
        die("未达到事前约定的终态观察时间")
    facts(observation.get("核对"))
    actual = {k: str(last[k]) for k in FACTS[:3]}
    actual["两端所见"] = last["甲见"] + "/" + last["乙见"]
    stable = all(settled[k] == last[k] for k in ("交付数", "记账数", "执行端", "甲见", "乙见"))
    actual["观察期"] = "稳定" if stable else "变化"
    if any(observation["核对"].get(k) != v for k, v in actual.items()):
        die("联测核对与原件的回看事实不符")
    return {"对象": data["对象"], "中断点": cut, "方式": spec["方式"],
            "观察毫秒": last["毫秒"] - settled["毫秒"], **actual}


def content(root, name):
    if not root or not isinstance(name, str) or not re.fullmatch(r"[\w-]{1,80}\.(?:json|txt|png)", name):
        die("原件须给 --evidence 目录及简单文件名，仅限 json、txt、png")
    file = root / name
    if root.is_symlink() or file.is_symlink() or not file.is_file() or not file.stat().st_size:
        die("原件须是非空普通文件，不接受链接：" + name)
    return file.read_bytes()


def attach(run, case, row, root, parse):
    if "原件" not in row:
        return
    choices(row["原件"], "原件")
    if row["结果"] in ("阻塞", "未执行"):
        die("没有执行时把缺口写在边界，不能附作实测原件")
    partial = row["结果"] == "部分通过" and "核对" not in row
    hashes = {}
    for name in row["原件"]:
        raw = content(root, name)
        if "联测" in case and not partial and not hashes:
            if not name.endswith(".json"):
                die("联测第一份原件要给轨迹 JSON")
            rule = next(r for r in run["矩阵"] if r["编号"] == case["规则"])
            row["联测核对"] = trace(rule["联测"], parse(raw), row)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    row["原件"] = hashes
    for c in run["场景"].values():
        for prev in c["尝试"]:
            if any(k in hashes and hashes[k] != v for k, v in prev.get("原件", {}).items()):
                die("同名证据内容冲突，须为不同原件分别命名")
            if c is not case and "联测核对" in row and "联测核对" in prev:
                if prev["联测核对"]["对象"] == row["联测核对"]["对象"]:
                    die("双端交付的各场景用独立对象，不能重复计算")


def packet(run):
    """按白名单重建复核材料。保留尝试次序，不给执行意见、预测、目标表或用例历史。"""
    if "矩阵" not in run:
        die("仅矩阵轮次支持复核包")
    cases = []
    originals = {}
    for case in run["场景"].values():
        if not case["尝试"]:
            die("所有场景先记录尝试，没执行的说明缺口")
        attempts = []
        for a in case["尝试"]:
            fields = {k: a[k] for k in ("时间", "实际角色", "实际环境", "身份依据", "界面", "操作", "原件") if k in a}
            if a["界面"] == "无":
                fields["缺口"] = a["边界"]
            for name, value in a.get("原件", {}).items():
                if originals.setdefault(name, value) != value:
                    die("同名证据内容冲突，须为不同原件分别命名")
            attempts.append(fields)
        cases.append({**{k: v for k, v in case.items() if k not in ("用例", "追加原因", "尝试")}, "尝试": attempts})
    data = {k: run[k] for k in ("轮次号", "测试版本", "构建依据", "范围")}
    rules = [{k: v for k, v in r.items() if k not in ("用例", "追加原因")} for r in run["矩阵"]]
    raw = json.dumps(dict(data, 矩阵=rules, 场景=cases), ensure_ascii=False, sort_keys=True, indent=2).encode()
    return raw, originals


def checked(root, name, expected):
    data = content(root, name)
    if hashlib.sha256(data).hexdigest() != expected:
        die("原件已改变，请恢复原件：" + name)
    return data


def export(run, root, target):
    raw, originals = packet(run)
    if not originals:
        die("没有已锁定原件，先用 record --evidence 记录")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / "原件"
        staging.mkdir(mode=0o700)
        for name, digest in originals.items():
            data = checked(root, name, digest)
            with (staging / name).open("xb") as f:
                f.write(data)
            (staging / name).chmod(0o400)
        target.mkdir(mode=0o700)
        staging.rename(target / "原件")
        with (target / "清单.json").open("xb") as f:
            f.write(raw)
        (target / "清单.json").chmod(0o400)
    print(hashlib.sha256(raw).hexdigest())


def verify(folder, digest, parse):
    """复核者只需拿到包和另交的摘要，不读执行者目录。"""
    raw = content(folder, "清单.json")
    if hashlib.sha256(raw).hexdigest() != digest:
        die("清单摘要不符，先核对复核包版本")
    files = folder / "原件"
    try:
        cases = parse(raw)["场景"]
        hashes = {k: v for c in cases for a in c["尝试"] for k, v in a.get("原件", {}).items()}
    except (AttributeError, KeyError, TypeError):
        die("复核包清单格式不符")
    if (not hashes or files.is_symlink() or {f.name for f in folder.iterdir()} != {"清单.json", "原件"}
            or {f.name for f in files.iterdir()} != set(hashes)):
        die("复核包文件与清单不符")
    for name, value in hashes.items():
        checked(files, name, value)
    print(f"已核对清单及 {len(hashes)} 份原件")


def assess(run, review, result):
    """同一份原件逐项独立判断。复核有异议时只能收窄建议。"""
    independent = review.get("独立复核") == "是"
    if "判读" not in review:
        if independent and any("联测" in c or any("原件" in a for a in c["尝试"]) for c in run["场景"].values()):
            die("联测或已锁定原件的独立复核须交判读")
        return []
    if not independent:
        die("自核不能代交独立判读")
    item = review["判读"]
    check(item, "摘要 复核人 逐项", nested="逐项")
    raw, originals = packet(run)
    if not originals or item["复核人"] != review["复核人"] or item["摘要"] != hashlib.sha256(raw).hexdigest():
        die("缺原件、复核人或清单摘要不符，追加或重测后应重新复核")
    decisions = item["逐项"]
    if not isinstance(decisions, dict) or decisions.keys() != run["场景"].keys():
        die("判读应逐项覆盖本轮场景")
    gaps = []
    for code, entry in decisions.items():
        case = run["场景"][code]
        check(entry, "判断 理由", "原件")
        verdict = entry["判断"]
        if verdict not in ("符合", "差异", "未定"):
            die("判断填符合、差异或未定")
        state = result(case)
        attempt = next(a for a in reversed(case["尝试"]) if a["结果"] == state)
        if verdict != "未定" or "原件" in entry:
            if entry.get("原件") not in attempt.get("原件", {}):
                die("判读须引用决定本项结果的尝试原件：" + code)
        expected = "未定"
        if state == "有问题":
            expected = "差异"
        elif measured(case, attempt) and complete(run, case, attempt):
            expected = "符合"
        if verdict != expected:
            gaps.append(code)
    return gaps


def missing_stages(run):
    """只提醒同一目标和端型没列的时机，不能把它们算作已测。"""
    groups = {}
    for rule in run.get("矩阵", []):
        spec = rule.get("联测")
        if spec:
            key = (rule["目标"], spec["方式"], spec["甲"], spec["乙"], spec["构建"])
            groups.setdefault(key, set()).add(spec["中断点"])
    for (goal, mode, a, b, _), planned in groups.items():
        missing = [k for k in STAGES if k not in planned]
        if missing:
            yield f"联测尚未列入　{goal}　{mode}　{a} / {b}　" + "、".join(missing)
