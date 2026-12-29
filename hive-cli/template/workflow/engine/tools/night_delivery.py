"""本班交件的合并提示。扫描时查原件，读报告时只用本机记录再核对停点。"""
from collections import Counter, defaultdict
import json
import re
import subprocess

import night_board as board
import night_choices as choices
import night_level as levels

UNKNOWN = "合之前先看一眼是不是原来那份"
CHANGED = "原行或验收约定变化"
MISSING = "原单已移出范围或无法核实"
CHECK = "还没合，合之前先看一眼"


def contract(item):
    kind, row = item["kind"], item["row"]
    # 交付才写任务、PR 和进度。状态按需求和 bug 各自的交付流程另核。
    fields = ("负责人 版本 排期 需求 模块 验收场景 前置 来源" if kind == "需求"
              else "归属 所属版本 原话 模块 处理去向 需求")
    return board.digest([kind, row.get("record_id"), row.get("编号"), item.get("prerequisites"),
                         *[row.get(k) for k in fields.split()]])


def proof(s, name, st):
    """wf 的人工 PR 出口核实过的那一份交付。旧票或接管后的任务不能补认。"""
    t, url, head = st["night"], st.get("night_pr"), st.get("pushed")
    if (st.get("night_history") or st["phase"] != "merged" or not t.get("contract")
            or t.get("binding") != s["binding"] or t.get("task") != name or not t.get("repository")
            or not t.get("into") or t["into"] != st.get("into") or st.get("branch") != "wf/" + name
            or not url or st.get("pr") != url or not re.fullmatch(re.escape(t["repository"]) + r"/pull/[1-9]\d*", url, re.I)
            or not head or head != (st.get("candidate") or {}).get("head")):
        return None
    return board.digest([t, url, head])


def issue(code, reason, **extra):
    return dict(code=code, reason=reason, **extra)


def held(s, name, job):
    """旧班没有 merge_holds，也可能把恢复参数和原话记在同一笔。只信独立确认。"""
    key = job["key"]
    if decision := s.get("merge_holds", {}).get(key):
        return decision
    confirmation = None
    for entry in reversed(s["journal"]):
        if entry.get("key") != key:
            continue
        if (entry["action"] == "restore-advice" and entry.get("task") == name
                and job.get("proof") and entry.get("proof") == job["proof"] and entry.get("head") == job.get("pushed")):
            confirmation = entry["decision"]
        if entry["action"] == "answer" and not entry.get("used") and entry.get("delivered", True):
            return None if confirmation == entry["decision"] else entry["decision"]


def withheld(job, decision):
    return issue("withheld", "答复已记录，保留合并阻塞。需本人明确恢复提示",
                 decision=decision, proof=job["proof"])


def reconcile(wf, s, tasks, running, work, ver, merged):
    """任务原件暂缺时仍用留存的交件核对原行。已回填、已否决的事实跨扫描保留。"""
    decisions = {}
    for name, job in tasks.items():
        if not job.get("pr") or merged.get(name) not in (None, "", "away"):
            continue
        item = work.get(job["key"])
        previous = s.get("deliveries", {}).get(name, {})
        current = check(wf, s, name, running.get(name), item, ver, merged.get(name), job)
        if current["code"] == "merge" and (decision := held(s, name, job)):
            current = withheld(job, decision)
        row = item["row"] if item else {}
        if previous.get("written") or row.get("任务") or row.get("PR"):
            current = dict(current, written=True)
        decisions[name] = current
    return decisions


