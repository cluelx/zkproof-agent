# 阶段执行记录（实际完成情况）

按《ZKML_Demo_开发执行方案》阶段0→5 推进。每个阶段记录：实际完成项、执行命令、测试结果、文件路径、未完成项。

## 阶段0 资源与环境（00:20–00:55）

**完成**
- 阅读两份方案文档；确认参考实现位于 `D:\py\chess-projects\chess-coach\src\coach_agent.py`（文档给的第一候选路径不存在），只读，未改动原项目。
- 提取并复用其 SDK 通路：`query` + `CodeBuddyAgentOptions` + `@tool` + `create_sdk_mcp_server` + `allowed_tools` + `hooks` 形态。
- 建独立 `.venv`（3.13.12），安装 codebuddy-agent-sdk 0.3.303 / duckdb / polars / pyarrow / streamlit / plotly / networkx。
- npm 安装 snarkjs + circom2；手工验证完整证明链路（编译→pot→setup→phase2→prove→verify→tamper）。
- SDK 连通性：`tests/smoke_sdk.py` 回显 `deepseek-v4.1-flash`；`tests/probe_options.py` 4 组 options 全成功。

**测试**：`python tests/smoke_sdk.py`（6s/轮）、snarkjs 自检 `OK!` + 篡改 `Invalid proof`。

**产物**：`docs/resource_inventory.md`

**未完成/阻塞**
- 科研服务器未连接（无授权）：改用文档历史摘要，标 `provided_summary`。
- 149 节点真实图、Nsight 事件、原项目证明组件均缺失。
- 沙箱拦截 CLI 锁文件与 `reg.exe`：有告警但功能正常。

## 阶段1 最小 Agent（00:55–01:05）

**完成**
- `AgentBackend` 接口 + `CodeBuddyBackend` 实现；统一事件字段：task_id / agent / event_type / tool_call_id / args / status / elapsed_ms / result_ref / timestamp。
- 事件落 SQLite（WAL），`answer_delta` 仅内存推送不落库；大结果落 `payloads` 表并回 `result_id`。
- 12 个领域工具注册（进程内 MCP，服务名 `zkml-research`），参数校验 + 预算（12 次）+ 截断三合一。
- 子 Agent 用**独立 SDK 会话**实现（`dispatch_subagent`），非普通函数伪装；上限 2 个。
- CLI 入口 `src/cli.py`（`--case a|b|--approve|--ask`）。

**测试**：案例A 真实端到端 12 次工具调用、2 次子 Agent 调度；案例B 生成审批单。

**产物**：`src/agent_backend.py`、`src/tools/definitions.py`、`src/cli.py`

**未完成**：SDK 原生 `agents`/Task 子 Agent 未试（成本与兼容性风险），已明确标注实现方式为独立会话。

## 阶段2 案例A 数据与工具（01:05–01:20）

**完成**
- 数据流水线：seed（3 实验 / 9 指标，未知字段 None）→ DuckDB 6 表 → Parquet 导出 → SQLite FTS5（trigram，33 片段）。
- 工具：`data_overview` / `search_knowledge` / `query_experiments` / `compare_experiments` / `analyze_profile` / `analyze_graph` / `generate_chart`。
- 可比性检查内建：跨组、计时口径未核验、provided_summary、字段域不同 四类警告由代码产生，不靠提示词。
- 教学图：123 节点（明确 ≠149），provenance=`teaching_example`。

**测试**：`test_compare_ratios`（13.7840 / 1.4999）、`test_cross_group_warning`、`test_profile_missing_events`、`test_chart_from_query` 全 PASS。

**产物**：`data/processed/{zkml.duckdb,knowledge.db,parquet/*}`、`src/tools/queries.py`、`src/charts.py`

**未完成**：真实图/事件缺失；FTS 对 2 字中文词退化为 LIKE（已在代码注释说明）。

## 阶段3 案例B 证明与篡改（01:20–01:35）

