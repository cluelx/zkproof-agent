# 2026-12-12 · 科研增强阶段 0–2 验收

本轮为现有项目增量开发。未连接科研服务器，未跑正式 GPT-2，未执行下载代码，未进行批量下载。单用户本机验证，不作生产隔离或科研结论保证。

## 阶段 0

[决策与能力核对](research-phase0.md) 和 [17 项审查](research-architecture.md)。npm 2.187.0、SDK 0.3.303、自带 headless 2.184.0。真实 hook 拦截两种原生工具，独立项目 Skill 随机值匹配。未把项目设置权限或 Skill 工具开放给日常工作区。

## 阶段 1

- tests/run_offline_tests.py 共 23/23。更新了旧的全部内置工具关闭断言，保留注册、预算、会话、数据和真实证明等检查。proof_65800385 正常 ACCEPT，篡改 REJECT。
- unittest tests.test_research 共 11/11。包括文件缺失、节点环境错误、超时、未知 rc=1、明确 Invalid proof、路径越界和硬链接、白名单、内容变更、配额、审批 URL 绑定。首次沙箱禁止创建临时硬链接，在本机临时目录重跑成功。错误分支的受控单测与真实证明验收分开。
- tests.sandbox_smoke 的 Python 和 C++ 均退出 0，输出 55。Python 检查 /mnt/d 与 /home 均不存在，产出 result.csv。WSL2 x86_64，未发现 nvcc，未验证 CUDA。隔离依赖系统 /usr，需有 bwrap、prlimit、timeout 等。未验证其他系统。
- tests.review_live 通过 Streamlit AppTest 审批固定求和脚本，SDK 经 Glob、Read、run_code 真执行。conv_29feeae1d1 / apv_ca718c4b31 返回 55，退出 0，审批已消费。AppTest 不是浏览器截图测试。
- tests.research_live 的 conv_123bf28d37 使用 deepseek-v4.1-flash。首轮 query_experiments → resource_search → Write → Read，次轮 reference_code、WebSearch、Edit。相同 SDK 会话 01a26ada-eb12-7636-a923-76fab5e5cd88。参考项目为本地 proof_runner，未测试服务器项目。
- 另一轮 conv_e443b060b5 / task_4d23f64eb544 读取 USENIX PDF 第 2 页，查历史库、查阶段与对照，Glob、Write、Grep 生成 plot.py，run_code 提交 apv_72bcc78a58。AppTest 可见源码与审批按钮。此单仍待人工审查，未执行绘图，未验证图形质量。该轮 14 次工具、7 个 message_start、28 条 assistant 消息、29,185 ms，SDK 报告 input 81,547、output 5,596、cache_read 70,400、num_turns 43。各口径不同，不能把 43 或 7 当作确切计费请求数，cost_usd=0 也不能证明免费。后续需进一步缩小工具上下文。

## 阶段 2

tests.resources_live 首次逐项真实访问，末轮复读缓存通过。来源索引在 artifacts/resources/public_smoke/sources.jsonl，原文在同目录以 SHA-256 命名。IACR 元数据成功，PDF 403 停止，改用 USENIX 公开出版版本。OpenAlex 查到 W7165433366 的元数据与被引结果。arXiv、GitHub、Hugging Face 和 Zenodo 检索均有结果。已取 GitHub Hello-World ZIP 并读取 README、HF 示例 CSV 和 Zenodo 公开报告。未验证超大文件、长时可用性、付费接口、全站正文抽取或 ZIP 项目构建。超限逻辑仅做小额测试，未下载大文件。

### 场景 1 证据样例

| 来源及 PDF 页 | 实际归档 | 摘要支持的技术路线 |
|---|---|---|
| [zkGPT · USENIX](https://www.usenix.org/system/files/usenixsecurity25-qu-zkgpt.pdf#page=2) 第 2 页 | 561267 字节，20 页 | 针对 LLM 线性与非线性层设计证明，用约束融合降低非线性开销，以电路压缩提高并行度 |
| [ZKML · EuroSys 作者公开版](https://ddkang.github.io/papers/2024/zkml-eurosys.pdf#page=1) 第 1 页 | 973543 字节，15 页 | 从 TensorFlow 编译到 halo2 电路，设计底层约束组件并优化布局 |
| [zkComposer · arXiv](https://arxiv.org/pdf/2607.08095v1#page=1) 第 1 页 | 645420 字节，19 页 | 把推理计算分成可并行构造的子证明，并通过密码学约束衔接 |

以上为论文陈述。协议、模型和硬件不同，不能据此排名，也不能证明本地 Verifier 哈希是瓶颈。场景 2 仅验本地读代码，未完整核对论文与仓库。场景 3 到待批。场景 4 和 5 尚未完整验收。

## 下一轮按顺序执行

1. 阶段 3 先以上述三篇、各 API 元数据和一份脱敏参考项目建最小样本。保留 URL、版本、许可、页码、内容哈希与证据类型。增量写 Parquet / DuckDB，做 DOI 与内容去重、全文及向量双路检索、重排、原页回链。验收重复采集无新增、失败有分母、中英文查询可复核、统计页面读真实库。
2. 阶段 4 将八个项目 Skill 放到受控目录，逐个验证触发与证据要求。以无匹配、冲突来源、无法复现等反例测上下文和归因。
3. 阶段 5 将会话绑定到命名科研项目，完成目录树、审批队列、取消、运行日志、复现清单、结果审核入库与跨会话对比。补充多文件隔离构建和受控输入挂载，验证数据和权限不串项目。
4. 阶段 6 先对教学电路做多规模和重复测量设计，经批准后再执行。对 Verifier 哈希假设先核对源码调用链、计时边界和已有证据，设计分段计时与对照，未获数据前保持假设标签。复测五个用户场景。
