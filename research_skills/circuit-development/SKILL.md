---
name: circuit-development
description: 小型 Circom 证明开发
---
说明公开信号顺序、私有输入、有限域范围及相等规则。用 Write 自行创建根目录 main.circom (Circom 2，无外部库)、input.json 和 reference.py。仅使用可公开的合成输入。reference.py 读取 /src/input.json 独立计算并只打印 JSON 数组，顺序为所有公开输出后接公开输入。调用 run_code(file='main.circom') 自动带入两文件。审批后核对见证、数值、正常接受和首公开值改变后的明确拒绝。失败检查日志再重审，禁止把验证通过扩大为安全性或未绑定输入的真实性。
