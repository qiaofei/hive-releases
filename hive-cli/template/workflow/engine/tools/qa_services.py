"""qa-inc 逐格核验服务。命令来自项目配置，卡只决定用哪几项。原始响应、日志和样本均不进账。"""
import json
import re
import subprocess
import tempfile
import time

import qa_card_review as review


REASONS = {
    "unavailable": "服务未就绪", "config": "配置不全", "permission": "无测试权限", "data": "测试数据不齐",
    "version": "版本不符", "revision": "服务和受测提交不符", "sample": "功能样本不符", "timeout": "超时",
    "rate_limited": "服务触发请求限流",
    "invalid": "探针回执无效", "failed": "探针执行失败", "undeclared": "未配置服务", "stopped": "受测应用中途退出",
}
TAG = re.compile(r"\[依赖服务[:：][ \t]*([^\]\n]*)\]")
NAME = r"[\w.-]{1,48}"


SOURCE_COMMANDS = ("prepare", "start", "ready", "stop", "cleanup")


def source_config(cfg, bb):
    """仅源码质检使用项目声明的整套起停命令。旧的局部覆盖不能把一个环节切回开发环境。"""
    app, setup = cfg.get("app", {}), cfg.get("setup", {})
    team = cfg.get("blackbox", {})
    if "source" not in team:
        if "source" in bb:
            raise SystemExit("✗ [blackbox.source] 需要写在项目 workflow/config.toml，不能只写在本机配置里")
        return app, setup
    spec = team["source"]
    if not isinstance(spec, dict) or set(spec) - {*SOURCE_COMMANDS, "ready_timeout_s", "unset_env"}:
        raise SystemExit("✗ [blackbox.source] 配置不正确，请核对源码测试环境命令")
    for name in SOURCE_COMMANDS:
        if not isinstance(spec.get(name), str) or not spec[name].strip():
            raise SystemExit(f"✗ [blackbox.source] {name} 要写非空命令，不能退回普通开发环境")
    seconds = spec.get("ready_timeout_s", app.get("ready_timeout_s", 60))
    if type(seconds) not in (int, float) or not 0 < seconds <= 3600:
        raise SystemExit("✗ [blackbox.source] ready_timeout_s 应大于 0，最多 3600 秒")
    unset = spec.get("unset_env", [])
    if not isinstance(unset, list) or any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in unset):
        raise SystemExit("✗ [blackbox.source] unset_env 要写环境变量名的列表")
    bb.update(source=spec, desktop_start=spec["start"], desktop_stop=spec["stop"])
    # 桌面端必须连向本次启动的服务。保留团队未指定的本机选项。
    desktop = {**bb.get("electron_env", {}), **team.get("electron_env", {})}
    bb["electron_env"] = {k: v for k, v in desktop.items() if k not in unset}
    # 项目把一项列为所有格必需，本机配置不能把它改成可选项。
    services = team.get("services", {})
    if isinstance(services, dict) and isinstance(bb.get("services"), dict):
        common = {k: v for k, v in services.items() if isinstance(v, dict) and v.get("always")}
        bb["services"] = {**bb["services"], **common}
    return ({**app, **{k: spec[k] for k in ("start", "ready", "stop")}, "ready_timeout_s": seconds},
            {**setup, "command": spec["prepare"], "cleanup": spec["cleanup"]})


