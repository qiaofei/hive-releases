"""向已过出口门的提交交付 PR，并让本地检出快进到已合并的提交。"""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import wf_baseline


def manual_pr(stage, into):
    if stage in (1, 3):
        return True
    return into in ("main", "master") and stage != 4


def _dependencies(st):
    """出口要核的前置：值守单的依赖，加上开 PR 档的 --after 前件。"""
    tasks = set((st.get("night") or st.get("night_history") or {}).get("dependencies", ()))
    if st.get("after") and st.get("pr_stage") is not None:
        tasks.add(st["after"])
    return tasks


def run(cmd, cwd, check=True, tries=1, **kw):
    r = subprocess.run(cmd, cwd=cwd, text=True, errors="replace", capture_output=True, **kw)  # 输出里有不是 UTF-8 的字节（ps -E 带出别的进程的环境变量）照样读，不崩
    if tries > 1 and "index.lock" in r.stderr:  # 撞 .git/index.lock（别的 git 正占着主检出）：等 2 秒再试，次数用完照旧报错
        return time.sleep(2) or run(cmd, cwd, check, tries - 1, **kw)
    if check and r.returncode:
        raise SystemExit(f"✗ {' '.join(map(str, cmd))}\n{r.stdout}{r.stderr}")
    return r


def why(result):
    lines = (result.stderr + result.stdout).splitlines()
    return " ".join(line.strip() for line in lines if line.strip() and not line.startswith(("hint:", "To ")))[:300]


def tail(text, n=40):
    return "\n".join(text.splitlines()[-n:])


