#!/usr/bin/env python3
"""roundtable：几家 AI 各起一席，只读、各自独立出一份（第 1 轮），再看全部原文互挑一轮（第 2 轮）。汇总归发起的会话。

  roundtable.py seats [--seats …]                      只探测：会起哪几席、各用什么模型，不起会话
  roundtable.py run --brief <题目单.md> [--seats …] [--rounds 1|2] [--timeout-min N] [--out 目录]

席位写法：claude,codex；只写一家就同家两席；同家多席各带角度："claude:先求稳,claude:先求简"。家：claude · codex · gemini（命令 agy）。
席位来自 --seats，没给就用配置的 [roundtable] seats：主检出的 workflow/config.local.toml（个人那份）先，workflow/config.toml（团队默认）后。
装了不等于有额度，所以不探测、不猜，都没写就先问人。
模型：当前检出有 workflow/config.toml（主检出的 workflow/config.local.toml 按行盖）就照 [roundtable] 里那家的行
（如 claude = { model = "fable", effort = "xhigh" }，跟 wf 的 reviewer 分开配），没写的键照 [models] 那家的 reviewer 行（再没写照 default）；
没有配置就不传，用 CLI 自己的默认。判成没成不信退出码：只看输出第一行合不合约定。
"""
import argparse, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VENDORS = ("claude", "codex", "gemini")
CLI = {"claude": "claude", "codex": "codex", "gemini": "agy"}
ANGLES = ("先求稳", "先求简")  # 只有一家时默认给两席的角度；主持可用 --seats 换
LIMIT = re.compile(r"usage limit|rate limit|limit reached|out of extra usage|quota|resource.?exhausted|exhausted your", re.I)
FIRST = {1: re.compile(r"^[\s*#>]*结论\**\s*[：:]\s*\S"), 2: re.compile(r"^[\s*#>]*立场\**\s*[：:]\s*\**\s*(维持|修改)")}
LOGIN = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")  # 照 wf：登录的照带
ENV = {k: v for k, v in os.environ.items()  # 照 wf：剥掉发起会话的 CLAUDE* · ORCA_* 这些，不然 claude -p 会当自己是嵌套的那个会话
       if k in LOGIN or not k.startswith(("CLAUDE", "ORCA_")) and k not in ("AI_AGENT", "WF_GATE_BASE", "WF_GATE_HEAD")}
ARGV_MAX = 120000  # agy 的提示走命令行参数：超过这么多字节先拦，免得 E2BIG
LIVE = set()  # 正在跑的席（进程组号）：脚本被杀时一起杀，免得席位脱管接着扣额度


def git(*a):
    r = subprocess.run(["git", *a], capture_output=True, text=True)
    return Path(r.stdout.strip()).resolve() if r.returncode == 0 and r.stdout.strip() else None


