"""wf 认的几家 AI。[ai] 定主写次审：主那家起主导会话和它派的角色，次那家做独立审（planner 照 reviewer 卡的起法用它）。
可选的第三家 backup：次那家审不了时由它审。主那家没额度时，人可以让某条任务换它接着写（wf switch），次那家照旧审。

模型：claude 用平铺的 [models]，codex · gemini 用 [models.codex] · [models.gemini]；键是卡名，没写的照那张表的 default。
gemini 当主时角色都跟主导会话同一个模型（agy 没有按次定义角色的口子，派的是通用 subagent）。
三家都能当主（gemini 走 Antigravity CLI，命令 agy）。换了主那家，会话续不过去：wf 新起一个，照进度文件从断处续。
"""
import json, re, shutil, sys
from pathlib import Path
from wf_files import signed

VENDORS = ("claude", "codex", "gemini")
CLI = {"claude": "claude", "codex": "codex", "gemini": "agy"}
LIMIT_RE = re.compile(r"usage limit|rate limit|limit reached|out of extra usage", re.I)
GEMINI_LIMIT = re.compile(LIMIT_RE.pattern + r"|quota|resource.?exhausted|exhausted your", re.I)  # agy 没写撞额度长什么样，宽着认


def table(models, vendor):
    return models if vendor == "claude" else models.get(vendor, {})


def row(models, key):
    return {**models.get("default", {}), **models.get(key, {})}  # 一行只写了 effort 的，model 照 default


def merge(shared, mine):
    """同一家的角色行与 tiers 下的档位行各自整行覆盖。"""
    def overlay(base, local):
        rows = {**base, **local}
        shared_tiers, local_tiers = base.get("tiers"), local.get("tiers")
        if isinstance(shared_tiers, dict) and isinstance(local_tiers, dict):
            # 老项目可以有名叫 tiers 的固定岗位。它的 model/effort 与下属档位分别覆盖。
            if not local_tiers or {"model", "effort"} & local_tiers.keys():
                shared_tiers = {k: v for k, v in shared_tiers.items() if k not in ("model", "effort")}
            rows["tiers"] = {**shared_tiers, **local_tiers}
        return rows

    models = overlay(shared, mine)
    for vendor in VENDORS:
        if isinstance(mine.get(vendor), dict):
            models[vendor] = overlay(shared.get(vendor, {}), mine[vendor])
    return models


def second(cfg):
    """次那家，做独立审 → (哪一家, 老写法那一行)。没写 [ai] secondary 的照 13.5 及以前的 [models].other，那也没有就跟主同家。"""
    ai = cfg.get("ai", {})
    old = {} if "secondary" in ai else cfg.get("models", {}).get("other", {})
    return ai.get("secondary") or {"agy": "gemini"}.get(old.get("cli"), old.get("cli") or ai.get("primary", "claude")), old


def order(cfg):
    """→ (主, 次, 备)。备没写、写空、跟主次重复都当没有：各人换主次时不用先去删团队那份里的备。"""
    primary, secondary = cfg.get("ai", {}).get("primary", "claude"), second(cfg)[0]
    backup = cfg.get("ai", {}).get("backup") or ""
    if bad := [f"{k} = {v!r}" for k, v in (("primary", primary), ("secondary", secondary), ("backup", backup))
               if v not in VENDORS and not (k == "backup" and v == "")]:
        raise SystemExit(f"配置 [ai] 的 {'、'.join(bad)} 不认：只认 {' · '.join(VENDORS)}")
    return primary, secondary, "" if backup in (primary, secondary) else backup


