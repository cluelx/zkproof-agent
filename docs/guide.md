# 教学讲义：这个 Demo 里每个东西到底在做什么

面向大数据课程讲解。每一节都对应代码里能点开看的地方，不要求听众事先懂 ZKML。

## 1. LLM 在这个系统里只做两件事

1. **选工具**：读任务、生成工具调用参数（例如 `run_ids=["bn254_gkr_median3","bn254_jesseq_median3"], metric="wall"`）。
2. **解释结果**：把工具返回的结构化数据翻译成人能读的结论与局限。

它**不**做：算比率、查数据库、判断证明是否有效、编造缺失字段。这些都由确定性代码完成。
所以每个数字都能用一条 SQL 或一次 snarkjs 调用复算 —— 这是课程里最该强调的一点。

## 2. 工具调用（function calling）长什么样

`src/tools/definitions.py` 把 Python 函数包成 SDK 进程内 MCP 工具。一次调用的完整生命周期：

```
模型输出 tool_use(name="compare_experiments", args={...})
  → 包装层校验参数（未知字段/缺参直接拒绝）
  → 执行 queries.compare_experiments()（DuckDB 只读连接）
  → 结果 > 12000 字符则落盘，返回 result_id
  → 写一条 tool_completed 事件（含 elapsed_ms、结果预览）
  → 把结果回填给模型
```

界面上展开任意一条事件，看到的就是这一次调用的参数、耗时和返回 —— 没有隐藏步骤。

## 3. Agent 与子 Agent

- **主 Agent**：有全部只读工具 + `request_proof_approval` + `dispatch_subagent` + `export_report`。
- **子 Agent**：`literature` / `performance` / `experiment` 三个角色，各自有**独立的工具白名单**和**独立的 SDK 会话**。
  实现上是一次新的 `query()` 调用（不是把普通函数改名成"子 Agent"），事件里用 `agent` 字段区分。
- 调度通过 `dispatch_subagent(role, task)` 工具完成，子 Agent 返回≤2000 字摘要，主 Agent 再汇总。
- 这条链路上限：子 Agent ≤ 2 个，避免一个提问炸出 10 次计费。

## 4. 计算图 ≠ 证明电路

- **计算图**：前向推理里张量与算子的依赖关系。`analyze_graph` 返回的是 `embedding → 12×(ln/qkv/attn/…/ffn_down) → final_ln → lm_head`。
  仓库里这张图是 **teaching_example**（123 节点），因为真实 149 节点导出不在本地；节点指标一律为空。
- **证明电路**：把算子翻译成有限域约束后的东西。案例B 的 2×2 矩阵乘法就是最小的例子。

## 5. 案例B 的电路：为什么需要 t0…t7

要证明 `C = A·B`，每个输出是两项乘积之和：

```
C00 = a00·b00 + a01·b10
```

R1CS **只接受二次约束**（一项乘积 + 线性项）。`a*b + c*d` 是"两个乘积相加"，不是二次型，所以必须拆：

```
t0 = a00*b00        t1 = a01*b10
C00 - t0 - t1 = 0
```

四个输出 → 8 个中间信号 t0…t7 + 4 条加法约束 = **12 条约束**。`inspect_constraints` 返回的就是这张表，
`tools_proof/work/matmul2.sym` 可以逐行核对。

## 6. Prover / Verifier 到底在干什么

- **Prover**：知道私有见证（A、B），在 `input.json` 里代入，用 wasm 电路算出见证，再生成 `proof.json`。
  公开输出 `public.json` = `["19","22","43","50"]`。
- **Verifier**：只拿到 `verification_key.json` + `public.json` + `proof.json`，**看不到 A、B**。
  它检查配对等式是否成立，输出 `OK!`（退出码 0）或 `Invalid proof`（退出码 1）。

关键教学点：验证通过只说明"在这组公开声明下证明有效"，**不等于**模型准确率高，也**不等于**输入保密
（本例的 A、B 数值本来就写在讲义里）。

## 7. 篡改检测为什么有效、它证明了什么

做法不是改界面，而是在文件层生成 `public_tampered.json`，把第 0 个公开信号从 `19` 改成 `20`，
proof 保持不变，再跑同一条 verify 命令 → 退出码 1、`Invalid proof`。

- **证明了的**：Verifier 确实把公开信号纳入了校验；改公开声明就不能复用原证明。
- **没证明的**：没有证明"输入保密"、没有证明"整数语义正确"（未加范围约束）、没有证明"模型权重绑定"。
- **不能算通过的**：程序崩溃、超时、环境失败 —— runner 会分别标记 `PROVER_FAILED` / `ERROR`，不计入篡改成功。

## 8. ETL 与列式存储：数据是怎么进库的

```
data/raw（本 Demo 直接引用两份 md 作为来源，记录 sha256）
  → src/data_pipeline/seed.py   手抄历史摘要，未知字段留 None
  → build.py                    DuckDB 六张表 + Parquet 导出 + SQLite FTS5
  → tools/queries.py            参数化查询 / 对照 / 阶段统计
  → charts.py                   Plotly 图（只用查询结果，不重新取数）
  → 回答里的每个数字都带 run_id / result_id
```

