# manbo-quant HANDOVER

## 项目概述
AI-powered 多视角投资分析平台，整合 stock-monitor 量化监控 + 6个投资视角 skill。

## 当前状态
- **Milestone 1**: ✅ 项目骨架 + 代码迁移完成
- **Milestone 2**: ✅ 基本面数据管线完成
- **Milestone 3**: ✅ 评分引擎 + 报告基础版完成
- **Milestone 4**: 🔄 联调 + cron 集成 (进行中)

## 已完成
- 项目结构 `~/manbo-quant/` 创建
- `pyproject.toml` + `config.yaml`
- 存储层: `storage/db.py` (扩展表: +fundamentals, +sec_filings, +analysis_scores, +supply_chain_nodes, +positions)
- 数据层:
  - `data/market.py` (← fetcher.py, 腾讯/新浪/yfinance)
  - `data/fundamentals.py` (yfinance financials + akshare A股) ✅
  - `data/sec.py` (edgartools 13F/insider/filings) ✅
  - `data/cache.py` (JSON 磁盘缓存) ✅
- 分析层: `analysis/technical.py`, `analysis/screening.py`, `analysis/scoring.py` (多维度评分)
- 策略层: `strategies/brick_chart.py`, `sell_signals.py`, `trend_pullback.py`, `position.py`
- 报告层: `reports/daily.py`
- CLI: `cli.py` (quote/analyze/score/pool/screen/fund/report)
- 数据迁移: 276只股票 + 85条快照从旧DB导入
- 安装: `pip install -e .` 在 stock-monitor venv 中成功

## CLI 用法
```bash
VENV=/home/ubuntu/.claude/skills/stock-monitor/venv/bin
$VENV/python -m manbo_quant.cli <command>

# quote 600519 / AAPL
# analyze 600519
# score 600519
# fund 600519 --save
# pool list / add / remove
# screen
# report
```

## 下一步 (Milestone 4)
- CLI 端到端联调测试
- 配置 cron 定时任务 (替代现有 stock-monitor cron)
- 飞书通知格式适配
- 更新 stock-monitor SKILL.md 指向新 CLI

## 技术债务
- screening.py 中 import 路径可能有问题 (from manbo_quant.data.market import...)
- 需要为 manbo-quant 创建独立 venv (目前依赖 stock-monitor venv)
- 评分权重硬编码，后续应从 config.yaml 读取
- supply_chain 和 macro 评分是 stub，需要实际数据
