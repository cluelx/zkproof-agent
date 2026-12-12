# 科研增强阶段 0 · 技术决策

本机项目 venv 里的 SDK 0.3.303 和 npm CLI 2.187.0。检查 types.py、transport/subprocess.py、CLI help、用户 settings 键（含 permissions）、models 和 MCP 配置文件存在性。沿用 DeepSeek、query、内嵌 MCP、Streamlit、SQLite 会话和分析库。旧配置 tools=[] 关闭内置能力。官方 [工具](https://www.codebuddy.ai/docs/cli/tools-reference) 与 [Skills](https://www.codebuddy.ai/docs/cli/skills) 描述工具名及 .codebuddy/skills/<name>/SKILL.md。项目发现与权限在 headless 下需实测，暂不加载外部 settings。

1. tools 选择内置工具，allowed_tools 与 MCP 全名组合，dontAsk、strict-mcp-config。先探测原生 WebSearch 和权限钩子。cwd 仅决定起点，不能代替隔离。路径和终端若无法可靠强制，改用受限 MCP。
2. 每会话独立 cwd。只读参考按操作者指定目录开放。脚本通过 Linux Bubblewrap 最小挂载、断网、限时执行，禁用宿主 Shell。审批绑定内容，拒绝高成本任务。保留教学证明原审批。
3. AssistantMessage 和 UserMessage 关联工具 ID，ResultMessage 记录 turns、usage、耗时，沿用 max_turns、工具预算、persist_session、resume 与短摘要降级。内部计费请求次数未知。
4. 外部资料单独缓存，历史项目仅参考，输出独立保存。优先公开 API 和可追溯下载。批量索引、八项 Skills、项目级管理及科研实验扩展留后续。

## 实测补记

确认 SDK 通过 _binary.get_cli_path() 选择 venv/bin 所属包中的 codebuddy-headless.exe。直接运行该文件 --version 得到 2.184.0，系统 npm CLI 为 2.187.0。后者的 help 仅作参考。

| 能力 | 可信度与决策 |
|---|---|
| 原生文件、目录、搜索、编辑 | 已实测 Read、Write、Edit、Glob、Grep。编程走原生工具，执行转审批工具 |
| 与 MCP 并用 | 同轮验证，保留 SDK query 和内嵌注册 |
| 项目 Skills | 临时 cwd 下 .codebuddy/skills/research-check/SKILL.md 配合 setting_sources=["project"] 与 Skill 工具，随机值校验成功。生产保持 setting_sources=[]，待阶段 4 只加载受控目录 |
| 联网 | WebSearch 已实测。WebFetch 有官方文档，未放开，下载改用可检查重定向和字节的 MCP |
| 隔离 | cwd 已实测，原生工具由 PreToolUse 约束。任意宿主命令不支持，WSL 小程序另测 |
| 过程 | SDK 的 AssistantMessage 工具块和 UserMessage 结果块可按 ID 关联，MCP 由 Recorder 留痕 |
| 权限和成本 | 实测 hook 拒绝 Read、WebSearch，预算和审批另有测试。SDK 未提供可核验账单次数 |
| 恢复 | 两轮同 session_id。旧会话目录迁移未保证，失效可回退短摘要。跨会话项目共享尚未实现 |
