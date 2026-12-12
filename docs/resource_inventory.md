# 阶段0 资源盘点（resource inventory）

记录时间：2026-12-12 00:20–00:55（本地 Windows）
执行方式：只读检查本地环境与参考项目；未连接科研服务器。

## 1. 参考项目与 SDK 通路

| 项目 | 实际路径 | 状态 |
|---|---|---|
| 参考 Agent 实现 | `D:\py\chess-projects\chess-coach\src\coach_agent.py` | 存在，已只读阅读 725 行，未修改 |
| 首个候选路径 `D:\py\chess-project\...` | — | 不存在（方案文档给出的第一候选） |
| 参考项目虚拟环境 | `D:\py\chess-projects\chess-coach\sdk-demo\.venv` | 存在，**未使用、未改动** |

从 `coach_agent.py` 提取并复用的 SDK 通路（本次直接沿用其调用形态）：

- 导入：`query`, `CodeBuddyAgentOptions`, `AssistantMessage`, `TextBlock`, `ResultMessage`, `StreamEvent`, `ErrorMessage`, `HookMatcher`, `tool`, `create_sdk_mcp_server`
- 模型：`deepseek-v4.1-flash`（与 `~/.codebuddy/settings.json` 中 `model` 一致，非硬编码猜测）
- 会话：`query(prompt=..., options=...)` 返回异步消息流，用 `contextlib.aclosing` 包裹
- 工具注册：`@tool(name, description, schema)` + `create_sdk_mcp_server(name=..., version=..., tools=[...])`，走 SDK 进程内 MCP，不另起 MCP 服务
- 关键 options：`setting_sources=[]`、`permission_mode="dontAsk"`、`persist_session=False`、`include_partial_messages=True`、`max_turns`、`request_timeout_ms`、`allowed_tools`
- 权限钩子：`hooks={"PreToolUse": [HookMatcher(hooks=[...])], "PostToolUse": [...]}`，用于拦截/预算控制

## 2. 运行环境实测

| 项 | 值 | 说明 |
|---|---|---|
| Python | 3.13.12（WorkBuddy 内置） | 项目独立 `.venv`（3.13.12） |
| codebuddy CLI | 2.187.0 | `codebuddy -p` 直连成功 |
| codebuddy-agent-sdk | 0.3.303（pip 安装） | 自带 `bin/codebuddy-headless.exe` |
| Node / npm | 22.23.4 / 10.9.9 | 用于 snarkjs / circom2 |
| duckdb / polars / pyarrow | 2.0.1 / 2.2.0 / 26.0.1 | 列式分析与存储 |
| streamlit / plotly / networkx | 1.68.0 / 7.2.0 / 3.7 | Web 与图表 |

### SDK 连通性实测
- `tests/smoke_sdk.py`：`model=deepseek-v4.1-flash`，`AssistantMessage.model` 回显 `deepseek-v4.1-flash`，1 轮约 6 秒返回。
- `tests/probe_options.py`：4 组 options 变体（minimal / no_settings / with_mode / with_tools）全部成功，说明可放心使用空白 MCP + 白名单工具 + `dontAsk` 组合。
- 过程中出现一次 `Authentication required`：定位为 CLI 抢锁瞬间与 WorkBuddy 沙箱锁文件拦截叠加，非登录态失效；随后同配置连续 5 次调用均成功。
- 已知环境噪声：CLI 启动会尝试读 `AppData\Local\CodeBuddyExtension\Data\Public\auth` 下的锁文件并调用 `reg.exe`，被本机 WorkBuddy 安全策略拦截，**不影响返回结果**。交付时需在普通终端运行，避免该噪声。

## 3. 科研数据

| 项 | 结论 |
|---|---|
| 服务器 `zrc@192.168.2.84:22` | **未连接**。本次无可用授权凭据，也不应在本会话尝试 SSH。 |
| 本地是否存在 `JQ_BN254_REPORT.md`、`jq_pipeline_profile.md`、`GELU_MATRIX_PROTOCOL.md`、149 节点图导出、Nsight 统计 | **未发现**（已检查用户目录与常见数据盘，无 zkp-inference 副本） |
| 采用方案 | 使用两份项目文档中的**历史摘要数值**，入库时标记 `provenance_type='provided_summary'`；硬件、公开声明、计时口径等未知字段一律置 NULL，不补零 |
| 待补文件 | BN254/JesseQ 原始 report 与日志、Fp61 GPU profile、149 节点图 JSON、Nsight 事件导出 |

可比性红线（已写入数据层，不依赖提示词）：
- BN254 与 Fp61 不是同一实验条件，禁止直接归因为"GPU 加速无效"；
- 阶段耗时可能重叠，**不求和、不画互斥占比饼图**；
- `model_root_bound=false` 的完整图诊断不得宣称"模型已绑定"。

## 4. 证明工具选型

| 候选 | 结论 |
|---|---|
| 原项目 `zkp-inference` 可独立运行组件 | 无法访问服务器，无法核验可执行性与零知识属性 → 不采用 |
| circom + snarkjs | **采用**。npm 安装 `snarkjs` + `circom2`（WASM 编译器），无需 Rust 工具链 |
| 自研协议 | 禁止（方案明确不重新实现密码学协议） |

实测链路（`tools_proof/work/`）：
1. `circom2 matmul2.circom --r1cs --wasm --sym` → 21 wires，4 个 public outputs
2. 本地 powers of tau（bn128, 2^12）：`new` → `contribute` → `prepare phase2`
3. `groth16 setup` → **`zkey contribute`（phase2，必须）** → `export verificationkey`
   - 踩坑记录：跳过 phase2 时 snarkjs 直接报 `SOUNDNESS ERROR: vk_gamma_2 and vk_delta_2 are equal`，拒绝导出 vk。这条正好可作为教学点。
4. `groth16 fullprove` → public signals `["19","22","43","50"]`，与 `A=[[1,2],[3,4]] * B=[[5,6],[7,8]]` 一致
5. `groth16 verify` → `OK!`
6. 篡改 `public[0]: 19 → 20` 后同一 vk 再验证 → `Invalid proof`

其他记录：`circom2` 的 `-o` 参数在本机 Windows 下会报 `Could not write the output in the given path`，且已存在的 `*_js` 目录会导致 wasm 被静默跳过。因此 runner 固定用 `cwd=工作目录 + 无 -o`，并在编译前清理旧 wasm 目录。

## 5. 需要的降级与限制

- 案例 A 的全部数值为 `provided_summary`，报告中必须与真实实测值分栏，不得混合统计。
- 149 节点真实计算图缺失 → 使用**明确标注的简化教学图**（`teaching_example`），节点级指标留空。
- Nsight 事件缺失 → 只展示阶段汇总指标并提示缺失，不绘制伪造时间线。
- 本机 `reg.exe` 与 auth 锁文件被安全策略拦截属环境限制，交付文档注明"请在普通终端启动"。

## 6. 结论

阶段0 全部检查项完成，可以进入阶段1。SDK 与证明工具两条关键通路均已用**真实调用**验证，不依赖假设。
