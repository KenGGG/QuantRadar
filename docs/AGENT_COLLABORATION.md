# QuantRadar2 协作规范

任务分级、职责和审批边界见 [AGENTS.md](../AGENTS.md)。本规范用于 Codex 调度 Antigravity 和核验评审结论。项目当前目标以 [ACTIVE_PHASE.md](ACTIVE_PHASE.md) 为准。

## 准备评审

1. 核对工作树路径、分支、HEAD 和未提交改动。说明评审针对提交快照还是包含本地改动的工作树。若依赖工作树外的数据，也记录数据版本及取得方式。
2. 写清目标、验收标准、待解决的问题、可查证的代码或研究材料。L2 提供初案，L3 提供候选方案及各自依据。为 L3 的两位军师分别下达任务，首次分析时各自只看原始材料和同一组候选方案。
3. 首次调度时，使用当前会话的 Orca CLI 执行以下检查。版本变更后重新核对相关命令及帮助。

```powershell
orca status --json
orca skills get orchestration --full
orca skills get orca-cli --full
git worktree list --porcelain
git status --short --branch
git rev-parse HEAD
agy models
```

## 模型与替换

| 用途 | 首次验收的目录 ID | Orca 启动回执中的 model / effort |
|---|---|---|
| 首选军师 | `claude-opus-5-5-high` | `claude-opus-5-5` / `high` |
| 备选军师及 L3 第二评审人 | `gemini-4-neon-high` | `gemini-4-neon` / `high` |

目录以本机 Antigravity 的实际查询结果为准。Opus 不可用、额度耗尽或启动失败时，可改用指定 Gemini。记录原模型、实际错误或额度状态、替代模型及其回执。若 L3 仅取得一份独立意见，向用户说明双评缺口，由用户决定是否接受单评后实施。两款均无法调用时报告阻塞。军师意见必须来自指定 Antigravity Worker 的实际回报。

## 启动与结果回收

以下为本地当前工作树的启动示例。任务书应指定实际路径、问题和交付要求。多行任务书使用当前 CLI 支持的 `--spec-file`。

```powershell
orca orchestration worker-start --environment local --worktree current --agent antigravity --model claude-opus-5-5-high --spec "<只读评审任务书，要求通过 worker_done 回报>" --json
```

1. 保存启动回执中的 Run、Task、Dispatch、Worker 标识（结构化 Worker 的 `terminal` 字段）、workspace、agent、model 和 effort。核实工作树与生效配置。向同一 Run 派发第二项评审时附加 `--run <run_id>`，并显式指定对应模型。
2. 遵循回执的 `next`。等待结果时结束当前轮次，由 Orca 事件唤醒协调者。按 Dispatch 使用 `orchestration send` 补充材料，按消息 ID 使用 `orchestration reply` 回答 Worker 提问。禁止循环轮询或通过 Worker 终端干预评审。
3. 收到 `worker_done` 后核对 Task、Dispatch、outcome 和正文。启动回执仅证明启动配置。发生启动失败或异常退出时，依当前 orchestration 技能、失败阶段及恢复指令处理，避免重复派发。将已报告的失败按失败记录。
4. Codex 逐条检查意见引用的证据，区分已复现事实、推断和待验证问题。存在分歧时注明取舍依据。证据不足时给出所缺数据及可执行实验。

## 重大任务交付

实施前向用户提交目标、验收标准、基准状态、双方原始意见摘要、已核实的分歧及 Codex 的明确建议。获批后由 Codex 实施并测试。复审时提供实际变更和测试证据，由军师独立核查，Codex 处理反馈。

最终报告保留基准与交付提交、调度标识、实际模型、关键证据、修改文件、测试及验收结果、遗留问题和回退方法。区分本地样本测试、干净检出验证以及仅由 Worker 报告的结果，按实际执行范围表述。

## 首次只读验收记录

Orca 1.4.288 在 `main` 提交 `15e2e57102dc64102ebf1aea3687b7b7a429ca1e` 完成两次独立调度。共同 Run 为 `run_7c5b7465b1c4`，两次均收到 `worker_done`，结果均为 `succeeded`。

| 军师 | Task | Dispatch | Worker |
|---|---|---|---|
| Opus 5.5 High | `task_eabcb1014082` | `ctx_b07f57ad9603` | `structworker_2ef59faa-0227-4ac7-988b-8b8870dab759` |
| Gemini 4 Neon High | `task_e4a95e45285d` | `ctx_4e4b7a6e489f` | `structworker_a5816d7b-d241-4701-bc7a-8883336ae0ed` |