def config():
    """照 wf 找配置：当前检出的 workflow/config.toml，主检出的 workflow/config.local.toml 盖 [models] 和 [roundtable]。
    → ({家: 行}, 模型说明, 席位写法, 席位出处, 都没写时怎么记)"""
    top, common = git("rev-parse", "--show-toplevel") or Path.cwd(), git("rev-parse", "--path-format=absolute", "--git-common-dir")
    conf, local = top / "workflow/config.toml", (common.parent if common else top) / "workflow/config.local.toml"
    if not conf.exists():
        return {}, "没有 workflow/config.toml，各家用 CLI 自己的默认模型", "", "", "这个仓没有 workflow/config.toml、记不下：问人哪几家有额度，每场用 --seats"
    try:  # 照 wf_ai.merge：claude 的行整行盖，codex · gemini 的表按行盖；那家没写 reviewer 照 default
        import tomllib  # Python 3.11 起才有；旧的当没有配置
        shared, mine = (tomllib.loads(p.read_text()) if p.exists() else {} for p in (conf, local))
        s, l = shared.get("models", {}), mine.get("models", {})
        m = {**s, **l, **{v: {**s.get(v, {}), **l[v]} for v in ("codex", "gemini") if isinstance(l.get(v), dict)}}
        rt, rows = {**shared.get("roundtable", {}), **mine.get("roundtable", {})}, {}  # [roundtable] 里那家的行：个人那份整行盖
        for v in VENDORS:
            t = m if v == "claude" else m.get(v, {})
            rows[v] = {k: x for k, x in {**t.get("default", {}), **t.get("reviewer", {}), **rt.get(v, {})}.items()
                       if k in ("model", "effort") and x}
        spec, src = next(((str(t["roundtable"]["seats"]).strip(), f"{p} 的 [roundtable]") for t, p in ((mine, local), (shared, conf))
                          if str(t.get("roundtable", {}).get("seats", "")).strip()), ("", ""))
    except Exception as e:  # 配置坏了当没有
        bad = f"配置读不了（{type(e).__name__}: {e}）"
        return {}, f"{bad}，当没有、各家用 CLI 默认", "", "", f"{bad}：先修好再问人写进 [roundtable]，或这一场先用 --seats"
    return (rows, f"模型取自 {conf}" + (f"（{local} 盖过）" if local.exists() else "")
            + "：[roundtable] 写了那家的照它，没写照 [models] 的 reviewer 行", spec, src,
            f'问人哪几家有额度，在 {local} 加一节 [roundtable]、写 seats = "claude,codex"（照 --seats 写法；'
            f'全队都有同样几家的可写进 {conf} 当团队默认）；或这一场先用 --seats')


def seats(spec):
    """席位写法 → [{name, vendor, angle}]；只写一家（不带角度）就同家两席各带一个角度。"""
    picked = []
    for item in filter(None, (s.strip() for s in spec.split(","))):
        v, _, angle = item.partition(":")
        v = {"agy": "gemini"}.get(v.strip(), v.strip())
        if v not in VENDORS:
            raise SystemExit(f"席位里的「{v}」不认：只认 {' · '.join(VENDORS)}")
        picked.append((v, angle.strip()))
    if missing := sorted({CLI[v] for v, _ in picked if not shutil.which(CLI[v])}):
        raise SystemExit(f"本机没有 {'、'.join(missing)}，起不了指定的席")
    if len(picked) == 1 and not picked[0][1]:
        picked = [(picked[0][0], a) for a in ANGLES]
    count = {v: sum(p == v for p, _ in picked) for v, _ in picked}
    if bad := sorted(v for v, n in count.items() if n > 1 and any(p == v and not a for p, a in picked)):
        raise SystemExit(f"同家多席（{'、'.join(bad)}）要各带一个角度，写成 --seats \"claude:先求稳,claude:先求简\"")
    if len(picked) < 2:
        raise SystemExit("只有一席，不成圆桌：至少两席")
    seen, out = {}, []
    for v, a in picked:
        seen[v] = seen.get(v, 0) + 1
        out.append({"name": f"{v}-{seen[v]}" if count[v] > 1 else v, "vendor": v, "angle": a})
    return out


def command(seat, mc, cwd, md):
    """只读起法照 cards/reviewer.md「起法」。→ (参数列表, 提示走 stdin 否, stdout 是不是回话)"""
    v, m, e = seat["vendor"], mc.get("model"), mc.get("effort")
    if v == "claude":
        return (["claude", "-p", "--no-session-persistence", *(["--model", m] if m else []), *(["--effort", e] if e else []),
                 "--allowedTools", "Read Grep Glob Bash(git diff:*) Bash(git log:*) Bash(git show:*)",
                 "--disallowedTools", "Edit Write NotebookEdit"], True)
    if v == "codex":
        return (["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "--ephemeral", "-C", str(cwd), *(["-m", m] if m else []),
                 *(["-c", f'model_reasoning_effort="{e}"'] if e else []), "-o", str(md), "-"], True)
    return (["agy", "--mode", "plan", *(["--model", m] if m else []), *(["--effort", e] if e else []), "-p"], False)