def repo_selector(remote):
    # gh 接受 HOST/OWNER/REPO；从 git 常见的 HTTPS · SSH URL 取这三段，省去凭据和 .git。
    if "://" not in remote and (scp := re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", remote)):
        remote = f"ssh://{scp[1]}/{scp[2]}"
    url = urlsplit(remote)
    if url.scheme in ("ssh", "git", "http", "https") and url.hostname:
        port = f":{url.port}" if url.scheme in ("http", "https") and url.port else ""
        return f"{url.hostname}{port}/{url.path.strip('/').removesuffix('.git')}"
    # file: 仓交给 gh 判定；相对本地路径不能被 gh 当 OWNER/REPO 解析。
    return remote if url.scheme == "file" else Path(remote).absolute().as_uri()


class Repository:
    def __init__(self, main, load=None):
        self.main = main
        self.load = load

    def git(self, *args, cwd=None, check=True, tries=1):
        return run(["git", *args], cwd or self.main, check, tries).stdout.strip()

    def origin(self):
        """归一化获取和推送仓库。确认记录不存 HTTPS 凭据。"""
        origin = self.git("remote", "get-url", "origin", check=False)
        pushes = self.git("remote", "get-url", "--push", "--all", "origin", check=False).splitlines()
        if not origin or not pushes:
            return None
        target = repo_selector(origin)
        if all(repo_selector(push).lower() == target.lower() for push in pushes):
            return target

    def github(self, explicit):
        """无 gh 或仓库不通返回 None。旧任务沿用 gh 的默认仓，显式档绑定 origin。"""
        if not shutil.which("gh"):
            return None
        selector = []
        if explicit:
            if not (target := self.origin()):
                return None
            selector = [target]
        result = run(["gh", "repo", "view", *selector, "--json", "url"], self.main, check=False)
        if result.returncode:
            return None
        return json.loads(result.stdout)["url"].rstrip("/") if explicit else ""

    def fetch(self, branch):
        # 单分支克隆也要更新 origin/<branch>。
        spec = f"+refs/heads/{branch}:refs/remotes/origin/{branch}"
        return not run(["git", "fetch", "-q", "--no-tags", "--no-prune", "--no-recurse-submodules",
                        "--no-write-fetch-head", "--refmap=", "origin", spec], self.main, check=False).returncode

    def check_predecessor(self, prior, name, stage, into, archive, *, selected=None):
        target = prior.get("into")
        manual = manual_pr(prior.get("pr_stage"), target)
        if not manual and target == into and (prior.get("phase") != "merged" or stage is None):
            return  # 允许自动合的前件排队等待，旧项目维持本地交付规则。
        if prior.get("phase") == "merged":
            # 入队时先查一次。排到名额后只用建副本的实际 SHA，不再读取可变的分支头。
            state = None
            if selected is None and stage is not None:
                state = wf_baseline.inspect(self, into, True)
                selected = state["remote"]
                if not selected:
                    raise SystemExit(f"核对前件 {name} 时取不到 origin/{into}")
            problem, overlap = wf_baseline.dependency(self, selected or f"refs/heads/{into}", archive, prior)
            if not problem and not overlap:
                if stage in (1, 2) and state and state["local"] != selected:
                    raise SystemExit(f"前件 {name} 已在 origin/{into}，本地开发起点未同步，先核对两端")
                return
            if stage is not None:
                why = problem or "交付文件有后续改动：" + "、".join(overlap)
                raise SystemExit(f"无法确认前件 {name} 的实际交付仍在 origin/{into}@{selected[:10]}，{why}。请核对合入、回退和归档")
        if manual:
            raise SystemExit(f"queue.md：{name} 并回 {target}、PR 要人合，不排先后；合好并同步 {into} 后再起后件")
        raise SystemExit(f"queue.md：前件 {name} 交往 {target}，需要先把它合到后件的目标分支 {into}")

    def baseline(self, args, root, busy):
        wf_baseline.command(self, args, root, busy)

    def exit_refs(self, st):
        into, branch = st["into"], st["branch"]
        gh_repo = self.github(st.get("pr_stage") is not None)
        pr = gh_repo is not None and self.fetch(into)
        if not pr and st.get("pr_stage") is not None:
            return None
        tip = f"origin/{into}" if pr else into
        base = self.git("rev-parse", tip)
        # 只认这次并进来跑门的远端头，IDE fetch 更新 tracking ref 不改变推送的 lease。
        lease = ""
        if pr and st.get("pushed") and self.fetch(branch):
            lease = self.git("rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}", check=False)
        return gh_repo, pr, tip, base, lease

    def moved(self, st, tip, base, pr):
        """门跑着时目标动了：返回要不要并上最新的重跑。自动合的照旧重跑，那是合入前唯一真跑测试的地方；
        带前置的照旧重跑，出口核前置要门跑在最新目标上。等人合的不重跑：人真去合时目标早又动了，
        这次重跑保证不了什么，PR 正文和通知里写明门跑在哪，交给人。"""
        if not manual_pr(st.get("pr_stage"), st["into"]) or _dependencies(st):
            return True
        into, n = st["into"], self.git("rev-list", "--count", f"{base}..{tip}", check=False)
        note = (f"门跑在 {into} 的 {base[:7]} 上，之后 {into} 又进了 {n} 个提交；"
                + ("合之前可以在 PR 上更新分支或重跑。" if pr else "并之前可以先并上最新的再重跑。"))
        st["integration_note"] = "\n".join(t for t in (st.get("integration_note"), note) if t)
        return False

    def candidate_changed(self, st, head):
        wt = st["wt"]
        return (self.git("rev-parse", "HEAD", cwd=wt) != head
                or self.git("symbolic-ref", "-q", "HEAD", cwd=wt, check=False) != f"refs/heads/{st['branch']}"
                or bool(self.git("status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none", cwd=wt)))

    def integrate(self, name, st, tip, base, lease, save, confirmed):
        """普通交付并入最新目标。单次确认只重验已核准的提交，不再并入新代码。"""
        wt = st["wt"]
        st.pop("integration_note", None)  # 只说这一次出口并入的
        if confirmed:
            head = confirmed["head"]
            if (base != confirmed["base"] or st.get("after") != confirmed["task"] or self.candidate_changed(st, head)
                    or (lease and self.git("merge-base", lease, head, check=False) != lease)):
                return "need_human", f"目标、候选或副本已变，原确认失效。请用 wf start {name} 重新核对"
            return
        # 先保存已审起点。合入后若因补证、冲突或断线中断，续跑仍能看到整段变化。
        reviewed = st.setdefault("review_base", self.git("rev-parse", "HEAD", cwd=wt))
        save(name, st)
        for ref in [tip] + ([lease] if lease else []):
            result = run(["git", "-c", "merge.ff=true", "merge", "--no-edit", "--no-verify", ref], wt, check=False)
            if result.returncode:
                files = self.git("diff", "--name-only", "--diff-filter=U", cwd=wt, check=False)
                run(["git", "merge", "--abort"], wt, check=False)
                return "back", (f"出口：脚本把最新 {ref} 并进分支时冲突（{files.replace(chr(10), ' ')}），没并。" if files else
                                f"出口：脚本把最新 {ref} 并进分支没成（不是冲突），git 说：\n```\n{tail(result.stdout + result.stderr, 8)}\n```\n")
        integrated = self.git("rev-parse", "HEAD", cwd=wt)
        if reason := wf_baseline.integration_review(self, st, reviewed, integrated, base):
            st["review_pending"] = reason
            save(name, st)
            return "review", reason
        st.pop("review_base", None)

    def contains_task(self, sha, task, *, preview=False, later=False):
        """later：进来以后别人又改了同样的文件，也算进来了。"""
        if not sha or not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", task):
            return False
        prior = self.load(task) if self.load else {}
        return wf_baseline.contains(self, sha, f"workflow/tasks/{task}/report.md", prior, preview=preview, later=later)

    def night_base(self, into, stage, dependencies=()):
        """开班提交任务和排到开发名额时各核一次。只取远端，不更新人的本地分支。"""
        if not self.fetch(into):
            raise SystemExit(f"无法核实值班开发起点 origin/{into}，先不开工")
        tip = self.git("rev-parse", "--verify", f"refs/remotes/origin/{into}")
        if stage not in (3, 4) and self.git("rev-parse", "--verify", "-q", f"refs/heads/{into}", check=False) != tip:
            raise SystemExit(f"值班开发起点 {into} 与 origin/{into} 不一致，先由人核对本地提交和远端更新")
        for dep in dependencies:
            if not self.contains_task(tip, dep):
                raise SystemExit(f"无法确认值班前置 {dep} 的交付仍在开发起点 {tip[:10]}")
        return tip

    def main_base(self):
        if not self.fetch("main"):
            raise SystemExit("取不到 origin/main，检查远端和连接后按任务短名续上")
        return self.git("rev-parse", "refs/remotes/origin/main")

    def checkout_task(self, name, wt, st, task_folder, save, prior=None):
        branch = st["branch"]
        legacy = branch == f"ai/{name}"
        if not legacy and branch != f"wf/{name}":
            raise SystemExit(f"任务 {name} 的状态里记了异常分支 {branch}，请核对后续跑")
        has_worktree = wt.exists()
        existing = self.git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False)
        from_main = st.get("pr_stage") in (3, 4)
        if not st.get("base") and (from_main or not legacy):
            if has_worktree or existing:
                raise SystemExit(f"已有副本或分支 {branch}，换个任务短名")
            if ticket := st.get("night"):
                selected = self.night_base(st["into"], st["pr_stage"], ticket.get("dependencies", ()))
            elif from_main:
                selected = self.main_base()
            elif st.get("pr_stage") in (1, 2):
                state = wf_baseline.inspect(self, st["into"], True)
                wf_baseline.check_local(state)
                selected = state["local"]
            else:
                selected = self.git("rev-parse", f"refs/heads/{st['into']}")
            if self.git("rev-parse", "--verify", "-q", f"{selected}:{task_folder}", check=False):
                raise SystemExit(f"{st['into']} 上已有交出过的 {task_folder}/，新的活起新短名")
            if dep := st.get("after"):
                self.check_predecessor(prior, dep, st.get("pr_stage"), st["into"],
                                       f"workflow/tasks/{dep}/report.md", selected=selected)
            st.update(base=selected, base_checked_at=int(time.time()))
            save(name, st)  # 核过分支、前置和副本空闲，建副本中途断了也认这个起点
        base = st.get("base") or st["into"]
        if st.get("base") and existing and not st.get("wt") and existing != base:
            raise SystemExit(f"已有分支 {branch} 偏离本任务的起点，请核对后续跑")
        if not has_worktree:
            if existing and (st.get("wt") or legacy):
                self.git("worktree", "add", str(wt), branch)
            else:
                # 新任务用 -b：即使核过起点后有人抢先建了分支，Git 也会拒绝接管。
                self.git("worktree", "add", "-b", branch, str(wt), base)
            st.pop("setup_ok", None)
        if self.git("symbolic-ref", "-q", "HEAD", cwd=wt, check=False) != f"refs/heads/{branch}":
            raise SystemExit(f"{wt} 不在任务分支 {branch} 上，核对后用 wf start {name} 续上")
        if not legacy and not st.get("wt") and self.git("rev-parse", "HEAD", cwd=wt) != base:
            raise SystemExit(f"任务副本 {name} 的初始提交与核准起点不符，先保留现场")
        st["base"] = st.get("base") or self.git("merge-base", base, branch)
        st["wt"] = str(wt)

    def follow(self, into, sha):
        for entry in self.git("worktree", "list", "--porcelain").split("\n\n"):
            lines = entry.splitlines()
            if f"branch refs/heads/{into}" in lines:
                where = Path(lines[0].removeprefix("worktree "))
                if where.exists():
                    result = run(["git", "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", sha],
                                 where, check=False, tries=5)
                    break
        else:
            result = run(["git", "push", "-q", "--no-verify", ".", f"{sha}:refs/heads/{into}"], self.main, check=False)
        return result.returncode and (why(result) or "?")

    def _check_dependencies(self, st, head, confirmed=None, gh_repo=None):
        """写远端前重读目标，并确认前置没有在目标或候选提交上被回退。"""
        tasks = _dependencies(st)
        if confirmed and tasks != {confirmed["task"]}:
            return "前置关系已变，原确认失效"
        if not tasks:
            return ""
        into = st["into"]
        if not self.fetch(into):
            return f"出口无法复核前置，取不到 origin/{into}"
        tip = self.git("rev-parse", "--verify", f"refs/remotes/origin/{into}")
        for task in sorted(tasks):
            if not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", task):
                return "前置短名不合法，请核对任务"
            if reason := wf_baseline.check_exit(self, st, task, tip, head, confirmed, gh_repo):
                return reason
        if st.get("wt") and self.candidate_changed(st, head):
            return "任务分支或副本在核对期间变了，原核对失效，请重新验证候选提交"
        return ""

    def deliver(self, name, st, head, body, save, recheck, gh_repo, lease, before_write, confirmed=None):
        if st.get("commission") or st.get("work_candidate") or st.get("stage"):
            return "need_human", "自主委托只交本机候选，不推送、不合并。"
        into, branch = st["into"], st["branch"]
        if st.get("night") and (not gh_repo or st.get("pr_stage") not in (1, 3)):
            return "need_human", "值守时项目助理只允许向核实的仓库提 PR"
        manual = manual_pr(st.get("pr_stage"), into)
        if manual and not gh_repo:
            gh_repo = self.github(True)  # 旧项目 main/master 的手合也必须认准 origin。
            if not gh_repo:
                return "need_human", "无法核实 origin 仓库，先不向远端交出任务分支。"
        remote_ref = f"refs/heads/{branch}"

        def check(*, pushed=False):
            if reason := self._check_dependencies(st, head, confirmed, gh_repo):
                return reason
            if pushed and st.get("after"):
                remote = self.git("ls-remote", "--refs", "origin", remote_ref, check=False)
                if remote != f"{head}\t{remote_ref}":
                    return f"前置核对后无法确认远端 {branch} 仍在 {head[:10]}，请核对新提交再续跑"
            return before_write()

        if reason := check():
            return "need_human", reason
        pushed = run(["git", "push", "-q", f"--force-with-lease={remote_ref}:{lease}", "origin",
                      f"{head}:{remote_ref}"], self.main, check=False)
        if pushed.returncode:
            reason = f"远端又动了，wf start {name} 续上会先并进来" if lease else "远端有别人推的同名分支？换个短名重起"
            return "need_human", f"推 {branch} 没成（{reason}）：{why(pushed)}"
        st.pop("pr", None)
        st["pushed"] = head
        st["pushed_base"] = st.get("candidate", {}).get("base")
        save(name, st)

        def gh(*args):
            return run(["gh", "pr", *args, *(["--repo", gh_repo] if gh_repo else [])], self.main, check=False)

        listed = gh("list", "--base", into, "--head", branch, "--state", "open", "--json", "url,isCrossRepository",
                    "-q", "map(select(.isCrossRepository == false))[0].url // empty")
        if listed.returncode:
            return "need_human", f"{branch} 已推上去，查询它往 {into} 的 PR 失败：{why(listed)}"
        url = listed.stdout.strip()
        if not url:
            if st.get("night") and (reason := recheck()):
                return reason
            if reason := check(pushed=True):
                return "need_human", reason
            created = gh("create", "--base", into, "--head", branch, "--title", f"wf: {name}",
                         "--body", body[:60000] + "".join(f"\n\n{t}" for t in (st.get("integration_note"), f"（wf 开的，任务 {name}）") if t))
            if created.returncode:
                return "need_human", f"门过了、{branch} 推上去了，开 PR 没成：{why(created)}"
            url = (created.stdout.strip().splitlines() or ["?"])[-1]
        if gh_repo and not re.fullmatch(re.escape(gh_repo) + r"/pull/[0-9]+", url, re.IGNORECASE):
            return "need_human", f"查询到的 PR 地址与 origin 仓库 {gh_repo} 不符，保留任务分支供核对。"
        if changed := recheck():
            return changed
        if gh_repo:
            expected = dict(state="OPEN", baseRefName=into, headRefName=branch, headRefOid=head, isCrossRepository=False)
            view = gh("view", url, "--json", ",".join(expected))
            try:
                actual = json.loads(view.stdout) if not view.returncode else None
            except ValueError:
                actual = None
            if actual != expected:
                return "need_human", f"核对 PR {url} 失败。请检查 PR 是否仍开放、分支是否为 {branch} → {into}、提交是否为 {head[:10]}。"
            st["pr"] = url
        if reason := check(pushed=True):
            return "need_human", reason
        if manual:
            if st.get("night"):
                st["night_pr"] = url
            save(name, st)
            return "merged", f"做完了，PR 开好了等你合进 {into}：{url}。"
        merged = gh("merge", url, "--merge", "--match-head-commit", head)
        if merged.returncode:
            return "need_human", f"PR {url} 开好了，合不进 {into}：{why(merged)}。在 GitHub 上处理，或 wf start {name} <话> 让会话改"
        tip = f"refs/remotes/origin/{into}"
        fetched = self.fetch(into)
        if st.get("pr_stage") is not None and (not fetched or
                run(["git", "merge-base", "--is-ancestor", head, tip], self.main, check=False).returncode):
            return "need_human", f"PR {url} 已请求合并，还未确认 {head[:10]} 已在远端 {into}。核对合并队列或远端状态后 wf start {name} 续上。"
        return self.finish_merge(st, self.git("rev-parse", tip), f"做完了，PR {url} 已合进 {into}。")

    def finish_merge(self, st, tip, message):
        into = st["into"]
        branch = st["branch"]
        lease = f"--force-with-lease=refs/heads/{branch}:{st['pushed']}"
        run(["git", "push", "-q", lease, "origin", "--delete", branch], self.main, check=False)
        if err := self.follow(into, tip):
            message += f"本地 {into} 没跟上（{err}）。"
            if st.get("pr_stage") is not None:
                return "need_human", message + f"同步本地 {into} 后 wf start {branch.split('/')[-1]} 续上。"
            message += "git pull 拿到。"
        return "merged", message