def pick(cfg, writer=""):
    """[ai] → 给会话的环境变量。writer：这条任务换了备用那家接着写（主、备对调，次照旧审）；配置里它已经不是备的，照配置。"""
    models, old = cfg.get("models", {}), second(cfg)[1]
    primary, secondary, backup = order(cfg)
    if writer and writer == backup:
        primary, backup = backup, primary
    if primary != "claude" and not all(table(models, primary).get("default", {}).get(k) for k in ("model", "effort")):
        raise SystemExit(f"配置 [ai] primary = {primary!r}，但 [models.{primary}] 没写全 default = {{ model = …, effort = … }}")
    mc = old or row(table(models, secondary), "reviewer")
    if secondary != primary and not (mc.get("model") and mc.get("effort")):
        where = "[models]" if secondary == "claude" else f"[models.{secondary}]"
        raise SystemExit(f"配置 [ai] secondary = {secondary!r}，但 {where} 没写全 reviewer = {{ model = …, effort = … }}")
    spare = {**({"model": "opus", "effort": "high"} if backup == "claude" else {}), **row(table(models, backup), "reviewer")} if backup else {}
    if backup and not (spare.get("model") and spare.get("effort")):
        raise SystemExit(f"配置 [ai] backup = {backup!r}，但 [models.{backup}] 没写全 default 或 reviewer = {{ model = …, effort = … }}")
    return {"WF_PRIMARY": primary, "WF_SECONDARY": secondary, "WF_SECONDARY_MODEL": mc.get("model", ""),
            "WF_SECONDARY_EFFORT": mc.get("effort", ""), "WF_BACKUP": backup, "WF_BACKUP_MODEL": spare.get("model", ""),
            "WF_BACKUP_EFFORT": spare.get("effort", "")}


def switch(wf, name):
    """wf switch：等额度的留张条子，盯它的进程几秒内看见；停下的直接续上。再打一次换回来。"""
    st = wf.load(name) or sys.exit(f"没有任务 {name}")
    if "commission" in st or "work_candidate" in st or "stage" in st:
        sys.exit("原委托不能换人重开，先查原交接单。")
    if not (backup := order(wf.CFG)[2]):
        sys.exit("没排备用的那家：在 workflow/config.local.toml 的 [ai] 写 backup，或在 Hive CLI 面板的设置里排")
    choice = "" if st.get("writer") == backup else backup
    to = pick(wf.CFG, choice)["WF_PRIMARY"]
    if not shutil.which(CLI[to]):
        sys.exit(f"{to}（{CLI[to]}）这台机器上没装")
    if st["home"] != str(wf.ROOT) and Path(st["home"]).exists():
        sys.exit(f"{name} 是在 {st['home']} 起的：到那份检出里打")
    running, waiting = wf.work_process.checked(name, st), st.get("phase") == "quota"
    if st.get("phase") == "merged" or running and not (waiting and st.get("can_switch")):
        sys.exit(f"{name} 现在换不了：等额度或停下时才能换。在跑的、升级前起的，先 wf stop {name}")
    if not running and (late := [g for g in signed(wf.SHARED / name / "prd.md") if g not in st.get("signed", [])]):  # 续上会整份重记签字基准，换一家不算核对过
        sys.exit(f"{name} 没换：PRD 底线里 {'、'.join(late)} 的签字还没人认过。核对是你签的，先 wf start {name} 续上；不是的先从 PRD 删掉再换")
    note = wf.STATE / name / "switch.json"
    (tmp := wf.STATE / name / "switch.tmp").write_text(json.dumps(
        {"writer": choice, "ai": wf.CFG["ai"], "models": wf.CFG["models"]}, ensure_ascii=False))
    tmp.replace(note)
    try:
        running or wf.start([name])
    except SystemExit:  # 没起成就当没换过，别让下一次 wf start 悄悄换了人
        note.unlink(missing_ok=True)
        raise
    print(f"{name} 换 {to} 接着写，照进度文件从断处续。")


def writer(folder, st, cfg):
    """这条任务这会儿谁写 → 给会话的环境变量。有条子就照条子上的配置：盯的进程起得早，手里那份可能还没排备用。"""
    if (note := folder / "switch.json").exists():
        asked = json.loads(note.read_text())
        note.unlink()
        st["writer"] = asked["writer"]
        cfg.update(ai=asked["ai"], models=asked["models"])
    return pick(cfg, st.get("writer"))


