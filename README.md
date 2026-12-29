# CodeBuddy ZKML 科研工作台 · Demo 2.4

> **后续开发入口**　[课程版功能缺口、任务认领与验收表](docs/course-roadmap.md) · 先认领 A1、B1、C1、E1。Demo 2.4 是已交付基线，课程版将补齐多模态加工、审核语料 RAG、独立 Web 前端、推理可视化、数学验证、科研迭代和 Agent 评测。

输入研究问题，按需读公开论文、指定项目和代码。Agent 可以写多文件小程序及 Circom 电路，用户检查完整快照后，在本地断网环境执行。仅供本机可信单用户使用。请使用可公开的合成输入，源码、输入和会话会留档，模型会接收工具结果。

[操作与复现](docs/demo-guide.md) · [验收记录](docs/demo-acceptance.md) · [Demo 范围](ZKML_Demo_开发执行方案.md) · [后续团队交接](ZKML_完整项目方案.md)

## 运行现有环境

在 zkproof-agent 根目录的 PowerShell 中执行。参考目录可省略，只指定已脱敏的本地目录。

```powershell
$env:ZKML_REFERENCE = (Resolve-Path .\src\proof_runner).Path
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8513
```

打开 http://127.0.0.1:8513 。命令行对话使用 `.venv\Scripts\python.exe -m src.cli --chat`，审批在 Web 中进行。只需初次配置登录，留意模型与网络费用。系统 CLI 与 SDK 自带 headless 版本可能不同。

## 新环境

需要 Windows、Python 3.13、CodeBuddy 登录及可用模型、Node/npm，执行还需 WSL2 的 Ubuntu x86_64、python3、bubblewrap、coreutils、util-linux 和 g++。必须允许 Ubuntu 创建隔离命名空间。项目位于 WSL 可访问的 Windows 本地磁盘。模型通过环境变量 ZKML_MODEL 配置。新环境安装命令如下，已有环境不要重建密钥或覆盖数据。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci --prefix tools_proof --ignore-scripts
npm install --prefix artifacts/runtime --ignore-scripts --force node-linux-x64@22.16.0 --no-audit --no-fund
```

最后一条仅在 Windows 下载用于 WSL 的 Linux 运行时，不用 Windows 运行该二进制。证明需要 `tools_proof/work/pot12_final.ptau`。现有项目已准备。新副本没有该文件时先审查 `tools_proof/setup.py`，只在空白测试环境执行 `.venv\Scripts\python.exe tools_proof/setup.py` 创建实验参数及旧回归夹具。仅供本地实验。默认工作台无需构建旧 FTS、旧实验库或连接科研服务器。

## 测试

```powershell
.venv\Scripts\python.exe -X utf8 -m tests.demo_clean
```

此命令在临时副本先验空库启动、多文件和小电路，再运行 17 项单测和 23 项旧回归。需要完整证明依赖、本机硬链接权限和临时空间。其他真实联网验收在操作指南中列出。旧版 docs/research-* 和更早文档仅为历史记录。