def prompt(seat, rnd, brief, r1):
    head = (f"你是一场圆桌讨论里的一席（席名 {seat['name']}）。几家 AI 各自独立回答同一份题目单，发起的会话汇总后交人拍板。\n"
            "只读：可以读文件、查代码，不改任何文件、不提交、不起别的会话。依据要能查：写 文件:行 或来源。\n"
            + (f"你这一席的角度：{seat['angle']}。从这个角度出发，但别为了角度歪曲事实。\n" if seat["angle"] else "")
            # agy 1.5 无人值守下 run_command 一被拒整轮就没输出（实跑：「jetski: no output produced」），只给它读的工具
            + ("别用 run_command 跑任何命令（这里会被拒、整轮作废）：读文件用 view_file，搜用 grep_search · find_by_name · list_dir。\n"
               if seat["vendor"] == "gemini" else ""))
    if rnd == 1:
        return (head + "\n这是第 1 轮：独立出一份，你看不到别家的。\n交回格式：第一行必须是「结论：<一句话>」，前面不加任何东西；"
                "后面分四节：## 方案 · ## 依据（文件:行 或来源）· ## 风险（至少两条：你的方案在什么情况下站不住）· ## 拿不准的。\n\n===== 题目单 =====\n" + brief)
    others = "".join(f"\n===== 席 {n} 的第 1 轮原文{'（这是你自己的）' if n == seat['name'] else ''} =====\n{t}\n" for n, t in r1.items())
    return (head + "\n这是第 2 轮，只此一轮：下面是题目单和各席第 1 轮的原文（逐字）。挑别家的错、也看自己的。\n"
            "交回格式：第一行必须是「立场：维持」或「立场：修改」，前面不加任何东西；然后对别家每一份写一节 ## 席 <名>："
            "同意的 / 反例（带证据）；最后一节 ## 我改了什么（维持就写「没改」和理由）。\n\n===== 题目单 =====\n"
            + brief + "\n" + others)


def sit(seat, rnd, text, mc, out, cwd, timeout):
    base = out / f"r{rnd}-{seat['name']}"
    md, pf, ef = base.with_suffix(".md"), base.with_suffix(".prompt"), Path(f"{base}.stderr.log")
    pf.write_text(text)
    args, stdin = command(seat, mc, cwd, md)
    args += [] if stdin else [text]
    md.write_text("")
    t0, p, size = time.time(), None, len(text.encode())
    reason = f"提示太长（{size // 1024} KB），agy 的提示走命令行参数放不下" if not stdin and size > ARGV_MAX else ""
    with open(md if seat["vendor"] != "codex" else os.devnull, "w") as so, open(ef, "w") as se, open(pf) as si:
        try:  # 一席起不来（参数过长、CLI 坏了）只记这一席没成，别的席照跑
            p = None if reason else subprocess.Popen(args, cwd=cwd, env=ENV, stdin=si if stdin else subprocess.DEVNULL,
                                                     stdout=so, stderr=se, start_new_session=True)
        except OSError as e:
            reason = f"起不来：{e}"
        if p:
            LIVE.add(p.pid)
            try:
                p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)  # 连它起的子进程一起
                except ProcessLookupError:
                    pass
                p.wait()
                reason = f"超时（{timeout / 60:g} 分钟），已杀掉"
            LIVE.discard(p.pid)
    said = md.read_text(errors="replace") if md.exists() else ""
    tail = [l for l in ef.read_text(errors="replace").splitlines() if l.strip()][-5:]
    first = next((l for l in said.splitlines() if l.strip()), "")
    if not reason and not FIRST[rnd].match(first):
        why = "输出为空" if not said.strip() else f"第一行不合约定：{first[:80]}"
        hit = next((l for l in [*tail, *(said.splitlines() if len(said) < 400 else [])] if LIMIT.search(l)), None)
        reason = f"没额度：{hit.strip()[:160]}" if hit else why + (f"（退出码 {p.returncode}；stderr 末尾：{' | '.join(tail)[-300:]}）" if tail or p.returncode else "")
    return {"ok": not reason, "reason": reason, "secs": round(time.time() - t0, 1), "exit": p and p.returncode,
            "model": " · ".join(filter(None, (mc.get("model"), mc.get("effort")))) or "CLI 默认",
            "file": str(md), "prompt": str(pf), "stderr": str(ef)}


