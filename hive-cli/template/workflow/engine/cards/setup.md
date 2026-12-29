---
kind: manual
description: 装完、升级或配置有变时，跟人定项目配置和环境说明，写好、提交、跑到 wf check 全过。
---
# 配环境 · 技术负责人

安装完、环境配置有变或 `wf check` 报错时做。升级时先对照安装时印出的升级说明和新版样例 `workflow/engine/config.toml` 核对 `workflow/config.toml`。把项目用到的旧写法迁到新写法，保留项目取值和自定义项；样例里可选的能力按项目需要启用。先读项目 README、命令、CI 和归属，集中发要定的项，人点头再写：

- `workflow/config.toml` 的 `[setup]`、`[gate]`、`[app]`、`[paths]` 和 `parallel`。库、端口和缓存隔不开就取 1。共用栈缺服务只原样起。用项目已有按改动分流的检查时，`WF_GATE_BASE`、`WF_GATE_HEAD` 都有才缩范围，影响不明则全量。自检跑全量。
- 团队在顶层 `pr_stage` 选交付方式。1、2 向起跑分支开 PR，1 等人合，2 自动合（main/master 仍等人合）。3、4 从 origin/main 切任务分支向 main 开 PR，3 等人合，4 自动合。四档都要 GitHub 和已登录的 gh，3、4 先核 origin/main 有任务和完成门要用的项目文件。旧配置未写时沿用原交付方式。
- `[ai]` 定主写次审（`claude` · `codex` · `gemini`，三家都能当主），第三家可选，写 `backup`；核主用模型和次审配置，配前确认这台机器装了、登了（`gemini` 用 `agy`，模型名照 `agy models`）。`workflow/config.local.toml` 可在主检出盖 `[ai]`、`[models]` 和 `parallel`，模型栏写全。按厂商配完整 default。Claude 在 `[models.tiers]`、Codex 在 `[models.codex.tiers]` 内按需填 `strong`、`top` 两行。单列的岗位仍按原行固定。次审读次家的 reviewer，缺项继承其 default。手动岗位沿用当前会话，不逐岗配模型。两份项目入口照 `templates/entry.md`，保留项目规则。任务会话不带个人自动记忆。
- 跑 `workflow/engine/wf knowledge review --event setup`，按[项目知识库](../tools/knowledge.md)确认团队目录、参考目录、界面是否适用。`AGENTS.md` 和 `CLAUDE.md` 指向同一入口，默认 `docs/`。先复用再预览补缺，已有原件不覆盖，稿件不作定稿。缺口和多份候选交文档管理员，需协调各队交助理，不挡配置。
- 环境说明（新项目 `environment.md`）写起停、隔离、相关测试和测试数据。业务文档里的用户、真实资料和登录向人确认，`design.md` 的参考页和产品原型位置由人定。测试样本用合成或脱敏材料。按 [环境说明](../templates/env.md#测试环境与授权) 与项目负责人一次约定测试资源、可写模块、记录范围和真实 AI 调用预算。升级只补缺的说明，保留现有配置。给文档管理员的只有服务说明和别名。测试后台已有凭据直接复用，缺的按 [环境工程师](test-preparer.md) 约定处理，密码和 Key 不进项目。
- 有建表授权且需要覆盖关联的，在普通 `init` 完成后，对同一份测试记录按 [测试覆盖](../tools/README.md#测试覆盖与选测) 执行一次 `init --coverage`。回读表和关联，不批量重写旧结果。只给了写结果或维护用例的权限时不改表结构。
- `[owners]` 按模块、CODEOWNERS 和提交历史先拟，模块用中文名（照需求表的选项，定了再跑 `init`），`[people]` 按 git 身份让人确认。`[test]` 按需配，飞书按工具 README 的安装、登录、`init` 和命令授权说明。人给团队文件夹链接（`folder`）就按 [团队文件夹](documents.md#团队文件夹) 列目录，测试记录、需求表放同一份，链接填进 `base`，缺「调研」子文件夹就建；建了需求表的跑一次 `needs-lark.py init`。同一份表里有 AI 该读的项目规则表（分级、红线、基线这类，多放在「参考」文件夹），表名列给人点，填进 `ref`。已有测试记录表、模块要改名的，让人在飞书界面改选项，不用 `lark-cli` 改字段。
- 项目明确要用[项目经理](project-manager.md)时，再确认 `[project] leaders` 填哪些 `[people]` 名字，一人或多人都用数组。不要推断 Leader。规划资料留给 Leader 按需说 `/hive 初始化项目规划`。

提交配置、安装文件和忽略规则，只暂存明确改动的路径。然后跑 `wf check`，它在已提交的头上验证。人的项目规矩继续适用。