def check(wf, s, name, st, item, ver, where, job):
    """真实变化要保留到人工复核，查询失败可以在下一轮重新查。"""
    t, url = (st or {}).get("night", {}), job["pr"]
    previous = s.get("deliveries", {}).get(name, {})
    if previous.get("expired"):
        return previous
    if not item:
        return issue("missing", MISSING, expired=True)
    row, kind = item["row"], item["kind"]
    if job.get("record") and row["record_id"] != job["record"]:
        return issue("contract", CHANGED, expired=True)
    bug = kind == "bug"
    state = board.one(row.get("处理状态" if bug else "状态"))
    if state in levels.FAILED and (state != job.get("status") or row.get("任务") or previous.get("written")):
        return issue("returned", levels.RETURNED, expired=True)
    if job.get("contract") and contract(item) != job["contract"]:
        return issue("contract", CHANGED, expired=True)
    task, link = (board.plain(row.get(k)).strip() for k in ("任务", "PR"))
    # 原行明确指向另一交件，即使本地原件暂缺或本版未定，也不能在旧值恢复后重新催合。
    if bug:
        number = url.rsplit("/", 1)[-1]
        same = (not link or link == url) and re.fullmatch(
            r"(?:[^/\s]+/)?" + re.escape(name) + r"\s*·\s*PR\s*#" + re.escape(number), task)
    else:
        same = task == name and link == url
    if (task or link or previous.get("written")) and not same:
        return issue("delivery", "重新核对任务和合入位置", expired=True)
    if not st:
        return issue("missing_task", "本机任务记录缺失，核对原交件")
    if not t.get("contract") or "status" not in t:
        return issue("legacy", "缺开工原件，核对原任务和提交")
    if bug and item.get("linked"):
        return issue("linked", item["reason"], expired=True)
    if not ver or ver != board.one(row.get("所属版本" if bug else "版本")) or item["action"] == "hold":
        return issue("scope", item["reason"])
    if where == "away":
        return issue("sync", levels.PULL)
    if (where is None or not job.get("proof") or proof(s, name, st) != job["proof"]
            or t["into"] != wf.target(s["branch"])):
        return issue("unverified", UNKNOWN)
    # 刚交付，原单尚未回填。
    if state == t["status"] and not task and not link:
        matches = item["action"] == "verify"
    else:
        matches = same and state == ("待验收" if bug else "待测试")
    if not matches:
        return issue("delivery", "重新核对任务和合入位置", expired=True)
    expected = dict(state="OPEN", isCrossRepository=False, baseRefName=t["into"],
                    headRefName=st["branch"], headRefOid=st["pushed"])
    try:
        view = subprocess.run(["gh", "pr", "view", url, "--json", ",".join(expected), "--repo", t["repository"]],
                              cwd=wf.MAIN, check=True, capture_output=True, text=True, timeout=30)
        current = json.loads(view.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        current = None
    if not isinstance(current, dict) or not expected.keys() <= current.keys():
        return issue("unverified", UNKNOWN, written=bool(task))
    if current != expected or current["isCrossRepository"] is not False:
        return issue("changed_pr", UNKNOWN, expired=True)
    return issue("merge", f"{levels.WAIT} {url}", written=bool(task), proof=job["proof"])


def barrier(s, key, record, name=None):
    if not s["active"] or s.get("failed") or s.get("level_broken") or s["scope"]["readonly"]:
        return issue("shift", CHECK)
    if why := choices.barrier(s, key, record):
        return issue("decision", why)
    if key in s["uncertain"] or key in s.get("invalidated", []):
        return issue("uncertain", CHECK)
    for h in s.get("handoffs", []):
        if h.get("broken") or (h.get("subject") in (key, name) and not h.get("verified")):
            ref = "/".join(filter(None, (h["request"], h.get("item"))))
            return issue("handoff", f"先核对交接原件 {ref}".strip(), request=h["request"], item=h.get("item"))


def visible(s, live, running, source):
    """报告中的判断绑定交件和当前班次。原任务丢失或换了提交，历史仍能读。"""
    result = {}
    for name, job in s["tasks"].items():
        if not job["pr"] or s.get("landed", {}).get(name) not in (None, "", "away"):
            continue
        key, record = job["key"], job.get("record")
        previous = s.get("deliveries", {}).get(name, {})
        # 交班撤下行动提示，已经核实的否决原因仍须交给接班人。
        if previous.get("expired") or (not s["active"] and previous and previous["code"] not in ("merge", "sync", "rescan")):
            result[name] = previous
            continue
        stop = barrier(s, key, record, name)
        t = running.get(name, {}).get("night", {})
        policy = levels.limit(s["policy"], s.get("level"))
        grant = policy.get("allowed", {}).get(key, {})
        named = grant.get("record") == record and grant.get("status") == t.get("grant_status")
        if not stop and not named and (policy.get("no_bugs") if key.startswith("bug:") else not policy.get("needs")):
            stop = issue("permission", CHECK)
        if not stop and not t:
            stop = issue("missing_task", "本机任务记录缺失，核对原交件")
        if not stop and not t.get("contract"):
            stop = issue("legacy", "缺开工原件，核对原任务和提交")
        if not stop and (not source or t.get("origin") != source):
            stop = issue("source", "检出、交付配置或仓库已变，核对原交件")
        if not stop and (not job.get("proof") or job["proof"] != live.get(name, {}).get("proof")):
            stop = issue("unverified", UNKNOWN)
        if not stop and previous.get("code") == "merge":
            if previous.get("proof") != job["proof"] or not s.get("last_read"):
                stop = issue("unverified", UNKNOWN)
            elif decision := held(s, name, job):
                stop = withheld(job, decision)
            else:
                stop = dict(previous, checked_at=s["last_read"])
        result[name] = stop or previous or issue("unverified", UNKNOWN)
    return result


def display(s, items):
    """保留 scan 和 status 相同的阻塞信息，不改用于动手前复核的 rev。"""
    for key, item in items.items():
        if item["reason"].startswith(levels.WAIT):  # 旧班只有一句提示，不能据此补认提交。
            why = item["reason"].replace(levels.WAIT, UNKNOWN, 1)
            items[key] = dict(item, action="hold", reason=why, blockers=[issue("legacy", why)])
        elif item.get("blockers"):
            record = item.get("record") or item.get("row", {}).get("record_id")
            if stop := barrier(s, key, record):
                items[key] = dict(item, blockers=[stop, *item["blockers"]])
    for name, decision in s["deliveries"].items():
        key = s["tasks"][name]["key"]
        if key in items:
            follow = decision["code"] in ("merge", "sync")
            items[key] = dict(items[key], action="follow" if follow else "hold", reason=decision["reason"],
                              blockers=[] if follow else [decision])
    return items


def group(s, todo):
    """只缩进唯一等待同一原行、同一交件的附行。保留每条编号和原文。"""
    counts = Counter(key for key, _ in todo)
    parents = {(job["key"], job.get("record"), name)
               for name, job in s["tasks"].items()
               if s.get("deliveries", {}).get(name, {}).get("code") == "merge" and counts[job["key"]] == 1}
    if not parents:
        return todo
    top, children = [], defaultdict(list)
    for key, text in todo:
        item = s["queue"].get(key, {})
        causes = item.get("blockers", [])
        if (len(causes) == 1 and causes[0]["code"] == "dependency" and counts[key] == 1
                and item.get("action") == "hold" and not barrier(s, key, item.get("record"))):
            cause = causes[0]
            if (cause["key"], cause["record"], cause["task"]) in parents:
                children[cause["key"]].append((key, "  " + text))
                continue
        top.append((key, text))
    return [line for entry in top for line in (entry, *children[entry[0]])]
