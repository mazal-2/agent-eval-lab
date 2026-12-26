# 导购 Agent 评测实战

用固定商品、同一批题和同一份评分表，对比一次读完商品卡与先初筛再按 SKU 取详情的流程。练习包括建题、跑 Agent、查事实、算指标和复测。

## 先跑一题

需要 Git 和 Python 3.10+。克隆当前仓库后，在仓库根目录运行：

```bash
git clone https://github.com/mazal-2/agent-eval-lab.git
cd agent-eval-lab
python lab.py replay --case R15
python lab.py replay
```

Windows 也可以用 `py -3`。回放使用人工构造的教学输出，默认无需模型密钥或额外 Python 包。先打开 `results/replay/runs.json`，找到 R15 的单轮记录：

1. 看 `items` 的 SKU 和 `claims`，在 [商品快照](data/products.json) 找回同一个 SKU。
2. 对照 [题目与标注](data/cases.json)，检查用户的硬条件和软偏好，再看 [评分表](data/rubric.json)。
3. 检查 `invalid_claim_records` 和 `cross_sku_candidates`。前者表示无法由当前 SKU 支持的事实，后者列出可能来源；要确认跨商品错配，仍需对照原文。
4. 在 `comparison.json` 对照两版的 Core、商品事实错误和候选保留。回放中的差异来自预设样例，用来练习核查和读指标。

## 用自己的模型实际跑

配置一个提供 Chat Completions 接口的模型。以下是 PowerShell 示例，`MODEL_BASE_URL` 填到 API 基地址，例如你的服务文档提供的 `https://你的服务/v1`，程序会追加 `/chat/completions`。

```powershell
$env:MODEL_BASE_URL = '你的 API 基地址'
$env:MODEL_NAME = '你的模型 ID'
$env:MODEL_API_KEY = Read-Host '模型 API Key' -MaskInput
python lab.py live --case R15 --judge
python lab.py live --judge
```

最后一条会跑 15 题，全部进入排序时共有 45 次 Agent 调用，`--judge` 最多再加 30 次评审。建议先跑单题确认额度和接口。可设 `JUDGE_MODEL` 更换评审模型。程序评分和 LLM Judge 原始意见分别保存在 `results/live/runs.json`；用同一个模型评审时，它与 Agent 仍是两次独立调用。失败保留原因，指标保留成功分母与尝试数；本项目的线上调用耗时仅统计 Agent 模型请求。

## 从 Langfuse 看运行

可使用现有 Langfuse 项目，也可按 [Langfuse Docker Compose 指南](https://langfuse.com/self-hosting/deployment/docker-compose) 本地部署。需要观测时先安装 `python -m pip install -r requirements-observability.txt`，创建项目并在终端配置 `LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY`、`LANGFUSE_BASE_URL`。运行一题后，按 `one_pass.R15` 和 `two_pass.R15` 查找记录，比较 shortlist、按 SKU 取详情以及最终排序的输入输出。API 密钥由读者配置。

可以把 [AI 编程助手执行指引](docs/ASSISTED_SETUP.md) 交给 Codex 或 Claude Code，先完成回放，再根据已有环境接入模型和 Langfuse。

## 实验材料

- [架构、评分口径与扩展练习](docs/LAB_GUIDE.md)
- [试验提示词](prompts/)与 [历史实验参考](docs/historical-prompts/)
- [50 款模拟商品](data/products.json)、[15 题和合格集合](data/cases.json)、[五项 Core](data/rubric.json)
- [CARTBench](https://github.com/Da1yuqin/CARTBench) 是逐题 rubric 的参考来源，当前项目使用自己的题目与评分实现。

## 博客的真实商品数据

博客实验中的手机壳来自 [McAuley Lab · Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023) 的历史商品元数据，实验按 ASIN 构建了固定商品快照。

本仓库的 `data/products.json` 是可以随仓库克隆的模拟快照，用于练习同一套评测流程。原始数据可通过上面的 Hugging Face 页面获取。当前 runner 使用随仓库提供的模拟数据和对应标注，真实商品快照的导入与标注流程另需准备。
