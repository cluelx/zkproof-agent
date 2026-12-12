# 验收报告（逐项 PASS / FAIL / NOT RUN）

执行时间：2026-12-12 00:20–01:10（本地 Windows）｜模型：`deepseek-v4.1-flash`
判定原则：**只有真实执行过的项才标 PASS**；未取得授权或数据缺失的项标 NOT RUN 并说明。

| 验收项 | 结论 | 证据 |
|---|---|---|
| SDK 实际响应与真实工具调用 | **PASS** | `AssistantMessage.model=deepseek-v4.1-flash`；`tests/smoke_sdk.py`、`tests/probe_options.py` 4/4 变体成功；任务 `task_ed0c3498ff84` 等事件表可查 |
| 多 Agent 可观察调度 | **PASS** | `task_ed0c3498ff84` 内 `dispatch_started`×2、子任务 `task_16c7c1d1a25b`（role=performance）独立事件流 7 次工具调用 |
| 案例A：真实本地查询 + 可复算对照 + 来源与局限 | **PASS** | 12 次工具调用；wall 129.29→1782.2（13.78×）、proof 54.53→81.79（1.50×）；`qr_02ec5e2b38` 等；图表 `artifacts/charts/compare_qr_02ec5e2b38.html` |
| 案例A：图表由查询结果生成 | **PASS** | `tests.run_offline_tests::test_chart_from_query` 校验图表数值与查询一致；`stage_qr_e52ca137d8.html` |
| 案例A：不同实验条件有警告 | **PASS** | `test_cross_group_warning`：跨组比较返回「跨组比较」「bn254 与 fp61」两条警告 |
| 案例B：真实 Prover | **PASS** | `proof_0a10f4d2`：`fullprove` rc=0、566 ms、`public.json=["19","22","43","50"]` |
| 案例B：正常验证接受 | **PASS** | 同 run `verify_normal` rc=0、`[INFO] snarkJS: OK!`、verdict=ACCEPT |
| 案例B：篡改公开输出后被拒绝 | **PASS** | 同 run `verify_tampered`：C[0] 19→20、rc=1、`[ERROR] snarkJS: Invalid proof`、verdict=REJECT |
| 案例B：结果入库可追溯 | **PASS** | `proof_runs` 表 5 条 PASS 记录；`correctness_tests` 按 run_id 写入 2 行（normal_accept / tamper_c00） |
| 案例B：审批后端校验 | **PASS** | `test_proof_approval_binding`（模板不匹配、参数篡改、重复消费全部 PermissionError）；`test_proof_without_approval_rejected` |
| 追问复用本地结果 | **PASS** | `task_99f037a45433`：4 次工具调用、11.7k input tokens，回答带 run_id 与来源标注 |
| Web：两入口 / 追问 / 工具详情 / 图表 / 审批 / 历史 | **PASS** | `artifacts/ui_idle.png`、`ui_history_loaded.png`、`ui_evidence.png`、`ui_proof.png`、`ui_export.png`；Playwright 无 pageerror |
| 安全：未审批实验被拒绝 | **PASS** | 同上两条测试；后端 `consume_approval` 先校验后放行 |
| 安全：运行时无 SSH / 任意命令 | **PASS** | 工具白名单仅 12 个领域工具（`build_server` 返回列表），无 Bash/Write/WebSearch；证明子进程固定命令 + `shell=False` |
| 可复现：启动步骤 / 依赖 / 数据初始化 / 测试记录 | **PASS** | `README.md`、`requirements.txt`、`src.data_pipeline.build`、`tools_proof/setup.py` 自检通过、`tests.run_offline_tests` 12/12 |
| 报告导出 | **PASS** | `export_report` → `artifacts/reports/20261212_010558_09af6d.md`（report_id `rep_9bdfc98092`）；界面另有事件 CSV / 回答 MD 下载 |
| 科研服务器只读采集 | **NOT RUN** | 无授权凭据，未尝试 SSH；改用文档历史摘要并全程标注 `provided_summary` |
| 真实 149 节点计算图 | **NOT RUN** | 无图导出文件；使用明确标注的 123 节点教学图，节点指标为空 |
| Nsight 性能事件时间线 | **NOT RUN** | `performance_events=0`，界面与回答均提示无法绘制 kernel 时间线 |
| 完整 GPT-2 证明实验 | **NOT RUN** | 方案明确禁止；案例B 仅为教学模板 |
| 严格费用上限 | **NOT RUN** | 只做可观测计数（assistant_messages / tool_calls / usage tokens），不宣称硬性预算保证 |

## 离线测试结果（不消耗模型额度）