def problems(bb):
    """只查配置，不运行任何项目命令。"""
    services = bb.get("services", {})
    for key in ("compare_startup", "direct_loopback"):
        if not isinstance(bb.get(key, False), bool):
            yield f"[blackbox] {key} 要写 true / false"
    if not isinstance(services, dict):
        yield "[blackbox.services] 要分服务写，每项一节"
        return
    for name, spec in services.items():
        head = f"[blackbox.services.{name}]"
        if not re.fullmatch(NAME, name) or not isinstance(spec, dict):
            yield "[blackbox.services] 名字只用中英文、数字、点、横线或下划线，下面写一节检查配置"
            continue
        if set(spec) - {"check", "expect", "version", "match_target", "repair", "watch", "timeout_s", "always", "modules", "keywords"}:
            yield f"{head} 有不认识的键，请核对服务检查配置"
        for key in ("check", "expect", "version", "watch", "repair"):
            if key in ("check", "expect") or key in spec:
                if not isinstance(spec.get(key), str) or not spec[key].strip():
                    yield f"{head} {key} 要写非空字符串"
        for key in ("match_target", "always"):
            if not isinstance(spec.get(key, False), bool):
                yield f"{head} {key} 要写 true / false"
        for key in ("modules", "keywords"):
            if not isinstance(spec.get(key, []), list) or any(not isinstance(s, str) or not s.strip() for s in spec.get(key, [])):
                yield f"{head} {key} 要写成非空字符串的列表"
        seconds = spec.get("timeout_s", 30)
        if type(seconds) not in (float, int) or not 0 < seconds <= 300:
            yield f"{head} timeout_s 要大于零，最多 300 秒"


def local_env(env, bb, wt=None):
    """只调整受测子进程。准备、启动和清理不能继承外层任务的工作库、副本或回写路径。"""
    if wt is not None and (bb.get("services") or bb.get("compare_startup") or bb.get("source")):
        outer = {"WF_ENV", "WF_DB", "WF_PORT", "WF_EVIDENCE", "PORT", "APP_TMP", "APP_PID"}
        outer.update(bb.get("source", {}).get("unset_env", []))
        env = {k: v for k, v in env.items() if k not in outer}
        env["WF_WORKTREE"] = str(wt)
    if not bb.get("direct_loopback"):
        return env
    hosts = [entry.strip() for key in ("no_proxy", "NO_PROXY") for entry in env.get(key, "").split(",") if entry.strip()]
    bypass = "*" if "*" in hosts else ",".join(dict.fromkeys([*hosts, "127.0.0.1", "localhost", "::1"]))
    return {**env, "NO_PROXY": bypass, "no_proxy": bypass}


def matches(word, text):
    """英文缩写按整词匹配，避免 mail 命中 AI。"""
    word = word.strip()
    if re.fullmatch(r"[A-Za-z0-9]+", word):
        return re.search(rf"\b{word}\b", text, re.I | re.A)
    return word.casefold() in text.casefold()


def tag_names(tag):
    """制卡检查和执行前解析共用同一套命名规则。无法识别的依赖仍要拦住。"""
    return {v.strip() if re.fullmatch(NAME, v.strip()) else "?" for v in re.split(r"[,，、]", tag)}


def dependencies(services, cards, leaves):
    """依赖取显式标签、项目配置的模块和用例关键词的并集。未声明的名字只能拦格，不能执行命令。"""
    bodies = review.cells(cards)
    homes = {name[:2]: name[3:-3] for name in cards}
    out = {}
    for key, leaf in leaves.items():
        text = bodies[key]
        names = {name for tag in TAG.findall(text) for name in tag_names(tag)}
        for name, spec in services.items():
            if (spec.get("always") or {homes.get(key[:2]), leaf.get("mod")}.intersection(spec.get("modules", []))
                    or any(matches(w, text) for w in spec.get("keywords", []))):
                names.add(name)
        out[key] = sorted(names)
    return out


def verdict(spec, rc, raw, sha, watch=False):
    """退出成功、回执明确、声明的版本与样本全部吻合才放行。只保留固定原因码。"""
    try:
        reply = json.loads(raw) if len(raw) <= 4096 else None
    except (ValueError, UnicodeError, RecursionError):
        reply = None
    if not isinstance(reply, dict):
        return "failed" if rc else "invalid"
    if reply.get("ok") is False:
        code = reply.get("reason")
        return code if isinstance(code, str) and code in REASONS else "unavailable"
    if rc or reply.get("ok") is not True:
        return "failed" if rc else "invalid"
    if spec.get("match_target") and reply.get("revision") != sha:
        return "revision"
    if "version" in spec and reply.get("version") != spec["version"]:
        return "version"
    if not watch and reply.get("sample") != spec["expect"]:
        return "sample"
    return ""


