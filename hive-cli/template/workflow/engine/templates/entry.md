## 主导会话（workflow/engine）

- 团队规范用 `workflow/engine/wf knowledge context` 查，默认入口 `docs/README.md`。全员按任务选读，界面对照交互规范和原型，其他资料用 `context --references` 查。交回前核长期变化、过时或误导处，有证据才交文档管理员。
- 只有人打 `/hive`（Codex 里 `$hive`）才进流程，读 `.claude/skills/hive/SKILL.md`（Codex、agy 读 `.agents/skills/hive/SKILL.md`）。
- 普通会话里只让记录（如「记一下」「记录沟通」「先记个想法」），当前会话照 `workflow/engine/tools/record.md` 直接调脚本，省去岗位署名。沟通只说记录就存纪要，记完接回原话题。
- 普通会话照项目规矩办，碰 `workflow/config.toml` 的底线先问。流程任务合 main 的权限由团队在 `pr_stage` 设定。
- 占用 `WF_TASK` 的任务会话照自己的角色卡做。