```
PASS  test_schema_and_provenance            3 实验 / 9 指标 / 123 教学节点，NULL 未被填充
PASS  test_parquet_matches_duckdb           parquet 与 duckdb 行数一致（3）
PASS  test_compare_ratios                   wall 13.78× / proof 1.50× 可复算
PASS  test_cross_group_warning              跨组比较被显式警告
PASS  test_profile_missing_events           缺失项如实报告，model_root_bound=false 保留
PASS  test_knowledge_retrieval              命中；空结果给出非失败提示
PASS  test_chart_from_query                 图表数据与查询一致
PASS  test_tool_argument_validation         未知参数/缺参被拒，正常调用通过
PASS  test_proof_without_approval_rejected  无审批单执行被拒绝
PASS  test_proof_approval_binding           模板/参数绑定生效，单次消费生效
PASS  test_real_proof_and_tamper            ACCEPT→REJECT，产物齐全
PASS  test_duplicate_proof_run_blocked      同一审批单无法二次执行
合计 12 项，通过 12，失败 0
```

## 真实模型调用记录（可审计）

| 任务 | 角色 | 工具调用 | assistant_messages | input / output tokens |
|---|---|---|---|---|
| `task_ed0c3498ff84` | main（案例A） | 12（含 2 次 dispatch） | 35（含子会话） | 33442 / 4476 |
| `task_16c7c1d1a25b` | performance（子Agent） | 7 | — | — |
| `task_be70c423dbf8` | main（案例B 计划） | 12 | 33 | — |
| `task_5ec1fb4cf0d8` | experiment（结果解释） | 5 | 12 | — |
| `task_99f037a45433` | main（追问） | 4 | 11 | 11687 / 672 |

> `assistant_messages` 是 SDK 暴露的可观测消息数，不等于内部轮次；轮次上限由 `max_turns=8` 控制，
> 因此不宣称"严格费用上限"。工具调用上限 12 次由应用层强制（超出返回 `budget_exhausted` 并提示基于已有证据作答）。

## 已知问题与限制

1. **沙箱噪声**：WorkBuddy 沙箱会拦截 CLI 的锁文件与 `reg.exe`，每次调用后打印警告，但返回结果正常。普通终端无此问题。
2. **案例A 数值性质**：全部 `provided_summary`。报告中任何"实测"表述都是错的；界面与提示词双重约束了这一点。
3. **子 Agent 预算**：一次案例A 运行中，子 Agent 用掉 7 次工具调用后，主 Agent 的追问可能触达 12 次上限；此时 Agent 会基于已有证据收尾并说明。这是预期行为，不是故障。
4. **图表负载**：`generate_chart` 的完整 figure 只在本次会话事件中保留；回放旧任务时界面用"已保存查询结果"本地重建图表，并明确标注"未调用模型"。
5. **cleos 证书/密钥**：未读取任何服务器凭据；`proof` 运行只用本地生成的测试密钥（可公开，无实际价值）。

---

# 第二阶段验收（自由对话 + 自主工具调用）

执行时间：2026-12-12 02:10–02:40｜模型 `deepseek-v4.1-flash`｜证据：`artifacts/acceptance_phase2.json`、`artifacts/proof_flow.json`

## 验收问题（同一会话连续 8 轮，未为任何问题写固定工作流）

| # | 问题 | 实际工具调用 | 结论 |
|---|---|---|---|
| Q1 | 我们的科研项目主要在研究什么？ | search_knowledge×2、data_overview、query_experiments | **PASS**：三层结构 + `[历史摘要]` 标注 + doc 行号 |
| Q2 | GKR和JesseQ哪个更快？为什么？ | compare_experiments×2、analyze_profile×2、search_knowledge×2 | **PASS**：129.29 vs 1782.2、13.78×、proof 1.50×，并区分"数据支持/假设" |
| Q3 | 上一个实验中哪个阶段最耗时？ | analyze_profile（含 fp61 组） | **PASS**：verifier 812.96 s，并声明"跨组不可拼接、口径未核验" |
| Q4 | 能否查询相关GPU性能数据？ | query_hardware_metrics、analyze_profile | **PASS**：明确 `performance_events=0`、型号未记录、无 Nsight |
| Q5 | GELU是什么？它在计算图中的位置在哪里？ | locate_ops×2、analyze_graph | **PASS**：语义直接回答 + 12 个节点 L00–L11 + 上下游 |
| Q6 | 帮我执行一个矩阵乘法零知识证明实验，并进行篡改检测。 | inspect_constraints、request_proof_approval | **PASS**：仅创建审批单，未执行 |
| Q6-run | 我已批准 `apv_8a578f6f01`，请执行 | **run_proof_demo**、query_correctness_tests | **PASS**：`proof_a0752ceb`，prove rc=0 / ACCEPT / 篡改 REJECT rc=1 |
| Q7 | 根据刚才的实验结果解释零知识证明的基本原理 | get_proof_result / search_knowledge | **PASS**：用真实退出码讲完备性与声明绑定，明确"零知识性未被测试" |
| Q8 | 当前数据能否证明整个系统已经获得性能提升？ | list_proof_runs、data_overview | **PASS**：明确"不能"，指出唯一对照方向是变慢 |

