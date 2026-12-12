# 操作教程

在项目目录的 PowerShell 中启动。参考路径可省略，示例只向模型开放教学证明源码。更换时选用脱敏目录并新建会话。不要把整个用户主目录交给 Agent。

~~~powershell
$env:ZKML_REFERENCE = (Resolve-Path .\src\proof_runner).Path
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
~~~

在 http://localhost:8501 新建会话，输入自然语言。会话列表可恢复先前工作区。展开回答下的工具记录查参数、预览、耗时和用量。

1. 试问「调用 reference_code 列出文件，搜索 _verify，读实现并给文件行号，区分实现与测量。」目录查询用 path、query，单文件 path 配合从零开始的 offset 分段读。未配置时会提示。
2. 试问「用 WebSearch、IACR、OpenAlex 搜 zkGPT，查 W7165433366 的引用和被引，读 USENIX 正式版第 2 页，标注页码和链接。」resource_search 支持 openalex、arxiv、iacr、github、hf、zenodo、work、citing。引用 ID 只返回首批，不能当成完整引文网络。
3. 用 resource_fetch 读取公开链接。page 从 1 起，offset 从 0 起。ZIP 用 member 读小文本，无解压执行。同一会话默认复用校验过的缓存，refresh=true 重新获取。license_info 是来源声明，不能证明有授权。单次自动 6 MiB、每轮 12 MiB。超限先显示 URL 和上限，人工批准后限单次 32 MiB。更大文件、需登录、未知域名和签名跳转不支持。失败时选择其他合法公开来源。
4. 试问「查询同组历史摘要，用标准库写 Python 生成散点图 figure.svg，标注来源，提交审查。」在对话底部检查完整源码和摘要后批准或拒绝。已改代码必须重新提交。批准后由模型调用 run_code，查看返回 exit_code、log 和 files。运行失败后可让模型据诊断修改并重新申请。只支持单文件，不能读取宿主库和其他工作区文件。审查后可下载侧栏中的 figure.png、figure.svg、result.json、result.csv 和记录，打开不可信文件前先检查内容。
5. 教学矩阵证明仍走原审批卡，脚本和超限下载使用 Web 审查。正式研究实验只拟方案。不要将参考项目或下载代码当作可直接执行的脚本。

## 可选真实验收

项目根目录执行，使用虚拟环境。模型测试会消耗额度，真实验收会留下会话或产物。WSL 缺依赖时不会退回宿主执行。

~~~powershell
.venv\Scripts\python.exe -X utf8 -m tests.probe_native
.venv\Scripts\python.exe -X utf8 -m tests.skills_probe
.venv\Scripts\python.exe -X utf8 -m tests.research_live
.venv\Scripts\python.exe -X utf8 -m tests.resources_live
.venv\Scripts\python.exe -X utf8 -m tests.sandbox_smoke
.venv\Scripts\python.exe -X utf8 -m tests.review_live
~~~

resources_live 首次使用公开网络，之后会命中 public_smoke 缓存。sandbox_smoke 和 review_live 只对测试内固定的本地求和程序进行审批，后者通过 Streamlit AppTest 触发真实 SDK。请勿将这些测试改为批准任意已有审批单。