**完成**
- 电路 `matmul2.circom`：12 条约束、8 个中间信号、4 个公开输出。
- 执行器：固定可执行文件（node + snarkjs cli.cjs）、`shell=False`、独立目录、300s 超时、ANSI 清理、退出码语义（0=ACCEPT / 1=REJECT / 其他=ERROR）。
- 审批：`create_approval` → `consume_approval`（模板+参数哈希+单次消费，后端校验）。
- 篡改作用于 `public_tampered.json`（Verifier 真实读取的文件），非界面数据。
- 结果写 `proof_runs` + `correctness_tests`。

**测试**：`test_real_proof_and_tamper`（566ms prove、ACCEPT、REJECT）、`test_proof_approval_binding`、`test_duplicate_proof_run_blocked` 全 PASS。
**真实运行**：`proof_0a10f4d2`（CLI 批准流程）、`proof_f96a79f2`（UI 批准流程）。

**踩坑记录**：跳过 `zkey contribute` 会导致 snarkjs 判定 `vk_gamma_2 == vk_delta_2` 而拒绝导出 vk；已在 `tools_proof/setup.py` 固化。

**产物**：`tools_proof/work/*`、`src/proof_runner/snarkjs_runner.py`、`artifacts/proof_runs/*`

**未完成**：原项目证明组件无法核验；未加整数范围约束（已在局限中声明）。

## 阶段4 Web 工作台（01:35–01:50）

**完成**
- Streamlit 四区：对话与工具 / 证据与图表 / 证明实验 / 报告与导出。
- 后台线程 + queue 推事件；只有点击按钮才发起运行，刷新不会重复计费。
- 任务历史可点击回放已落库事件（不消耗模型额度）。
- 证明页：矩阵、12 条约束、审批状态与「批准并运行」、三步退出码与产物路径、解释按钮。
- 导出：事件 CSV、回答 Markdown、图表 HTML。

**测试**：Playwright 加载页面无 pageerror；`ui_idle/ui_history_loaded/ui_evidence/ui_proof/ui_export.png` 截图留档；证据页数值与查询一致（129.29 / 1782.2）。

**未完成**：未做移动端适配；图表 PNG 导出未做（Plotly HTML 已够用）。

## 阶段5 测试与交付（01:50–02:05）

**完成**
- `tests/run_offline_tests.py`：12 项，12 PASS。
- 真实端到端各一次：案例A（`task_ed0c3498ff84`）、案例B 计划+批准+解释（`task_be70c423dbf8` → `proof_0a10f4d2` → `task_5ec1fb4cf0d8`）、追问（`task_99f037a45433`）。
- 文档：`README.md`、`docs/guide.md`、`docs/acceptance.md`、`docs/resource_inventory.md`。

**未完成**
- 报告导出仅用工具级自检（`rep_9bdfc98092`），未让模型在真实案例中调用 `export_report`（成本考虑，功能已证实）。


## 第二阶段 自由对话与自主工具调用（01:55–02:45）

目标：从"固定案例演示"改造成"自由提问 + 自主工具调用 + 连续对话"。先审计再增量改，未推翻已有实现。

**审计（`docs/audit_phase2.md`）**
- 6 项逐条给证据：SDK 真调用（PASS）、案例流程写死在提示词（半 PASS）、工具选择由模型决定（PASS，除证明执行）、
  单任务多轮工具调用（PASS）、多轮会话继承（**FAIL，`persist_session=False`**）、专业工具注册（PASS，缺 4 个）。
- 先验证 SDK 会话能力：`tests/smoke_session.py` 两轮同一 `session_id`，第二轮召回 `7319`，`input_tokens 61→146`。

**P0 改造**
- `agent_backend.py`：`persist_session=True` + 捕获 `session_id` + 后续轮 `resume`；会话失效自动降级为 8 条摘要；
  `disallowed_tools` 显式否决 12 类能力；主 Agent 的 `run_proof_demo` 恒可用（执行权由审批单状态强制）。
