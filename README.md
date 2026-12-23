# US Stock Hot Quant Paper — 美股热门量化模拟盘（$5,000 纯模拟）

参考 2026-12-23 当天 GitHub 最热门的美股/量化交易仓库的设计思路，新建的**纯模拟**库：
单账户 **$5,000** 前向模拟，多分析师多空辩论打分 + 风控经理限仓，每日报告。
不连券商、不下真单、不填 API key、零依赖（Python 标准库），GitHub Actions 每 15 分钟跑一次并自动提交账本。

## 参考了谁（2026-12-23 查，star/fork 为当日数）

**最近热门（近一周涨星最快一档）：**

| 仓库 | Star | 说明 | 本库借鉴点 |
|---|---|---|---|
| TauricResearch/TradingAgents | ~127k | 多智能体 LLM 模拟交易公司：基本面/情绪/新闻/技术分析师多空辩论，交易员+风控经理拍板 | 分析师投票 → 多空辩论分 → 风控限仓的结构（本库用确定性规则替代 LLM，免 key 免费跑） |
| ZhuLinsen/daily_stock_analysis | ~78.5k（7 天 +1,132） | AI 每日股票分析报告推送 | 每日报告 `reports/latest.md`：净值、目标仓位、每标的分析师投票表 |
| HKUDS/Vibe-Trading | ~42.9k（单日 +741） | 个人交易智能体工具箱：行情、回测、量化研究库、订单执行 | 一条命令跑完整流程：数据→信号→风控→记账→报告 |

**经典引擎（全时 star 最高一档）：**

| 仓库 | Star | Fork | 本库借鉴点 |
|---|---|---|---|
| mementum/backtrader | ~24.0k | — | 事件驱动：feed / strategy / broker / analyzer 分离 |
| QuantConnect/Lean | ~23.1k | ~5.6k | 策略与执行解耦、风险模型独立 |
| quantopian/zipline | ~20.3k | ~5.1k | 无未来函数：只用已完成日线信号 |
| microsoft/qlib | ~51.3k | — | 因子/信号流水线分层 |

只借鉴架构与产品形态，**不复制任何仓库代码**。

## 策略规则（预先写死）

- 标的 10 个：SPY、QQQ、NVDA、MSFT、AAPL、AMZN、META、GOOGL、AVGO、COST。
- 5 位「分析师」对每标的投票（-1 空 ~ +1 多）：趋势（50 日均线）、动量（20 日）、
  价值/均值回归代理（RSI）、风险（波动率）、大盘 regime（SPY 趋势）。
- 多空辩论分 = 加权投票 × 一致性折扣（分歧越大仓位越保守）。
- 风控经理：总敞口 ≤95%（大盘波动高时自动降到 70%/45%），单标的 ≤25%；
  做空只做最弱 2 个、且仅在大盘 regime 转空时，空头总敞口 ≤15%。
- 成本：单边 7 bps、借券 1%/年代理、调仓带 3% 防 churn；信号只用已完成日线。
- 记账：`state.json`、`ledger.csv`、`trades.csv`、`reports/latest.md`，
  `archive/YYYY-MM-DD/` 存每日快照。
- 与现有 5 库（价值/成长/宏观/加密/外汇，各 18 策略含做空与 $2,000 期权）并行比较；
  满 20 个前向交易日后按收益率评主力，挑战者须高出 2% 才换。

## 本地跑

```bash
python3 -m unittest test_paper -v
python3 paper.py --check
python3 paper.py
```

数据源 Yahoo Finance 免费日线，无需 API key。

## 上 GitHub Actions（免费）

1. 建公开仓库 `us-stock-hot-quant-paper`，把本目录文件推上去。
2. 仓库 Actions 页新建 workflow，贴入 `.github/workflows/paper.yml`（App 无 workflows 权限，必须本人贴一次）。
3. 点 Run workflow 跑第一次；之后每 15 分钟自动跑、自动提交账本。

## 风险与免责

纯模拟：不连券商/交易所、不下真单、无 API key。实盘做空原门槛不变：
IBKR 保证金账户净值 ≥ US$2,000 后才谈多空，且须用户另行明确授权。
模拟收益不代表实盘；价格代理信号非任何投资人本人公式。非投资建议。