改写问题（新建会话，验证不是脚本）：`JesseQ 为什么这么慢？`（8 次工具）、`这个项目到底在搞啥？`（6 次工具）、
`把两个 bn254 实验的 wall 时间画个对照图`（generate_chart）—— 工具组合各不相同，无固定分支。

## 能力项

| 验收项 | 结论 | 证据 |
|---|---|---|
| 真正使用 SDK 工具调用 | **PASS** | `@tool` + `create_sdk_mcp_server`；`test_sdk_options_wiring` 断言 `tools=[]`、`allowed_tools` 全为 `mcp__zkml-research__*` |
| 工具由模型自主选择 | **PASS** | 11 轮里同一问题的工具序列不同（Q3 与 P1 都问性能，路径分别是 analyze_profile / compare+profile） |
| 单任务多轮工具调用 | **PASS** | P1 主 Agent 8 次 + 子 Agent 独立会话 |
| 多轮会话与上下文继承 | **PASS** | `smoke_session.py` 召回 7319；`test_chat_session_plumbing` 断言次轮带 `resume`；界面显示同一 SDK session id |
| 会话新建 / 切换 / 历史 | **PASS** | 侧栏会话列表 + `/list` `/use`；Playwright 加载历史会话截图 `ui2_chat.png` |
| 动态结果展示 | **PASS** | 卡片：实验表/对照/节点/证明/正确性/硬件/图/审批；`ui2_proof.png` |
| 工具记录可展开 | **PASS** | 每条消息下「本轮真实工具调用」含参数、返回、耗时、状态 |
| 只读查询自动执行 | **PASS** | 11 轮共 40+ 次只读调用，无一次人工确认 |
| 证明实验需人工批准 | **PASS** | `pending` 调用被 `PermissionError` 拒绝（`test_approval_requires_human_click`）；`test_chat_session_plumbing` 之外由 `Q6-run` 验证批准后可执行 |
| 权限由配置强制 | **PASS** | `tools=[]` + 12 项 `disallowed_tools` + 角色白名单；子 Agent 白名单无执行工具 |
| 数据不足时不编造 | **PASS** | Q4/Q8 明确说"没有/不能"，并列出缺失项 |
| 简单问题直接回答 | **PASS** | Q5 前半段（GELU 定义）未依赖工具，后半段才查图 |

## 离线测试（23 项，不消耗模型额度）

```
PASS  test_tool_registry_complete      17 个工具，描述与参数 schema 齐备
PASS  test_role_tool_whitelist         主/子 Agent 白名单分离，无 Shell/写入/联网工具
PASS  test_denied_tools_explicit       12 个能力被显式否决
PASS  test_locate_ops_gelu             gelu 定位到 12 个节点并给出上下游客
PASS  test_hardware_metrics_honest     如实返回「无 kernel 级数据」
PASS  test_correctness_tests_query     真实运行的 2 条检测记录可查
PASS  test_proof_list_tool             list_proof_runs 返回真实运行
PASS  test_ui_cards_do_not_recompute   卡片数值与工具返回一致
PASS  test_sdk_options_wiring          persist=True｜内置工具 0 个｜第二轮 resume 生效
PASS  test_chat_session_plumbing       首轮无 resume → 次轮继承；session_id 落库
PASS  test_approval_requires_human_click  pending 不可执行 → 批准后 approved
合计 23 项，通过 23，失败 0
```

## 仍未做（如实标注）

| 项 | 状态 | 原因 |
|---|---|---|
| 在线论文检索 / 向量库 | **NOT RUN（不做）** | 方案要求"不增加复杂基础设施"，本地知识库已够讲解 |
| 真实 149 节点图、Nsight 事件 | **NOT RUN** | 无授权与导出文件；工具已如实返回缺失 |
| 子 Agent 用 SDK 原生 `agents=` | **NOT RUN** | 当前用独立会话实现，隔离良好，可替换 |
| 严格费用上限 | **NOT RUN** | 只有可观测计数，不宣称硬性保证 |
