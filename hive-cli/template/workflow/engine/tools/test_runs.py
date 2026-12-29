#!/usr/bin/env python3
"""tester 的本地轮次和脱敏报告。只有 init / sync 写飞书，目标须显式指定。"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

import test_evidence as proof
import test_matrix as matrix
from pm_delivery import has_proof, independent_people, pass_reference, supports_pass
from test_matrix import check
from records_common import ENUMS, die

RESULTS = ENUMS["测试用例"]["结果"]
TYPES = ("探索", "回归", "复测", "验收", "稳定性")
DECISIONS = ("建议暂缓", "证据不足", "仅复测", "建议签收本范围")
PLAN = "标题 类型 模块 所属版本 测试版本 构建依据 发起人 基线"
CASE = "编号 目标 预期 环境 账号 样本"
OBS = "编号 测试版本 结果 操作 所见 证据"
REVIEW = "复核人 复核说明 主要风险 下一步"
ID = r"T[0-9]{8}-[a-f0-9]{12}"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def base_id(url):
    match = re.fullmatch(r"https://[^/]+/base/([a-zA-Z0-9]+)(?:[/?#].*)?", url)
    if not match:
        die("请给完整的 https://…/base/… 链接")
    return match[1]


def add_cases(run, cases, extra=False):
    deep = "矩阵" in run
    if deep:
        cases = matrix.add_rules(run, cases, extra)
        rules = {r["编号"]: r for r in run["矩阵"]}
        for rule in rules.values():
            proof.validate_rule(rule)
    if not isinstance(cases, list) or not cases:
        die("场景要给非空数组")
    for c in cases:
        check(c, CASE + (" 追加原因" if extra else ""), "用例 规则 状态 时序 模块" if deep else "用例")
        key = c["编号"]
        if not re.fullmatch(r"[\w.-]{1,40}", key) or key in run["场景"]:
            die(f"场景编号不合法或重复：{key}")
        if "用例" in c and not re.fullmatch(r"[1-9][0-9]*", c["用例"]):
            die("用例填表里已有的数字编号")
        if deep and "联测" in rules[c["规则"]]:
            c["联测"] = rules[c["规则"]]["联测"]["中断点"]
        run["场景"][key] = dict(c, 尝试=[])


def start(plan, base, directory=None):
    deep = isinstance(plan, dict) and "矩阵" in plan
    if isinstance(plan, dict) and "审查" in plan:
        die("计划里的「审查」已移除，请删去这一项")
    check(plan, PLAN + (" 范围 矩阵" if deep else " 场景"), "需求 上轮 实装核实" + (" 探查" if deep else ""),
          "范围 矩阵 场景 探查")
    if plan.get("实装核实", "否") not in ("是", "否"):
        die("实装核实填是或否")
    if plan["类型"] not in TYPES:
        die("类型只认 " + "、".join(TYPES))
    if "上轮" in plan and not re.fullmatch(ID, plan["上轮"]):
        die("上轮填轮次号")
    if plan["类型"] == "验收" and not plan.get("需求"):
        die("验收要有需求编号")
    if "需求" in plan and not re.fullmatch(r"NO\.[0-9]+(,NO\.[0-9]+)*", plan["需求"]):
        die("需求填 NO.001 这样的编号，多个用逗号分隔")
    stamp = now()
    rid = "T" + stamp[:10].replace("-", "") + "-" + uuid.uuid4().hex[:12]
    run = dict(plan, 轮次号=rid, 开始=stamp, 场景={}, 目标表=base, 状态="执行中")
    if deep:
        run.update(矩阵=[], 待回查=[])
        if "上轮" in plan and directory is not None:
            previous = load_run(directory / plan["上轮"])
            run["待回查"] = matrix.carry(previous, base)
    add_cases(run, plan["矩阵" if deep else "场景"])
    return run


def pass_evidence(run, row):
    return (all(matrix.substantive(run[k]) and has_proof(run[k], delivery=True) for k in ("测试版本", "构建依据"))
            and supports_pass(row.get("所见", ""))
            and matrix.substantive(row["证据"]) and pass_reference(row["证据"], attached="矩阵" in run and row.get("原件")))


def record(run, rows, evidence=None):
    if not rows:
        die("缺少尝试记录")
    for row in rows if isinstance(rows, list) else [rows]:
        extra = matrix.OBS if "矩阵" in run else "执行人"
        check(row, OBS, "界面 边界 Bug 尝试号 " + extra, "核对 原件")
        c = run["场景"].get(row["编号"])
        if c is None or row["测试版本"] != run["测试版本"]:
            die("场景不在清单或测试版本不一致，换包要另起一轮")
        result = row["结果"]
        if result not in RESULTS:
            die("结果只认 " + "、".join(RESULTS))
        if result == "通过" and (row.get("界面") != "实装" or run.get("实装核实") != "是"):
            die("通过要核实实装界面，源码、替身、接口最多部分通过")
        if result == "通过" and not pass_evidence(run, row):
            die("通过要有测试版本、构建依据和实际证据（带编号的原件、文件名或链接），所见不能与通过矛盾，缺证请写明边界")
        if result != "通过" and not row.get("边界"):
            die("没通过要写边界或原因")
        if "Bug" in row and not re.fullmatch(r"\d+(,\d+)*", row["Bug"]):
            die("Bug 填数字编号，多个用逗号分隔")
        if "矩阵" in run:
            proof.attach(run, c, row, evidence, parse)
            matrix.observe(run, c, row)
        for prev in c["尝试"]:
            if row == {k: v for k, v in prev.items() if k != "时间"}:
                break  # 断点后重放同一批
            if row.get("尝试号") and prev.get("尝试号") == row["尝试号"]:
                die("同一尝试号已有不同结果")
        else:
            if result == "未执行" and any(a["结果"] != "未执行" for a in c["尝试"]):
                die("已有执行记录，不能改回未执行")
            c["尝试"].append(dict(row, 时间=now()))


def result(c):
    attempts = c["尝试"]
    if not attempts:
        return "待执行"
    # 同版失败后再过仍不稳定，保存两次原件。
    if any(a["结果"] == "有问题" for a in attempts):
        return "有问题"
    return attempts[-1]["结果"]


def totals(run):
    statuses = [result(c) for c in run["场景"].values()]
    return {"计划": len(statuses), **{s: statuses.count(s) for s in (*RESULTS, "待执行")}}


def executors(run):
    """每次尝试分别核对。普通轮次省略执行人时沿用原来的发起人。"""
    return {a.get("执行人", run.get("发起人", "")) for c in run["场景"].values() for a in c["尝试"]}


def finish(run, review):
    extra = matrix.REVIEW if "矩阵" in run else ""
    check(review, REVIEW, "建议 独立复核 " + extra, "预测 回查 挑战 判读")
    if review.get("独立复核", "否") not in ("是", "否"):
        die("独立复核填是或否")
    counts = totals(run)
    if counts["待执行"]:
        die("清单未对齐，未执行的也要 record 并给出原因")
    if review.get("独立复核") == "是":
        if not matrix.substantive(review["复核说明"]):
            die("独立复核要写实际复核说明，自查填否")
        if not independent_people(review["复核人"], executors(run)):
            die("请核对复核人和执行人，执行人不能独立复核自己的结果")
    gaps = []
    if "矩阵" in run:
        matrix.review_round(run, review)
        gaps = proof.assess(run, review, result)
        if any(item["场景"] in gaps and item["状态"] != "待验证" for item in review.get("回查", [])):
            die("回查引用的场景有复核分歧，先留待验证")
    decision = ("建议暂缓" if counts["有问题"] else
                "证据不足" if counts["通过"] != counts["计划"] else
                "仅复测" if run["类型"] == "复测" else
                "建议签收本范围" if review.get("独立复核") == "是" else "证据不足")
    # 升级前记录的通过可能只有占位词，续跑时保留记录，不据此建议签收。
    if decision in ("仅复测", "建议签收本范围") and any(not pass_evidence(run, c["尝试"][-1]) for c in run["场景"].values()):
        decision = "证据不足"
    if decision == "建议签收本范围":
        if not has_proof(review["复核说明"]) or review.get("挑战", {}).get("结论", "已有保护") != "已有保护":
            decision = "证据不足"
    if gaps and decision != "建议暂缓":
        decision = "证据不足"
    allowed = {decision} if counts["有问题"] else {"建议暂缓", "证据不足", decision}
    if review.get("建议", decision) not in allowed:
        die("复核不能扩大结论")
    review.setdefault("独立复核", "否")
    if gaps:
        run["复核分歧"] = gaps
    run.update(建议=decision, 结束=now(), 状态="已收尾")
    run.update(review)


def report(run):
    lines = [f'{run["轮次号"]}　{run["标题"]}', ""]
    for k in ("状态 类型 模块 所属版本 测试版本 构建依据 实装核实 基线 需求 上轮 发起人 开始 结束 建议 独立复核 " + REVIEW).split():
        if k in run:
            lines.append(f'{k}　{run[k]}')
    lines += ["", "　".join(f"{k} {v}" for k, v in totals(run).items())]
    if "矩阵" in run:
        lines.extend(proof.missing_stages(run))
        if "复核分歧" in run:
            lines.append("复核分歧　" + "、".join(run["复核分歧"]))
        lines += matrix.matrix_report(run, result)
    for c in run["场景"].values():
        lines += ["", f'【{result(c)}】{c["编号"]}　{c["目标"]}']
        for row in [c] + c["尝试"]:
            for k, v in row.items():
                if k not in ("编号", "目标", "尝试", "测试版本"):
                    lines.append(f"  {k}　{matrix.display(v)}")
    return "\n".join(lines) + "\n"


def save(path, text):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def parse(raw):
    def unique(pairs):
        row = dict(pairs)
        if len(row) != len(pairs):
            die("JSON 有重复列，请确认判据与实测原件")
        return row

    return json.loads(raw, object_pairs_hook=unique)


def read(path):
    return parse(Path(path).read_text(encoding="utf-8"))


def load_run(root, *, require_checksum=False):
    run = read(root / "run.json")
    if not isinstance(run, dict) or run.get("轮次号") != root.name:
        die("轮次号和目录不符")
    checksum = run.pop("校验", None)
    if require_checksum and not checksum:
        die(f"{root.name} 缺轮次校验，请核实原件")
    if (checksum or "矩阵" in run) and hashlib.sha256(json.dumps(run, sort_keys=True).encode()).hexdigest() != checksum:
        die(f"{root.name} 本地记录已被修改，请恢复原件")
    return run


def pending(directory):
    """只核本机回执，停在上传、回读或用例写入时都能找回。"""
    found = 0
    for root in sorted(directory.iterdir()):
        if not re.fullmatch(ID, root.name) or not (root / "run.json").is_file():
            continue
        run = load_run(root)
        if not run["目标表"]:
            continue
        receipt = root / ".receipt"
        digest = hashlib.sha256(report(run).encode()).hexdigest()
        todo = []
        if not receipt.exists() or read(receipt).get("verified") != digest:
            todo.append("轮次待核对")
        if (root / ".cases-pending").exists():
            todo.append("用例待核对，带 --cases")
        if todo:
            found += 1
            print(f'{root.name} {run["标题"]} · {" · ".join(todo)}')
    print(f"本机待同步 {found} 轮")


def index_round(root, run, *, starting=False, syncing=None):
    """Record only a pointer and counts in the originating project, never samples or credentials."""
    import task_docs
    try:
        out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"],
                             capture_output=True, timeout=5, text=True, check=True)
        checkout, common = (Path(p).resolve() for p in out.stdout.splitlines())
        if not (checkout / "workflow/config.toml").is_file():
            print("未定位到 Hive 项目，轮次未登记进总览，请保留原目录。", file=sys.stderr)
            return
        main = common.parent
        path = task_docs.regular_path(main.with_name(main.name + ".wt") / ".state/.work-tests" / (root.name + ".json"))
        if not starting and not path.exists():
            print("本仓未登记此轮次，未更新总览，请核对开测项目。", file=sys.stderr)
            return
        old = {}
        if path.exists():
            old = read(path)
            if (type(old.get("schema")) is not int or old["schema"] != 1
                    or old["folder"] != str(root) or old["id"] != root.name):
                raise ValueError("轮次登记不一致")
        if syncing is None:
            syncing = old.get("sync_pending", False)
        totals_now = totals(run)
        counts = " · ".join(f"{k} {n}" for k, n in totals_now.items() if n)
        data = dict(schema=1, id=root.name, folder=str(root), at=now(), phase=run["状态"], counts=counts,
                    kind=run["类型"], refs=run.get("需求", ""), issues=any(totals_now.get(k) for k in ("有问题", "阻塞")),
                    sync_pending=syncing or (root / ".cases-pending").exists())
        if re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", run.get("测试版本", "")):
            data.update(candidate=run["测试版本"], decision=run.get("建议", ""),
                        proof=hashlib.sha256((root / "run.json").read_bytes()).hexdigest())
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        task_docs.replace_bytes(path, json.dumps(data, ensure_ascii=False).encode())
    except subprocess.CalledProcessError:
        print("未定位到项目，轮次未登记进总览，请保留原目录。", file=sys.stderr)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError, SystemExit, subprocess.TimeoutExpired):
        print("轮次已保留，未能更新工作总览，请用原轮次目录核实。", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    preview = sub.add_parser("preview", help="只看规则和组合，不创建轮次、不读写表")
    preview.add_argument("json", type=Path)
    probe = sub.add_parser("probe", help="按工作目标生成可追溯的探查问题，不读写表")
    probe.add_argument("json", type=Path)
    verify = sub.add_parser("verify", help="独立核对复核包，不读轮次目录")
    verify.add_argument("directory", type=Path)
    verify.add_argument("digest", help="packet 打印的清单 SHA-256")
    for cmd in ("init", "start", "add", "record", "packet", "show", "finish", "sync", "pending"):
        q = sub.add_parser(cmd)
        if cmd != "init":
            q.add_argument("directory", type=Path, help="start / pending 给工作目录，其他给该轮目录")
        if cmd in ("start", "record", "add", "finish"):
            q.add_argument("json", type=Path)
        if cmd in ("record", "packet"):
            q.add_argument("--evidence", type=Path, required=cmd == "packet", help="本地已脱敏原件目录")
        if cmd == "packet":
            q.add_argument("output", type=Path, help="给独立复核者的新目录")
        if cmd == "sync":
            q.add_argument("--cases", action="store_true", help="收尾后更新计划里明确关联的已有测试用例")
        if cmd in ("init", "start", "sync"):
            q.add_argument("--base", required=cmd != "start", type=base_id)
    a = p.parse_args()
    if a.action == "probe":
        return print("\n".join(matrix.probe_report(read(a.json))))
    if a.action == "verify":
        return proof.verify(a.directory, a.digest, parse)
    if a.action == "preview":
        run = start(read(a.json), None)
        run.update(轮次号="预览", 状态="未开测")
        return print(report(run), end="")
    if a.action == "init":
        from run_lark import init
        return init(a.base)
    root = a.directory.resolve()
    if a.action == "pending":
        return pending(root)
    if a.action == "start":
        run = start(read(a.json), a.base, root)
        root = root / run["轮次号"]
        root.mkdir(parents=True, mode=0o700)
    elif not re.fullmatch(ID, root.name) or not (root / "run.json").is_file():
        die("要给 start 打印的轮次目录")
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if a.action != "start":
            run = load_run(root)
        if a.action == "show":
            return print(report(run), end="")
        if a.action == "packet":
            return proof.export(run, a.evidence, a.output)
        if a.action == "sync":
            if run["目标表"] != a.base:
                die("目标表与开测时不同，不写。纯本地轮次不发布")
            from run_lark import sync, update_cases
            cases_pending = root / ".cases-pending"
            if a.cases:
                if "结束" not in run or not any(c.get("用例") for c in run["场景"].values()):
                    die("收尾且计划已关联用例才能回写用例")
                save(cases_pending, run["轮次号"])
            index_round(root, run, syncing=True)
            sync(a.base, run, root)
            if a.cases:
                update_cases(a.base, run)
                cases_pending.unlink()
            index_round(root, run, syncing=False)
            return
        if run["状态"] == "已收尾":
            die("已收尾，复测请开新轮次")
        if a.action == "record":
            record(run, read(a.json), a.evidence)
        elif a.action == "add":
            add_cases(run, read(a.json), extra=True)
        elif a.action == "finish":
            finish(run, read(a.json))
        run["校验"] = hashlib.sha256(json.dumps(run, sort_keys=True).encode()).hexdigest()
        save(root / "run.json", json.dumps(run, ensure_ascii=False, indent=2))
        save(root / "报告.txt", report(run))
        index_round(root, run, starting=a.action == "start")
        print(root if a.action == "start" else totals(run))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        die(str(exc))