- `chat.py`：会话/消息落库（`conversations`/`messages`），一轮 = 一条 user + 一条 assistant，session_id 持久化。
- `agents.py`：删除"案例A/案例B 流程建议"，改为领域提示词（能力清单 + 证据分级 + 指代消歧 + 预算纪律）；
  预设问题降级为 `PRESET_QUESTIONS`，与手打同一条链路。
- `tools/definitions.py`：新增 `locate_ops`、`query_hardware_metrics`、`query_correctness_tests`、`list_proof_runs`（共 17 个）。
- `app.py`：改为对话工作台（chat_input + 会话列表 + 流式 + 卡片 + 审批按钮）；`cli.py` 增加 `--chat` REPL。

**P1 改造**
- 子 Agent 保留独立 SDK 会话，收紧白名单（literature/performance/experiment 均无执行权）。
- `ui_cards.py`：工具结果 → 卡片（表格/对照/节点/证明/审批/图/子Agent），只压缩不改数值。
- 审批改为「用户点批准 → 模型调用 `run_proof_demo`」，`consume_approval` 只接受 `approved`（pending 一律拒绝）。

**测试**
- 离线 23/23 PASS（新增 11 项：工具注册、角色白名单、denied_tools、gelu 定位、硬件诚实性、正确性表、
  list_proof_runs、卡片不重算、**SDK 参数接线拦截**、会话继承、审批人工闸门）。
- 真实验收 11 轮（8 问 + 3 改写）全部 ok，`artifacts/acceptance_phase2.json`；Q6 审批 → `proof_a0752ceb` PASS。
- 审批执行链路单独复验：`tests/acceptance_proof_flow.py` → `proof_933feee7` PASS，模型自己调 `run_proof_demo`。
- 界面：Playwright 无 pageerror，空状态/历史会话/数值/证明卡片 4 项 PASS（`artifacts/ui2_*.png`）。

**修复的真实缺陷**
1. `awaiting_user_approval` 被卡片通用状态闸门降级成"提示"，审批卡片无按钮 → 审批分支前置。
2. `PASS/FAIL` 是证明正常返回，却被当成异常状态 → 证明工具跳过状态闸门。
3. `run_proof_demo` 曾依赖"本轮是否传 allow_proof"，用户手打"已批准"时工具消失 → 改为恒注册 + 审批单授权。
4. 子 Agent 触顶后仍反复调用 → 提示词加"同一工具同参不重复、收到 budget_exhausted 立即作答"。
5. 界面点发送后消息只有 user，没有回答且无报错：Streamlit 在 Windows 把循环策略设为 Selector，SDK 起 CLI 子进程抛
   `NotImplementedError`/`CLIConnectionError`，异常又被后台线程吞掉。修复：`src/async_runner.run_async()` 切回 Proactor
   并在结束后还原；worker 打印 traceback；界面显示"本轮失败"而不是静默。
6. 测试会往演示库写会话（假 backend 的"第一个问题"）→ 测试结束自清理，侧栏会话列表上限提到 20。

**未完成**
- 未接在线论文检索（明确不做）；未做移动端适配。
- 会话跨浏览器/跨机器共享未做（本地 SQLite）。

## 下一步（若继续投入）

1. 拿到科研服务器授权后，按 `docs/resource_inventory.md` 的待补清单做一次只读采集，替换 provided_summary（采集脚本与 Agent 运行时隔离）。
2. 导入真实 149 节点图与 Nsight 事件，`analyze_graph/analyze_profile` 无需改接口即可支撑。
3. 若要用 SDK 原生子 Agent，补一次 `agents=` + Task 工具的最小验证（当前实现已隔离，可替换）。
4. 给 FTS 加中文分词（jieba 或 ICU），提升长查询召回。
5. 论文读取覆盖审计（并入 `docs/course-roadmap.md` 的 B2）：未实现。目标能力为论文读取 MCP 的覆盖审计——逐块发放原文或原页图、页码级引文回证、缺项保留不减分母、输出覆盖报告；接入时同步改 `ROLE_TOOLS` 白名单与 `guard` 的预算与路径策略。