def run(group, rd, wt, env, sha, name, spec, stage, action, reason="", limit=None):
    """只给探针上下文。进程组跟随本轮收尾，输出用匿名临时文件，诊断不记命令和响应原文。"""
    if not spec:
        return "undeclared"
    args = {**env, "QA_TARGET_SHA": sha, "QA_SERVICE": name, "QA_PHASE": stage, "QA_REASON": reason}
    timeout = min(spec.get("timeout_s", 30), limit if limit is not None else 300)
    try:
        with tempfile.TemporaryFile() as output:
            with group(spec[action], rd, "服务检查 " + name, shell=True, cwd=wt, env=args, stdin=subprocess.DEVNULL,
                       stdout=output, stderr=subprocess.DEVNULL) as proc:
                rc = proc.wait(timeout=timeout)
            if action == "repair":
                return "failed" if rc else ""
            output.seek(0)
            return verdict(spec, rc, output.read(4097), sha, action == "watch")
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "failed"


class RequiredServiceLost(Exception):
    """会话运行中失去必备服务。退出进程组，按环境缺口结算。"""


class Gate:
    """一次受测应用生命周期内，先试功能，运行中可巡查，收尾再核。一次修复机会，一次补测机会。"""
    def __init__(self, services, sha, cards, leaves, book, save):
        self.services, self.sha, self.save = services, sha, save
        self.needs = dependencies(services, cards, leaves)
        self.cards, self.items = book["cards"], book["items"]
        # 同一条待定规则的候选要一起放行。只测了一半就判「全部未命中」会误报。
        self.groups = [{c["cell"] for c in item["candidates"]} & self.needs.keys() for item in self.items.values()]
        self.cross = next((n[:2] for n in cards if n.endswith("-cross-flows.md")), "")
        self.pending, self.incidents, self.chain = {}, {}, {}
        self.events, self.batches, self.sent = [], [], set()
        self.active = set()
        self.retried = self.interrupted = False
        self.previous, self.waiting = {}, False
        self.split, self.mark = [], review.digest([sha, self.cards, self.needs, services])
        self.on, self.lent, self.free, self.still = {}, [], set(), []  # on 这一场应用带着起的测试开关 · lent 没过的 [[服务, 它那一场的开关]…] · free 自己另备了起点的格，前一格断了也走得成 · still 上回在等、这回问过还没回来的，写法同 lent

    def fingerprint(self):
        return self.mark

    def required(self, keys):
        return sorted({s for k in keys for s in self.needs[k]})

    def check(self, name, stage, action="check", reason="", limit=None):
        spec = self.services.get(name)
        start = time.monotonic()
        problem = self.execute(name, spec, stage, action, reason, limit)
        self.events.append({"name": name, "phase": stage, "action": action, "result": problem or "ok",
                            "ms": round((time.monotonic() - start) * 1000)})
        return problem

    def blocked(self):
        direct = self.pending | self.incidents
        self.chain = {}
        while direct:
            gone = direct | self.chain
            self.chain.update({k: d for k, d in review.stranded(gone, self.cards, self.cross, self.items, self.free).items() if k in self.needs})
            for group in self.groups:
                if hit := sorted(group & (direct | self.chain).keys()):
                    self.chain.update({k: hit[0] for k in group - direct.keys() - self.chain.keys()})
            if len(gone) == len(direct) + len(self.chain):
                break
        return set(direct) | set(self.chain)

    def record(self):
        self.blocked()
        self.save({"sha": self.sha, "dependencies": self.needs, "events": self.events, "batches": self.batches,
                   "pending": self.pending, "quarantine": self.incidents, "chain": self.chain, "waiting": self.waiting,
                   "interrupted": self.interrupted, "split": self.split})

    def before(self):
        """上回在等的，卡、服务配置、提交都没变才算数。"""
        return self.previous if self.previous.get("id") == self.fingerprint() else {}

    def owed(self):
        """上回在等的 → [[服务, 它那一场的开关]…]，平常那一场是空的。同一样服务两种开法都要的各算各的：一头回来了，就去测那一头。"""
        was = self.before()
        return was.get("on") or [[s, {}] for s in was.get("failed", [])]

    def ways(self):
        """上回在等的服务里，另起的那一场才要的各是哪一种开法：要照着起应用来问，问在别的开法里，回来了也认不出。
        vain：问着是好的、真起了那一场又不行，重走过一回了，这个提交不再试。"""
        on = [x for _, x in self.owed() if x]
        if self.before().get("vain"):
            self.down([x for x in self.owed() if x[1]])
            return []
        return [x for i, x in enumerate(on) if x not in on[:i]]

    def ask(self, execute, on):
        self.execute = execute
        self.down([[s, x] for s, x in self.owed() if x == on and self.mend(s, "watch" in self.services.get(s, {}) and self.check(s, "waiting", "watch") or self.check(s, "waiting"))])

    def mend(self, name, problem):
        """没过、又配了修法的：修一次再核。修复脚本的退出码不是通过依据。环境每轮从头建，只有修得起来的服务，等着的那几轮也要修，不然永远回不来。"""
        if problem and self.services.get(name, {}).get("repair"):
            self.check(name, "repair", "repair", problem)
            problem = self.check(name, "recheck")
        return problem

    def down(self, names):
        """一项都没回来：整轮接着等，不重走别的格。"""
        self.still += names
        self.waiting = all(x in self.still for x in self.owed())
        self.record()

    def prepare(self, execute):
        self.execute = execute
        failed = {}
        owed = self.owed()
        first = {s for s, on in owed if not on}
        required = self.required(self.needs)
        common = {name for name in required if self.services.get(name, {}).get("always")}
        # 先过共用条件，再查上轮缺项。基础库都没起好时，不花钱试转写等业务样本。
        for name in sorted(required, key=lambda n: (n not in common, n not in first)):
            spec = self.services.get(name, {})
            problem = self.check(name, "waiting", "watch") if name in first and "watch" in spec else ""
            problem = self.mend(name, problem or self.check(name, "before"))
            if problem and name in common:
                problem = self.check(name, "recovery")
                self.retried = bool(problem)  # 没核过的服务不能被 recover 当成已通过
            if problem:
                failed[name] = problem
                if owed and all([s, on] in self.still or not on and s in failed for s, on in owed):
                    self.waiting = True  # 上次其余格已走完，等着的服务一项也没恢复
                if self.waiting or name in common:
                    break
        self.mark_pending(failed)
        self.record()
        return set(self.needs) - self.blocked()

    def mark_pending(self, failed):
        self.pending = {k: {s: failed[s] for s in names if s in failed} for k, names in self.needs.items()
                        if k not in self.sent and failed.keys() & set(names)}

    def recover(self):
        """健康部分走完后，只再查此前缺的服务。中途坏掉的证据不复活，也不重放有副作用的操作。"""
        if not self.pending or self.retried:
            return set()
        self.retried = True
        failed = {}
        for name in sorted({s for names in self.pending.values() for s in names}):
            if name in self.services and (problem := self.check(name, "recovery")):
                failed[name] = problem
            elif name not in self.services:
                failed[name] = "undeclared"
        self.mark_pending(failed)
        self.record()
        return set(self.needs) - self.sent - self.blocked()

    def start(self, keys):
        self.active = set(keys)
        self.sent.update(keys)
        self.batches.append(review.order(keys))
        self.record()

    def observe(self, stage, stopped=False, deadline=None):
        """中途一次失效就隔离这一批相关结论，收尾恢复也不抹掉异常。"""
        bad = {}
        if stopped:
            self.events.append({"name": "应用", "phase": stage, "action": "exit", "result": "stopped", "ms": 0})
        for name in sorted(self.required(self.active), key=lambda n: not self.services[n].get("always")):
            watch = "watch" in self.services[name]
            if stage == "during" and not watch:
                continue
            if stopped:
                break
            if (problem := self.check(name, stage, "watch" if watch else "check",
                                        limit=max(0, deadline - time.monotonic()) if deadline else None)):
                if problem == "stopped":
                    stopped = True
                    break
                bad[name] = problem
                if self.services[name].get("always"):
                    break  # 整批已不可信，不再花时间或费用试其他功能
        if stage == "during" and (stopped or any(self.services[n].get("always") for n in bad)):
            self.interrupted = True
        for k in self.active:
            if stopped:
                self.incidents[k] = {"应用": "stopped"}
            elif affected := {s: bad[s] for s in self.needs[k] if s in bad}:
                self.incidents.setdefault(k, {}).update(affected)
        self.record()

    def wait(self, proc, timeout):
        """只在显式配置了轻量巡查时轮询。巡查也占会话时间，不能让超时失效。"""
        if not any("watch" in self.services[s] for s in self.required(self.active)):
            return proc.wait(timeout=timeout)
        end = time.monotonic() + timeout
        while True:
            try:
                return proc.wait(timeout=min(30, max(0, end - time.monotonic())))
            except subprocess.TimeoutExpired:
                if time.monotonic() >= end:
                    raise
                self.observe("during", deadline=end)
                if self.interrupted:
                    raise RequiredServiceLost from None

    def apply(self, book):
        """审卡原账不动。在本轮统计里标缺口，保留完整分母。"""
        blocked = self.blocked()
        for k, failed in (self.pending | self.incidents).items():
            why = "、".join(f"{name}（{REASONS[code]}）" for name, code in sorted(failed.items()))
            why = ("执行中失效，结论已隔离，需复测 " if k in self.incidents else "开测前未通过 ") + why
            book["held"][k], book["gap"][k], book["sorts"][k] = why, ("服务", why), "环境缺口"
        for key, dep in self.chain.items():
            book["held"][key], book["sorts"][key] = f"前置 {dep} 受服务异常影响", "前置连带"
        book["chain"].update(self.chain)
        return blocked