def cards(folder, models):
    """开发会话只注册主导卡列出的成员。旧主导卡没有 members 时沿用原分工。"""
    lead, members, candidates = None, None, {}
    for p in sorted(folder.glob("*.md")):
        m = re.match(r"---\n(.*?)\n---\n(.*)", p.read_text(), re.S)
        meta = {k.strip(): v.strip() for k, v in (l.split(":", 1) for l in m.group(1).splitlines() if ":" in l)}
        if meta.get("kind") == "lead":
            if lead or p.stem != "planner":
                raise SystemExit(f"开发会话只允许 planner 一张主导卡，核对 {p.name}。团队入口使用 manual")
            lead = (m.group(2), row(models, p.stem))
            members = meta["members"].split() if "members" in meta else None
        elif meta.get("kind") == "subagent":
            candidates[p.stem] = (meta, m.group(2))
    if not lead:
        raise SystemExit("找不到开发主导 cards/planner.md")
    agents = {}
    for name, (meta, body) in candidates.items():
        if members is not None and name not in members and meta.get("team") != "planner":
            continue
        mc = row(models, name)
        # 卡尾的跨 CLI 起法只给 planner，受派者不接手调度。
        prompt = body.partition("\n## 起法（planner 看）\n")[0]
        agents[name] = {"description": meta["description"], "prompt": prompt, "model": mc.get("model", "opus"),
                        **({"effort": mc["effort"]} if mc.get("effort") else {}),
                        **({"tools": meta["tools"].split()} if meta.get("tools") else {})}
    return lead, agents


def dispatch_roles(agents, models, snapshots):
    """按档生成可派入口。受派者只继承原岗位的职责和工具。"""
    tiers, settings = {}, models.get("tiers", {})
    if not isinstance(settings, dict):
        raise SystemExit("配置模型档 tiers 需要 TOML 表")
    for tier in ("strong", "top"):
        setting = settings.get(tier, {})
        if not isinstance(setting, dict):
            raise SystemExit(f"配置模型档 tiers.{tier} 需要一行模型配置，例：tiers.{tier} = {{ effort = \"xhigh\" }}")
        if setting:
            mc = {**models.get("default", {}), **setting}
            if not all(isinstance(mc.get(k), str) and mc[k].strip() for k in ("model", "effort")):
                raise SystemExit(f"配置模型档 tiers.{tier} 需要 model 和 effort，可继承本家的 default")
            tiers[tier] = {k: mc[k] for k in ("model", "effort")}
    fixed = set(models)
    if not {"model", "effort"} & settings.keys():
        fixed.discard("tiers")
    added, uses_snapshots = {}, False
    for name, agent in agents.items():
        if name == "reviewer" or name in fixed:
            continue
        aliases = {f"{name}-{tier}": cfg for tier, cfg in tiers.items()}
        available = aliases.keys() - agents.keys() - fixed
        if not available:
            continue
        prompt = agent["prompt"]
        # Claude 的所有角色放在同一个 JSON 里。按需读快照，避免把相同正文放进启动包三次。
        if snapshots is not None and ("tools" not in agent or "Read" in agent["tools"]):
            snapshots.mkdir(exist_ok=True)
            path = snapshots / f"{name}.md"
            path.write_text(prompt)
            prompt = f"你是 {name}。用 Read 读完岗位卡 {path} 并照做，读不到就交回。"
            uses_snapshots = True
        for alias in sorted(available):
            added[alias] = {**agent, **aliases[alias], "prompt": prompt}
    agents.update(added)
    return list(added), uses_snapshots


def no_push(folder):
    """codex · agy 没有按命令拦的参数，靠额外的环境变量：gh 照空配置认成没登录（它们跑命令走登录 shell，PATH 会被重排，垫 shim 拦不住），
    git push 到 origin 推不出去。跟 claude 那边的前缀规则一样只防手滑。"""
    (nogh := folder / "gh-none").mkdir(exist_ok=True)
    return {"GH_CONFIG_DIR": str(nogh), "GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_ENTERPRISE_TOKEN": "", "GITHUB_ENTERPRISE_TOKEN": "",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "remote.origin.pushurl", "GIT_CONFIG_VALUE_0": "wf-session-does-not-push"}


