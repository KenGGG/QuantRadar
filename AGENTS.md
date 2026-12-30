## Active Goal Protocol

- `docs/ACTIVE_PHASE.md` is the sole source of truth for the current goal.
- Only one Active Goal is allowed at a time.
- Milestones may contain multiple sequential Goals.
- After a Goal passes, update `ACTIVE_PHASE.md`, commit, and continue to the next queued Goal without asking for confirmation.
- Do not stop for ordinary test failures, implementation errors, or dependency fixes.
- Stop only for irreversible operations, missing external credentials or permissions, or completion of the milestone.
- `docs/CURRENT_STATE.md` records current facts only, not plans or chronological logs.

## 多 Agent 协作

- Codex 统一受理需求，负责计划、调度、证据核查、实施、测试、回测、Git 操作及交付。Antigravity 担任只读军师，独立评审方案与成果。项目文件由 Codex 修改。
- L1 普通任务（简单缺陷、文档、小范围调整）由 Codex 直接完成。
- L2 复杂任务（核心功能、策略、数据接口、重要业务逻辑）由 Codex 提出初案，交 Opus 独立论证。Codex 核查后定案、实施并测试，必要时安排复审。
- L3 重大任务（系统重构、研究框架、核心算法、重大金融理论或技术路线）由 Opus 和 Gemini 分别独立首评。Codex 核实分歧，给出明确建议，经用户批准后实施。完成后组织独立复审、整改并交付。自动推进到下一 Goal 时仍须遵守其 L3 实施审批要求。
- 首选 Claude Opus 5.5 High，备选 Gemini 4 Neon High。通过 Orca 原生 Worker 调度，按[项目协作规范](docs/AGENT_COLLABORATION.md)核实模型、回收结果并记录替换原因。
- 以 `main` 为正式基准。只读分析可使用当前工作树，复杂开发按需隔离。推送远程、删除重要分支、丢弃未提交成果及其他破坏性 Git 操作均须事先取得用户批准。