def merge(gates):
    """同一轮里另起的那几场（各开各的测试开关）一场一本账：并进头一本，下游照一份读。认「还在等同一个服务」的指纹照旧用头一本的。"""
    head, *rest = gates or [None]
    if head:
        head.lent = [[s, g.on] for g in gates for s in sorted({s for names in g.pending.values() for s in names})]
    for g in rest:
        head.split.append(len(head.batches))
        for name in ("needs", "pending", "incidents", "sent"):
            getattr(head, name).update(getattr(g, name))
        head.events += g.events
        head.batches += g.batches
        head.interrupted |= g.interrupted
        head.free |= g.free
        head.cross = head.cross or g.cross
    if rest:
        head.groups = [{c["cell"] for c in item["candidates"]} & head.needs.keys() for item in head.items.values()]
        head.record()
    return head


def report(data):
    stages = {"before": "功能检查", "repair": "修复", "recheck": "复核", "during": "运行中", "after": "收尾", "recovery": "补测前", "waiting": "等恢复"}
    rows = [f"- {e['name']} · {stages[e['phase']]} · {REASONS.get(e['result'], '通过')}（{e['ms']} ms）"
            for e in data["events"] if e["phase"] != "during" or e["result"] != "ok"]
    for index, keys in enumerate(data["batches"]):
        rows.append(f"- {'另起的那一场放行' if index in data.get('split', []) else '服务恢复后补测' if index else '首批放行'} {'、'.join(keys)}")
    if data.get("interrupted"):
        rows.append("- 运行中失去必需服务，已提前结束当前执行会话，恢复后需复测。")
    if data["quarantine"]:
        rows.append("- 已隔离的原始记录保留在 hand/，不写入待审池和动线表。")
    return rows or ["没有匹配到服务依赖。"]