def stop(sig, _):
    """脚本被杀（主持的 Bash 超时、Ctrl-C）：各席是另起的进程组，不会跟着死，这里一起杀掉再退。"""
    for pid in list(LIVE):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    os._exit(128 + sig)


def main():
    ap = argparse.ArgumentParser(prog="roundtable.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("seats", help="只探测会起哪几席")
    s2 = sub.add_parser("run", help="开一场圆桌")
    for s in (s1, s2):
        s.add_argument("--seats", default="")
    s2.add_argument("--brief", required=True, type=Path)
    s2.add_argument("--rounds", type=int, choices=(1, 2), default=2)
    s2.add_argument("--timeout-min", type=float, default=15)
    s2.add_argument("--out", type=Path)
    a = ap.parse_args()
    rows, note, spec, src, fix = config()
    spec, src = (a.seats, "--seats") if a.seats else (spec, src)
    if not spec:
        have = " · ".join(v + ("（agy）" if v == "gemini" else "") for v in VENDORS if shutil.which(CLI[v])) or "一个都没有"
        raise SystemExit(f"还没配起哪几家（装了不等于有额度）。本机装着：{have}。{fix}")
    table = seats(spec)
    if a.cmd == "seats":
        print(f"会起 {len(table)} 席（席位来自 {src}；{note}）：")
        for s in table:
            mc = rows.get(s["vendor"], {})
            print(f"  {s['name']:<10} {CLI[s['vendor']]:<7} {' · '.join(filter(None, (mc.get('model'), mc.get('effort')))) or 'CLI 默认'}"
                  + (f"  角度：{s['angle']}" if s["angle"] else ""))
        return
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)
    brief, cwd = a.brief.read_text(), Path.cwd()
    out = (a.out or Path(tempfile.mkdtemp(prefix="roundtable-"))).resolve()  # 按秒命名同一秒两场会撞
    out.mkdir(parents=True, exist_ok=True)
    (out / "brief.md").write_text(brief)
    status = {"note": note, "cwd": str(cwd), "seats": table, "r1": {}, "r2": {}}
    save = lambda: (out / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1))

    def round_(rnd, who, r1=None):
        with ThreadPoolExecutor(len(who)) as ex:
            jobs = {s["name"]: ex.submit(sit, s, rnd, prompt(s, rnd, brief, r1), rows.get(s["vendor"], {}), out, cwd, a.timeout_min * 60)
                    for s in who}
        status[f"r{rnd}"] = {n: j.result() for n, j in jobs.items()}
        save()

    round_(1, table)
    ok = [s for s in table if status["r1"][s["name"]]["ok"]]
    if len(ok) >= 2 and a.rounds == 2:
        round_(2, ok, {s["name"]: Path(status["r1"][s["name"]]["file"]).read_text() for s in ok})
    print(f"圆桌 · {len(table)} 席 · {note}")
    for s in table:
        cells = [f"第 {r} 轮 " + ("成" if x["ok"] else f"没成（{x['reason']}）") for r in (1, 2)
                 if (x := status[f"r{r}"].get(s["name"]))]
        print(f"  {s['name']:<10} " + " · ".join(cells))
    print(f"目录：{out}（brief.md · r1-*.md · r2-*.md · status.json）")
    if len(ok) < 2:
        print(f"不成圆桌：第 1 轮只有 {len(ok)} 席成了，没开第 2 轮", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
