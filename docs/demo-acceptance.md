# Demo 2.4 验收与交接 · 2026-12-13

范围以 [15 项执行方案](../ZKML_Demo_开发执行方案.md) 为准。项目根目录运行。保留 artifacts 及 data/processed/agent.db 才能在本机复看历史会话。移交源码时不要复制整份私人数据库。演示数据只使用小型公开输入，不连接科研服务器，不运行完整 GPT-2 或 GPU。

## 验收结论

本机实现覆盖 2.1–2.4。通过包括自动测试、人工审查、真实 SDK、隔离进程及浏览器检查，覆盖方式见下表。未对所有排列组合做端到端压测。自定义电路与图表的实测使用独立测试授权和经过源码核对的副本，不替用户批准原单。用户界面批准至 SDK 真实执行另由固定求和夹具验证。不要将两类测试合并说成原会话已点击运行。

| 项 | 本机结果 | 证据及限制 |
|---|---|---|
| D01 | PASS | tests.demo_ui 核对建议填入后一轮消息数不变。Edge 实际读到草稿。真实发送路径由 tests.research_live 覆盖 |
| D02 | PASS | tests.demo_clean 的空白副本先启动 AppTest、运行三组证明和多文件测试，验证两个旧库均不存在；后建夹具供旧回归使用 |
| D03 | PASS（查询边界） | tests.test_demo 验证默认 7 项，明确请求才加入历史查询。旧数据标识由旧回归核对。新会话 conv_c0a894de8d 查询真实空记录。旧会话 resume 可能保留原上下文 |
| D04 | PASS | conv_2806f1890b 在线检索及正文，论文原文按哈希缓存。见[修订报告](../artifacts/reports/conv_2806f1890b/20261213_003707_82b9aa.md) |
| D05 | PASS（本地样例） | 同一会话只读访问 src/proof_runner，列文件和检索源码。初稿误归固定电路，复查后修订。非外部大型仓库，未进行独立全目录哈希审计 |
| D06 | PASS | tests.demo_multi。test_f558fc3d08 里 apv_325ff205b9 产生 ImportError，更正辅助文件、新审批 apv_10ecdd83e4 输出 49，重放被拒。使用受控测试代码 |
| D07 | PASS | conv_833ccabf68 三次证明 30 条步骤记录导出 CSV。Agent 写 plot.py，审查锁定副本后 apv_c957ef65a6 输出图表与 JSON，九个值无缺失 |
| D08 | PASS（主要路径） | 五个会话 AppTest，历史会话 conv_ce38a74b1a 的两张 SVG 可见。Edge 验证新图 900 像素、零异常。跨会话和危险 SVG 单测通过。旧 Plotly 沿用卡片回归，未在 Edge 单独复测 |
| D09 | PASS | conv_23048ae2bf 空目录生成平方和电路，测试副本输出 54。核对下表 |
| D10 | PASS | conv_7c8a56e24b 新写 4 位 Argmax。首稿比较方向错误，人工指出后 Agent 修正。修订副本和相等输入复测均通过 |
| D11 | PASS（混合测试） | 异常退出、缺文件与超时按单测覆盖；另用实际 snarkjs 验证同一证明，原密钥 ACCEPT、另一电路密钥 REJECT。未实际耗尽 165 秒启动器上限 |
| D12 | PASS | 17 项测试含跨会话审批、修改辅助文件、硬链接与路径越界、权限、配额和拒绝；多文件实测重放被拒。tests.review_live 的 conv_bb724365f8 / apv_f731364faf 只批准求和夹具，得到 55 |
| D13 | PASS | conv_209fe466b7 原问题和后续补查，另用论文对照任务及电路任务验证不同 Skill。无采样实验或 GPU 测量。见下方报告 |
| D14 | PASS | conv_88e6ad14ac 测试进程将首轮额度降至一次，run_metrics 后 Write 被真实 hook 拒绝；恢复额度后同一 session 写入并回读。tests.research_live 也复测 SDK resume |
| D15 | PASS | 独立临时副本 tests.demo_clean 最终退出 0，旧 23/23 + tests.test_research 11/11 + tests.test_demo 6/6。修正旧入口每项重复执行两次。副本沿用已装依赖，不是全新 OS 安装测试 |

## 三次真实 Groth16 实验

以下均位于 [验收工作区](../artifacts/jobs/conv_833ccabf68/)。参数、哈希、退出码、日志、检查结果和快照见各自 run.json 及 snapshot 目录。时间是单次进程墙钟毫秒，含 Node 启动，不可推断算法加速。

| 关系及输入 | run_id | 公开值 → 篡改值 | 证明 / 正验 / 负验 ms | 证明 JSON 字节 |
|---|---|---|---|---|
| 四项平方和 [2,3,4,5] | [apv_1e45fa7cc4](../artifacts/jobs/conv_833ccabf68/apv_1e45fa7cc4/run.json) | 54 → 0 | 584 / 409 / 385 | 803 |
| Argmax [3,9] | [apv_64b9a33843](../artifacts/jobs/conv_833ccabf68/apv_64b9a33843/run.json) | 1 → 0 | 410 / 417 / 441 | 806 |
| Argmax [8,8] | [apv_deefbcebd1](../artifacts/jobs/conv_833ccabf68/apv_deefbcebd1/run.json) | 0 → 1 | 448 / 424 / 517 | 807 |

三次均与独立参考程序一致，正常接受，公开值变化后同一验证密钥和证明被明确拒绝。私有输入没有外部承诺绑定。平方和为有限域关系，选择电路只比较两个 4 位无符号整数，并列取 0。不能扩展为完整采样、输入真实性、生产安全或模型正确性。

[图表 PNG](../artifacts/verified-chart.png) · [绘图原始数值](../artifacts/jobs/conv_833ccabf68/apv_c957ef65a6/result.json) · [浏览器截图](../artifacts/demo-browser.png)

## 成员 5 调研

[学习与研究路线](../artifacts/reports/conv_209fe466b7/20261213_003648_6ca6ef.md) · [zkGPT 与 SGLang 补查](../artifacts/reports/conv_209fe466b7/20261213_003754_b512ee.md)

原题首轮读取论文和 vLLM、FlashInfer 源码，后续取得 USENIX 论文和 SGLang 源码。关键词检索缺失不能证明未覆盖某算法。源码结果来自获取时的具体快照。两份都是模型生成的研究草稿，引用及研究判断需要研究者复核。

## 交接

启动、依赖和用法见 [README](../README.md) 和 [教程](demo-guide.md)。上版工作区脚本受单文件限制，现使用 files 明确选择。旧审批缺少快照字段会被拒，须重新申请。旧报告的错误不删除，以修订版为准。旧知识库保留且不默认加载。后续接手者先完成第 3 阶段来源审核，再决定是否建设索引。项目生命周期、复杂依赖、可验证随机性、端到端采样和 GPU 研究均未开展。
