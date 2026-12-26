# 交给 Codex 或 Claude Code

请在当前仓库帮我走完一次导购评测练习。我想亲手看懂为什么一种输出会把商品信息配错，以及运行后该看哪些指标。

1. 验证 Python 3.10+，运行 `python lab.py replay --case R15`。打开 runs.json，找出其中单轮和两轮的推荐 SKU，带我对照 data/products.json 与 data/cases.json。
2. 运行 `python lab.py replay`，带我读 comparison.json 的成功题数、Core 和商品事实错误。解释为什么同商品跨字段引用可以成立，并区分错配证据与可能来源。
3. 如果我已配置模型环境变量，运行 `python lab.py live --case R15 --judge`。保留原始输出，检查失败或 Judge 的判定。接口配置未知时，继续做本地回放，并告诉我需要配置的变量名。
4. 如果我希望看 trace，先使用已有 Langfuse 项目。若需本地安装，按 README 的官方指南部署，确认容器就绪后只跑一题验证。
5. 告诉我哪里可以改提示词、标注或候选数量。选一个改动，先保存前一次 results，再用同一题复测。

将 API 密钥留在进程环境。运行全量 live 前先告知预计请求次数。
