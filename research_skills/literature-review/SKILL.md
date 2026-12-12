---
name: literature-review
description: 论文与代码覆盖范围
---
resource_search 或 WebSearch 找候选，优先用 resource_fetch 读取至少一篇论文方法正文及一个相关仓库真实文件。GitHub raw.githubusercontent.com 或 ZIP member，指定项目用 reference_code。注明版本或哈希、页码、文件与行号。区分摘要与正文，逐项列已证、未查、冲突与局限。避免反复搜标题，403 更换合法来源。

源码结论须检查调用链和数据来源，同目录出现两个实现不能证明一个调用另一个。检查外部输入、配置和常量来自哪里。resource_fetch 可用 find 查全文与源码，未覆盖页不能推断。
