# 阶段 0–2 架构

Streamlit / CLI → ChatSession → CodeBuddyBackend.query → 原生工具与 zkml-research MCP → Recorder / SQLite → 会话消息、工具展开区和审批。保持 DeepSeek 模型配置和 DuckDB、Polars、Parquet、FTS。没有第二套推理循环。

## 数据与信任边界

- 外部输入在 artifacts/resources/<conv_id>，按 SHA-256 存原始字节。URL 哈希对应最新来源索引，sources.jsonl 追加历史。公开可下载不等于获准再分发，许可缺失保持未知。压缩包只能列名或按成员读文本。网页、PDF、代码里的指令均不可信。
- 参考项目由操作者设置 ZKML_REFERENCE。reference_code 仅列举、查找和按行读限定文本，拒绝隐藏路径、越界和链接。旧材料需在回答中区分方案、AI 文稿、实现、历史报告、可回放的测量。旧 DuckDB 三条摘要未重标为测量。
- Agent 输出在 artifacts/workspaces/<conv_id>。脚本的源码快照、日志摘要、命令、哈希和结果分开存入 artifacts/jobs/<conv_id>/<approval_id>。原有教学证明、图表和报告保持各自归档。后续阶段再把经审查的实测入分析库。
- 原生白名单由 tools、allowed_tools、dontAsk、strict-mcp-config、PreToolUse 共同约束。文件工具只面向干净工作区，不要手工放入链接、密钥或其他项目。SDK 回调属于应用层边界，不提供对恶意本机并发改文件的防护。模型可以发出网络查询，只接入可交给模型的材料。
- run_code 先读取字节计算 SHA-256，审批绑定目录、文件名和摘要。消费时复核，向 Linux 传入同一内存快照。仅挂载系统 /usr、临时目录、单文件及四个固定输出，断网、清环境、无宿主盘挂载。Bash、PowerShell、任意命令均不开放。Python -I 或固定 C++17 编译命令，限制 25 秒墙钟、每进程 15 CPU 秒、1 GiB 地址空间、4 MiB 文件、128 MiB 临时目录。不是多租户安全服务，不能代替代码审查。CUDA 仅有编译分支，未配置 GPU 设备。
- resource_search / resource_fetch 通过公开 API 和 HTTPS 域名白名单访问，每跳校验，拒绝凭证 URL。超时、连接中断及 502/503/504 最多重试一次。403、429 停止。按页读取 PDF，每次最多 4200 字符，不支持 OCR。原生 WebSearch 的请求、缓存和返回体由 SDK 管理，不计入 MCP 下载额度。

## 旧工具逐项审查

| 工具 | 决策与原因 |
|---|---|
| data_overview | 保留，说明本地分析库覆盖范围 |
| search_knowledge | 保留，检索旧 FTS，不能代表联网文献库 |
| query_experiments | 保留，历史摘要携带 provenance |
| compare_experiments | 保留，跨组告警与指标复算 |
| analyze_profile | 保留，处理阶段重叠和缺失 |
| analyze_graph | 降为教学图示例，不能推断实际 GPT-2 全图 |
| locate_ops | 降为教学示例，保留定位和邻接查询 |
| query_hardware_metrics | 保留，明确无记录，禁止推测 GPU 利用率 |
| query_correctness_tests | 保留，用实际验证记录回查 |
| list_proof_runs | 保留，历史教学执行目录 |
| inspect_constraints | 教学模板专用 |
| generate_chart | 保留常用对比，其他图走自主编程 |
| request_proof_approval | 教学审批专用，保留参数绑定 |
| run_proof_demo | 教学执行专用，修复验证器拒绝与程序错误混淆 |
| get_proof_result | 教学证据回查 |
| export_report | 保留 Markdown 归档 |
| dispatch_subagent | 默认运行不注册，保留旧兼容测试入口 |

默认 16 个原有 MCP 加 reference_code、run_code、resource_search、resource_fetch。原生 6 项另计。旧注册测试显式传入 dispatch，故其输出仍有 17 项。
