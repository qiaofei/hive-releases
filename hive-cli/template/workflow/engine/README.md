# Hive · AI Team

用浏览器打开[工作手册](manual.html)，按 `/` 搜岗位、问题或命令。要给同事介绍团队，可分别打印一页[概览](manual.html#start)和[队员指南](manual.html#member)。

在项目会话里说目标和停止条件。Claude Code 和 agy 用 `/hive`，Codex 用 `$hive`。旧入口 `/wf`、`$wf` 照旧能用。没有飞书也能单独委托探索、开发、测试或验收。

| 手头的事 | 从这里开始 |
| --- | --- |
| 跟进一个议题 | 告诉助理希望核对什么、等哪些材料、跟多久。已有目标或[持续职责](tools/goal.md)在 Hive CLI「进行中」查看、暂停或结束。 |
| 第一次用 | [加入项目](manual.html#setup)后，跟着[日期筛选](manual.html#quickstart)走一次。 |
| 调整项目计划 | Leader 问 `/hive 插单后月底还能上线吗`，助理会转给[项目经理](manual.html#role-project-manager)推演。也可用 `/hive 项目` 直达。 |
| 找人或交接 | 查[团队分工和岗位](manual.html#team)。没点名找谁的事先到[助理](manual.html#role-assistant)，[助理团队](manual.html#shared-team)的岗位也可以直接调用。同一件事换会话先核[原委托和在途工作](manual.html#resume)。 |
| 确认要做什么 | [探索需求](manual.html#explore)或请[产品评审员独立体验](manual.html#product-review)，再定范围。 |
| 看进展和交班 | 说 `/hive 工作进展`，或在项目根运行 `workflow/engine/wf work list`。按[交接单](tools/work.md)查原件、在途工作和下一步。 |
| 开发或续跑 | [确认方案](manual.html#dev-start)后说「开跑」。先核[分支与前置](manual.html#baseline)，再看[进度](manual.html#progress)和[暂停原因](manual.html#stops)。 |
| 决定怎么测 | 看[何时介入](manual.html#depth)、[测试环境和样本](manual.html#test-data)、[实装验收](manual.html#acceptance)、[复测](manual.html#test-bug)、[深度测试](manual.html#test-runs)或[增量质检](manual.html#qa-inc)。 |
| 测一个模块 | `/hive 测一下 待办` 先[判断覆盖](manual.html#case-maintenance)，再测核心、按风险加测。`/hive 全量回归 待办` 逐项交代约定范围。 |
| 只查或维护用例 | `/hive 待办的用例够不够` 只给判断。`/hive 维护测试用例 档案` 按授权整理，不实测。见[测试覆盖与选测](tools/README.md#测试覆盖与选测)。 |
| 接手项目或整理旧文档 | 从[项目知识库](manual.html#knowledge)找到原件。说 `/hive 检查项目知识库` 只做体检，说 `/hive 完善项目知识库` 交给助理协调。说 `/hive 维护项目知识库` 交文档管理员核对待办。见[团队规范、参考目录和维护流程](tools/knowledge.md)。 |
| 整理飞书资料 | [文档管理员](manual.html#role-documents)查目录和引用，按授权发布定稿。 |
| 审批 main PR | `/hive 批 PR` 先审再给建议，明确授权才提交审批。可请项目助理只跟进 PR。见[审批与复审](manual.html#approve-pr)。 |
| 只问交到了哪 | `/hive 进度 NO.037` 只读查[交付与签收](manual.html#delivery)。先看[工程报告](manual.html#report)，核合入和安装版本。 |
| 跟团队配合 | [接入飞书](manual.html#setup-table)，用 `/hive` 看[个人清单](manual.html#today)，用 `/hive 排版本` 查[全队进度](manual.html#plan)。看[一次验收退回](manual.html#team-case)、[收版本](manual.html#close)和[复盘](manual.html#retro)。 |
| 要离开一会儿 | `/hive 帮我值班`，选[协同或自动](manual.html#watch-mode)，一直值到你说停。也能直接说「协同值班，只看优化和 bug」。 |

[会话里怎么说](manual.html#ref-say) · [终端命令](manual.html#ref-cmd) · [文件位置](manual.html#ref-files) · [飞书记录与编号](manual.html#table)

需要核对原始规则时，查[组队原则](team.md)、[交接命令](tools/team-handoff.md)、[交付核对](pm-delivery.md)和[值班交接](tools/nightwatch.md)。
