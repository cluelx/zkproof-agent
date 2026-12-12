# 第二阶段改造前审计（对照 6 个检查项）

审计对象：`src/agent_backend.py`、`src/agents.py`、`src/tools/definitions.py`、`app.py`。
每项都给代码位置与可复现证据，不凭印象判断。

## 1. 是否真正使用 CodeBuddy Agent SDK 做工具调用？

**是，真 SDK，不是自研函数调用。**

- `src/agent_backend.py:97-120` 直接 `from codebuddy_agent_sdk import ... query`，用 `CodeBuddyAgentOptions` 起真实 CLI 会话。
- `src/tools/definitions.py:52-113` 用 `@tool` + `create_sdk_mcp_server` 注册进程内 MCP server，工具调用走 SDK 的 MCP 通路。
- `options.tools=[]`（禁用全部内置工具）+ `allowed_tools=[...]` 白名单，权限由 SDK 进程参数 `--allowedTools` 实际生效。
- 证据：`data/processed/agent.db` 的 `events` 表里，`tool_started/tool_completed` 由 SDK 回调触发；案例 A 实测 12 次工具调用 + 2 次子 Agent 调度（`task_16c7c1d1a25b`）。

## 2. 两个科研案例是否属于写死的工作流？

**一半是。执行不是代码流水线，但提示词把流程写死了。**

- `run_case_a` / `run_case_b_plan`（`src/agents.py:81-88`）本身只是 `backend.run(固定问题文本)`，程序层面没有 if/switch 编排 —— 这点是合格的。
- 但 `ROLE_PROMPTS["main"]`（`src/agents.py:44-49`）写着「案例 A 流程建议：先 data_overview → … → generate_chart」「案例 B 流程：先 inspect_constraints → request_proof_approval」，**等于用系统提示词复刻固定流水线**，模型没有真正自由选择工具的余地。
- `explain_proof`（`src/agents.py:110-141`）把结果 JSON 直接塞进 prompt，是编排者视角的特例分支。
- 结论：算「提示词级写死」，需要重写为领域提示词（P0-3）。

## 3. 工具调用由大模型自主决定，还是程序固定调度？

**只读类工具由模型自主决定；证明执行由程序决定。**

- 工具选择没有关键词匹配、没有 case 分支，模型通过 MCP 自主调用（合格）。
- 例外：`agents.execute_approved_proof`（`src/agents.py:96-107`）在用户点击后被程序直接调用执行器，**绕过了模型**；随后 `explain_proof` 再由模型解释。这一步既不是模型决策，也不是模型执行。
- 改造方向：由用户在界面批准 → 模型自己调用 `run_proof_demo(approval_id)`，执行权限仍由后端审批单强制（P1-3）。

## 4. 是否支持一次任务中的多轮工具调用？

**是。** `MAX_MODEL_TURNS=8`、`MAX_TOOL_CALLS=12`，案例 A 实测单任务 12 次工具调用、连续多轮。
不足：轮次上限偏紧，自由问答 + 多工具取证容易触顶（`tool_blocked` 事件可观测）。

## 5. 是否支持多轮会话及上下文继承？

**否，这是本次最大缺口。**

- `CodeBuddyAgentOptions(persist_session=False)`（`src/agent_backend.py:115`）——会话根本不落盘，无法 resume。
- `history` 是通过 `payload = json.dumps({"message": prompt, "history": history})`（第 123 行）拼进**用户消息文本**，不是 SDK 会话；UI 侧也没有会话概念，只有一条条独立 task。
- 已验证 SDK 具备该能力：`types.py:611-626` 提供 `resume` / `session_id` / `persist_session`，CLI 侧对应 `--resume`（`transport/subprocess.py:263-264`）。
- 实测（`tests/smoke_session.py`）：两轮同一 `session_id=01a2663f-...`，第二轮准确召回第一轮给出的 `7319`，`input_tokens 61→146`。
- 结论：改造为 `persist_session=True` + 捕获 `session_id` + 后续轮 `resume`，无需自建历史拼接。

## 6. 现有专业功能是否已注册为 Agent 可自主调用的工具？

**大部分已注册，有 4 个明显空缺。**

已注册（`src/tools/definitions.py`）：`data_overview`、`search_knowledge`、`query_experiments`、`compare_experiments`、`analyze_profile`、`analyze_graph`、`inspect_constraints`、`generate_chart`、`request_proof_approval`、`run_proof_demo`、`get_proof_result`、`export_report`、`dispatch_subagent`。

空缺（对应验收问题会直接暴露）：

| 验收问题 | 缺什么 |
| --- | --- |
| 「能否查询相关 GPU 性能数据？」 | 无硬件维度查询工具；`hardware` 只有 `GPU(型号未记录)`，`performance_events=0`，需要一个如实汇报"有什么/没有什么"的工具 |
| 「GELU 在计算图中的位置？」 | 只能拿整图 123 节点，无法按算子定位；需要 `locate_ops` |
| 「上一个实验中…」 | 无"最近运行"入口，`get_proof_result` 必须显式给 `run_id`；需要 `list_proof_runs` |
| 「正确性检测报告」 | `correctness_tests` 表有 20 行真实数据，但没有查询工具 |

## 审计结论与改造映射

| 问题 | 现状 | 改造 |
| --- | --- | --- |
| P0-1 自由对话 | 只有 2 个预设按钮 + `--ask` 单轮 | 统一会话入口，预设案例降级为"预设用户消息" |
| P0-2 自主工具调用 | 14 个工具，模型自主选 | 补 4 个空缺工具 + 结构化返回 + 错误提示 |
| P0-3 领域提示词 | 写死案例流程 | 重写为 ZKML 科研领域提示词，删除案例流程 |
| P0-4 多轮会话 | 无会话（`persist_session=False`） | SDK 原生 resume + 会话/消息表 + 历史切换 |
| P1-1 子 Agent | 已有 3 个子 Agent | 保留，改为按需调用，收紧提示词 |
| P1-2 动态展示 | 只有 expander + 图表页 | 工具结果结构化卡片（表格/图/证明/来源） |
| P1-3 权限审批 | 白名单已有，证明由程序执行 | 显式 disallowed_tools + 审批改「批准 → 模型执行」 |

不做的事：不引入向量库、不接在线论文检索、不换模型、不改数据管线。
