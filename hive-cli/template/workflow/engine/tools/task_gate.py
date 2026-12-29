"""检查候选交件，跑独立完成门，核对结果后交付并清理。"""
import json
from pathlib import Path

import task_docs


def gate(wf, name, st, body, confirmed=None):
    if st.get("commission") or st.get("work_candidate"):
        return "need_human", "自主委托只交本机候选，不走普通交付。"
    wt, into, branch = st["wt"], st["into"], st["branch"]
    prd = wf.SHARED / name / "prd.md"
    local = st.get("goal_local")
    staged = "stage" in st

    def recheck(archive_report=False):
        if staged:
            import work_stage
            work_stage.active(wf, name, st)
        if reason := wf.report_changed(wf.docs(name, st), body):
            return "need_human", reason
        if st.get("night") and (reason := wf.night().check_task(wf, name, st, online=not archive_report)):
            return "need_human", reason
        if (wf.STATE / name / "team-required.json").exists() or (wf.SHARED / ".handoffs").exists():
            if local:
                return "need_human", "有跨队交接，演练不能代认回执。"
            import handoff
            if reason := handoff.blocker(wf, name, st):
                return "need_human", reason
        if not prd.is_file():
            if local:
                return "need_human", "演练任务书不见了，已停止，不再续跑。"
            return "need_human", f"共享目录的 PRD 不见了，恢复后用 wf start {name} 续上。"
        if not local and wf.goal_reference(prd):
            return "need_human", "任务书或队列已标为目标演练，不能沿用普通任务授权。"
        if not local and wf.sync(name, wt):
            return "back", "出口同步了共享目录的 PRD 或原型，请检查更新、补受影响的实现与验证，再交。"

        if archive_report:  # 报告、spec、进度存进交付提交（task_docs.ARCHIVED）
            task_docs.snapshot(wf.docs(name, st), Path(wt) / wf.TASKS / name, wf.git, wt, body, None if confirmed else task_docs.ledger(st, wf.STATE / name, wf.PRIMARY))
        # 改名拆成删旧路径 + 加新路径分开核（挪出底线也算动了底线）；子模块指针不让 ignore=all 藏掉
        changed = [f for f in wf.run(["git", "diff", "--no-renames", "--ignore-submodules=none", "-z", "--name-only", base, "HEAD"],
                                  wt).stdout.split("\0") if f]
        if not (local or staged) and archive_report and not set(changed) - {f"{wf.TASKS}/{name}/{f}" for f in task_docs.PROCESS}:  # PR 合过后续上只多记了进度的照样收
            message = f"{branch} 已经整个在 {into} 里了（PR 合过了）。"
            if st.get("pr_stage") is not None and st.get("pushed") and not wf.manual_pr(st["pr_stage"], into):
                return wf.repo.finish_merge(st, base, message)
            return "merged", message + "收了副本。"
        if bad := wf.unsigned(changed, wf.REDLINES, prd, st.get("signed", [])):
            return "need_human", wf.unsigned_notice(bad, prd)
        if local:
            docs_allowed = {f"{wf.TASKS}/{name}/{f}" for f in ("prd.md", *task_docs.ARCHIVED)}
            if set(changed) - docs_allowed != {local["file"]}:
                return "need_human", "实际变更不符合本地目标演练的单文件约定。"

    wf.phase(name, st, "queued")
    with wf.lock("exit"):
        wf.phase(name, st, "gating")
        wf.count(st, "gates")
        while True:
            if staged:
                refs = None, False, into, st["base"], ""
                st["candidate"] = dict(base=st["base"])
            elif local:
                import goal_plan
                # 演练不用 gh，不取远端、不并入新起点，只验原先绑定的本地提交。
                goal_plan.verify(wf, name, st)
                refs = None, False, into, local["base"], ""
                st["candidate"] = dict(base=local["base"])
            elif not (refs := wf.repo.exit_refs(st)):
                return "need_human", f"第 {st['pr_stage']} 档需要 GitHub PR。请核对 gh 登录、origin 和远端 {into} 分支后 wf start {name} 续上。"
            gh_repo, pr, tip, base, lease = refs
            if not (local or staged) and (result := wf.repo.integrate(name, st, tip, base, lease, wf.save, confirmed)):
                return result
            if result := recheck(archive_report=True):
                return result
            if pr and st.get("pushed") and not lease:
                return "need_human", f"取不到上次推的 {branch}，请核对远端任务分支和 PR 后续跑。"
            head = wf.git("rev-parse", "HEAD", cwd=wt)
            if confirmed and head != confirmed["head"]:
                return "need_human", f"任务归档已变，原确认失效。请用 wf start {name} 重新核对"
            st["candidate"]["head"] = head
            if local:
                goal_plan.verify(wf, name, st, head)
            if staged:
                import work_stage
                try:
                    revisions = work_stage.verify_changes(wf, name, st, head)
                except ValueError as exc:
                    return "need_human", str(exc)
            number = st["sessions"] if local else len(list((wf.STATE / name).glob("wfgate-*.log"))) + 1
            out_p = wf.STATE / name / f"wfgate-{number}.log"
            t0 = wf.time.time()
            try:
                rc, out = wf.sh(wf.GATE["command"], wt, out_p, name, wf.GATE.get("timeout_min", 30), f"HEAD={head}\n",
                                env={"WF_GATE_BASE": base, "WF_GATE_HEAD": head}, exclusive=bool(local or staged))
            finally:
                if local or staged:
                    wf.sweep(name)  # 独立验收起的服务可能脱离进程组。保留副本不等于让进程继续运行。
            wf.count(st, "gate_secs", wf.time.time() - t0)
            if staged:
                if rc != 0:
                    return "need_human", f"完成门未通过，建议核实后退回实现，不自动返工。详见 {out_p}"
                if result := recheck():
                    return "need_human", result[1]
                return "need_human", work_stage.seal(wf, name, st, head, out_p, revisions)
            if local:
                with wf.lock("goal"):
                    goal_plan.receipt(wf, name, st, head, rc, out_p, out)
                    if result := recheck():
                        return "need_human", result[1]
                    if rc == 0:
                        try:
                            ref = goal_plan.keep_candidate(wf, name, st, head, body)
                        except (OSError, SystemExit, ValueError):
                            return "need_human", "不能确认本地候选，未合入。请核对原件、验收回执和分支。"
                        return "need_human", (f"演练交件时只保留候选，未合入。当前引用及采用情况须另核。"
                                              f"原候选 {ref}（{head}），{into} 起点 {base}。")
            if rc != 0:
                return "back", (f"出口：脚本在分支头 {head[:10]} 上跑完成门没过（{rc}，全文 {out_p}）。"
                                f"末尾：\n```\n{wf.tail(out)}\n```\n")
            wf.wf_check.remember(wf.STATE, wf.CFG, round((wf.time.time() - t0) / 60, 1))
            if pr and not wf.repo.fetch(into) and st.get("pr_stage") is not None:
                return "need_human", f"门过了，复核远端 {into} 时 fetch 失败。检查 origin 后 wf start {name} 续上。"
            if changed_prd := recheck():
                return changed_prd
            if wf.git("rev-parse", tip) != base and wf.repo.moved(st, tip, base, pr):  # 门跑着时目标动了：自动合的并上最新的重来（门日志多一份），等人合的不重跑
                continue
            if pr:
                return wf.repo.deliver(name, st, head, body, wf.save, recheck, gh_repo, lease,
                                    lambda: st.get("night") and wf.night().local_stop(wf.STATE, st["night"]) or wf.report_changed(wf.docs(name), body),
                                    confirmed=confirmed)
            if wf.manual_pr(st.get("pr_stage"), into):
                return "merged", f"门过了，没有 GitHub 远端开不了 PR：分支 {branch} 留着，要你自己并进 {into}。"
            if err := wf.repo.follow(into, head):
                return "stuck", f"{into} 的工作区 ff 不过去：{err}"
            return "merged", f"做完了，并进本地 {into}（没有 GitHub 开不了 PR，推不推由你）。"


def finish(wf, name, st, kind, text):
    if st.get("goal_local") and kind == "merged":
        return wf.end(name, st, "need_human", "本地演练只保留候选，请本人核对。")
    if kind == "merged":
        text += "\n" + st["integration_note"] if st.get("integration_note") else ""
        if wf.SETUP.get("cleanup"):
            rc = wf.sh(wf.SETUP["cleanup"], st["wt"], wf.STATE / name / "cleanup.log", name, 10)[0]
            wf.log(name, f"[setup] cleanup {'跑过了' if rc == 0 else '没过（照样交出）'}：{wf.STATE / name / 'cleanup.log'}")
        wf.sweep(name)
        wf.run(["git", "worktree", "remove", "--force", st["wt"]], wf.MAIN, check=False)
        wf.manual_pr(st.get("pr_stage"), st["into"]) or wf.run(["git", "branch", "-D", st["branch"]], wf.MAIN, check=False)
    return wf.end(name, st, kind, text)