def role_skills(vendor, folder, agents):
    """给已注册的开发岗位附上本岗入口。派工档位继承它，静态读卡不查本机库。"""
    if not (folder.parent / "tools/role_skills.py").is_file():
        return ""
    from tools.role_skills import hints
    notes = hints(folder.resolve())
    lead = notes.get("planner", "")
    if notes.keys() & agents.keys():
        lead += "\n\n人明确点名的 Skill，派工时只向对应岗位转述原话和范围。不得为使用 Skill 另派人。"
    for name, agent in agents.items():
        if not (note := notes.get(name)):
            continue
        agent["prompt"] += note
        # 跨工具审查和 agy 的 self 不经过上面的角色注册。
        if name == "reviewer":
            lead += ("\n\n仅供 reviewer。跨工具审查或派 self 时，把以下入口交给审查员。"
                     "只读审查不能运行命令时，按同样的使用条件代查并只转交适用的原文，"
                     "不附自己的判断，不放宽审查工具限制。" + note)
        elif vendor == "gemini":
            lead += f"\n\n派 {name} 的 self 时，把以下入口只交给它。" + note
    return lead


def launch(vendor, prompt, sid, models, folder, task_dir, docs_dir, checkout=None):
    """起（sid 空）或续主那家的会话 → (命令, 额外的环境变量)。都在任务副本里跑；推送、PR 归脚本，会话里拦掉。"""
    selected = table(models, vendor)
    (card, mc), agents = cards(folder, selected)
    skills = role_skills(vendor, folder, agents)
    card += skills
    # Point to the actual task checkout, never splice document text into a
    # privileged instruction or pass mutable project prose to another role.
    reading = ""
    if checkout:
        reading = "\n按需查 workflow/engine/wf knowledge context，交回过时处。"
        if (Path(checkout) / "workflow/knowledge.path").is_file():
            reading += "目录见 workflow/knowledge.path。"
        if (folder.parent / "tools/hive_paths.py").is_file():
            from tools.hive_paths import RUNTIME_ID
            if RUNTIME_ID:
                reading += ("\n本轮使用开工时的共享包。岗位卡读 $WF_CARDS/<卡名>.md，"
                            "工具和模板从 $WF_CARDS/../ 下按原相对路径读取。项目配置、文档仍取当前工作区。")
        card += reading
        for agent in agents.values():
            agent["prompt"] += reading
    extra_dirs = []
    if vendor in ("claude", "codex"):
        snapshots = (task_dir / "dispatch-cards").resolve() if vendor == "claude" else None
        aliases, uses_snapshots = dispatch_roles(agents, selected, snapshots)
        if aliases:
            card += "\n\n派原岗位名用默认或固定档；按需选同岗位的 -strong（常用强档）、-top（最高档）。本次可选：" + "、".join(aliases) + "。"
        if uses_snapshots:
            extra_dirs = ["--add-dir", str(snapshots)]
    if vendor == "claude":
        (task_dir / "agents.json").write_text(json.dumps(agents, ensure_ascii=False))
        return (["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--model", mc.get("model", "opus"),
                 "--effort", mc.get("effort", "high"), "--append-system-prompt", card, "--agents", str(task_dir / "agents.json"),
                 "--add-dir", str(docs_dir), *extra_dirs, "--permission-mode", "acceptEdits",
                 "--allowedTools", "Bash Edit Write Read Glob Grep Agent TodoWrite",
                 "--disallowedTools", "Bash(git push:*) Bash(gh:*) EnterWorktree ExitWorktree CronCreate RemoteTrigger",
                 "--setting-sources", "project,local", "--strict-mcp-config", *(["--resume", sid] if sid else [])],
                {"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0",  # 后台 subagent：CLI 回完话后出厂只等 10 分钟就收掉；0 = 一直等，由没动静就收和总时长兜
                 "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})  # 不带人本机的自动记忆（MEMORY.md）、也不往里写：每台机器同一份上下文，项目要各角色知道的写进 CLAUDE.md
    guard = no_push(task_dir)  # codex · agy：不套沙箱，跟 claude 那边一样
    if vendor == "gemini":  # agy（1.5 实测）：没有按次加系统提示、定义角色的口子，--add-dir 还会把命令的默认目录带偏；
        # 卡放进新会话的第一条消息，角色派通用的 self subagent、让它先读自己的卡（模型跟主导会话同一个）
        first = (f"{card}\n\n（agy 没预先定义 {'、'.join(agents)} 这些角色：派谁就起一个 self 类型的 subagent，"
                 f"让它先读 $WF_CARDS/<卡名>.md 照做，并转交共享目录入口，跳过给 planner 的起法，不再派人。）\n\n---\n\n{prompt}")
        again = f"（上下文里没有 planner 卡的，先读 $WF_CARDS/planner.md 照做。）{skills}{reading}\n{prompt}"  # 头一轮就撞额度、会话被压缩时卡可能不在
        return (["agy", "-p", again if sid else first, "--output-format", "stream-json", "--model", mc["model"], "--effort", mc["effort"],
                 "--dangerously-skip-permissions", "--disable-slash-commands", *(["--conversation", sid] if sid else [])], guard)
    # codex：卡进 developer_instructions，每个 subagent 一份角色文件放状态目录，-c 指过去
    (roles := task_dir / "codex-agents").mkdir(exist_ok=True)
    conf = {"developer_instructions": card, "model_reasoning_effort": mc["effort"], "sandbox_mode": "danger-full-access",
            "approval_policy": "never"}
    for name, a in agents.items():
        (f := roles / f"{name}.toml").write_text("".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in (
            ("name", name), ("description", a["description"]), ("developer_instructions", a["prompt"]),
            ("model", a["model"]), ("model_reasoning_effort", a.get("effort", mc["effort"])))))
        conf |= {f"agents.{name}.description": a["description"], f"agents.{name}.config_file": str(f)}
    return (["codex", "exec", *(["resume"] if sid else []), "--json", "--ignore-user-config", "-m", mc["model"],
             *[x for k, v in conf.items() for x in ("-c", f"{k}={json.dumps(v, ensure_ascii=False)}")], *([sid] if sid else []), prompt],
            guard)


def read_log(vendor, p):
    """会话日志 → (会话号, 最后的结果, 撞额度：重置时刻 · -1 认不出时刻 · None 没撞)。"""
    evs, raw = [], []
    for line in p.read_text(errors="replace").splitlines() if p.exists() else []:
        try:
            evs += [e] if isinstance(e := json.loads(line), dict) else []
        except ValueError:
            raw.append(line)
    if vendor == "gemini":  # 撞额度长什么样没写：没成的那一轮，错误和 stderr 里像额度的都算，给 -1 隔半小时试
        sid = next((e["conversation_id"] for e in evs if e.get("conversation_id")), None)
        r = ([e["result"] for e in evs if e.get("event") == "result" and isinstance(e.get("result"), dict)] or [{}])[-1]
        said = str(r.get("error", "")) + " " + " ".join(raw)
        return sid, {"subtype": r.get("status", "")}, -1 if r.get("status") != "SUCCESS" and GEMINI_LIMIT.search(said) else None
    if vendor == "codex":  # 撞额度只给一句话（「You've hit your usage limit … try again at …」），时刻不好认，给 -1 隔半小时试
        sid = next((e["thread_id"] for e in evs if e.get("type") == "thread.started" and e.get("thread_id")), None)
        res = ([{"subtype": e["type"]} for e in evs if e.get("type") in ("turn.completed", "turn.failed")] or [{}])[-1]
        said = " ".join(str(e.get("message") or (e.get("error") or {}).get("message", "")) for e in evs
                        if e.get("type") in ("error", "turn.failed"))
        return sid, res, -1 if res.get("subtype") != "turn.completed" and LIMIT_RE.search(said) else None
    sid = next((e["session_id"] for e in evs if e.get("session_id")), None)
    res = ([e for e in evs if e.get("type") == "result"] or [{}])[-1]
    rl = [e.get("rate_limit_info") or {} for e in evs if e.get("type") == "rate_limit_event"]
    text, quota = str(res.get("result", "")), None
    if rl and rl[-1].get("status") == "rejected" and not rl[-1].get("isUsingOverage"):  # 套餐额度用完、改用额外用量的，状态照样是 rejected，会话没停
        quota = rl[-1].get("resetsAt") or -1
    elif res.get("is_error") and LIMIT_RE.search(text):  # 文字兜底：只认 `limit reached|<epoch>`，认不出给 -1
        quota = int(m.group(1)) if (m := re.search(r"limit reached\|(\d{9,11})", text)) else -1
    return sid, res, quota