为什么用 DuckDB/Parquet：列式存储 + 向量化聚合，`compare_experiments` 这类"按指标筛若干 run 再比"的查询
写起来就是一条 SQL；Parquet 让数据可被其他工具复用。本 Demo 数据量很小（3 个实验），
**不宣称具备分布式能力**，课程上应说明"规模是教学规模"。

## 9. 案例A 逐步讲解（工具输入 → 输出）

| 步骤 | 工具 | 输入 | 输出（真实） |
|---|---|---|---|
| 1 | `data_overview` | `{}` | experiments=3、stage_metrics=9、performance_events=0 |
| 2 | `query_experiments` | `{}` | 3 条 run，全部 `provided_summary`，hardware/commit 为 null |
| 3 | `compare_experiments` | `run_ids=[gkr,jesseq], metric="wall"` | 129.29 vs 1782.2，ratio 13.78，并附可比性警告 |
| 4 | `compare_experiments` | 同上，`metric="proof"` | 54.53 vs 81.79，ratio 1.50 |
| 5 | `analyze_profile` | `run_id="fp61_fullgraph_diag"` | prepare/proof/verifier/wall + 缺 Nsight 事件的提示 |
| 6 | `generate_chart` | `chart_type="compare_bar", result_id=qr_...` | `artifacts/charts/compare_*.html`，数据与第3步一致 |

可讲的两条结论：
1. JesseQ 端到端慢 13.78×，但 proof 阶段只慢 1.50× → **瓶颈不在 proof 阶段**（两条记录值相减，不是阶段求和）。
2. 具体是"随机性准备"还是"传输/序列化" → **仍是假设**，因为没有字段、没有事件支持。

## 10. 案例B 逐步讲解

| 步骤 | 主体 | 输入 | 输出 |
|---|---|---|---|
| 1 | 主 Agent | 预设问题 | 计划 + 模板参数，调用 `inspect_constraints` |
| 2 | `request_proof_approval` | `template_id` | `approval_id=apv_...`，状态 `pending` |
| 3 | 用户 | 点击「批准并运行」 | 后端 `consume_approval` 校验模板+参数哈希 |
| 4 | Prover | `input.json`(a,b) | `proof.json` + `public.json=["19","22","43","50"]`，rc=0 |
| 5 | Verifier | vk + public + proof | `OK!`，rc=0 → ACCEPT |
| 6 | Verifier | vk + `public_tampered.json` + proof | `Invalid proof`，rc=1 → REJECT |
| 7 | 子 Agent `experiment` | 第4-6步结果 JSON | 约束/Prover/Verifier/局限四段解释 |
| 8 | `correctness_tests` | 上述两条测试 | 入库，可按 run_id 追溯 |

## 11. 该被追问的三个问题（以及正确答案）

1. "这些数字是你刚跑的吗？" → 不是。案例A 全部是 `provided_summary`，案例B 的退出码/耗时才是本次实测。
2. "为什么不用 GPU 数据解释 GPU 瓶颈？" → 因为该组 `performance_events=0`、`protocol=null`、`model_root_bound=false`，
   只能提出假设，不能归因。
3. "审批是不是前端一个开关？" → 不是。`consume_approval` 在后端校验模板与参数哈希，并把状态改为 `consumed`，
   同一审批单第二次执行会直接抛 `PermissionError`。

## 11. 第二阶段：怎么自由提问（讲解用）

原来的两个"案例"现在是**预设用户消息**，点它等于你在输入框里打那句话。演示时可以直接问：

| 你想讲的点 | 可以这样问 | 预期看到 |
|---|---|---|
| 项目定位 | 「我们的科研项目主要在研究什么？」 | 三层结构 + 每条结论带 `[历史摘要]` 与 doc 行号 |
| 协议对比 | 「GKR和JesseQ哪个更快？为什么？」 | 对照表 129.29 / 1782.2、13.78×、proof 仅 1.50× |
| 瓶颈定位 | 「上一个实验中哪个阶段最耗时？」 | verifier 812.96 s，且声明跨组不可拼接 |
| 数据边界 | 「能不能证明整个系统有性能提升？」 | 明确"不能"，并指出唯一对照方向是变慢 |
| 概念 + 结构 | 「GELU 是什么？在计算图哪里？」 | 先讲定义，再用 `locate_ops` 给出 12 个节点与上下游 |
| 受控实验 | 「帮我做个矩阵乘法零知识证明，并检测篡改」 | 只建审批单；你点批准后模型才调 `run_proof_demo` |
| 连续追问 | 「那这次实验证明了什么、没证明什么？」 | 复用同一会话上下文，用真实退出码作答 |

讲解时强调三件事：
1. **工具是模型自己选的**——同一个问题你换个问法，它会走不同工具序列；没有关键词路由。
2. **会话是真的**——界面顶部显示 SDK session id，第二轮不会再发一遍历史文本。
3. **权限是配置出来的**——`tools=[]`、12 项 `disallowed_tools`、角色白名单、审批单 pending 不可执行，四层都在代码与测试里。
