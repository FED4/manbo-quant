# manbo-quant HANDOVER

## 项目概述
AI-powered 多视角投资分析平台，整合 stock-monitor 量化监控 + 6个投资视角 skill。

## 当前状态: v0.1.0 完成
- **Milestone 1**: ✅ 项目骨架 + 代码迁移
- **Milestone 2**: ✅ 基本面数据管线
- **Milestone 3**: ✅ 评分引擎 + 报告
- **Milestone 4**: ✅ 联调 + cron 集成

## 已完成
- 项目结构 `~/manbo-quant/` (24 files, 4067 LOC)
- Git repo 初始化 (master branch)
- `pyproject.toml` + `config.yaml`
- 存储层: `storage/db.py` (7 tables: stock_pool, alert_rules, daily_snapshots, alert_history, fundamentals, sec_filings, analysis_scores, supply_chain_nodes, positions)
- 数据层:
  - `data/market.py` (← fetcher.py, 腾讯/新浪/yfinance)
  - `data/fundamentals.py` (yfinance financials + akshare A股)
  - `data/sec.py` (edgartools 13F/insider/filings, 需安装 edgartools)
  - `data/cache.py` (JSON 磁盘缓存, 4h TTL)
- 分析层: `analysis/technical.py`, `analysis/screening.py`, `analysis/scoring.py` (四维评分: 技术30%+基本面30%+供应链20%+宏观20%)
- 策略层: `strategies/brick_chart.py`, `sell_signals.py`, `trend_pullback.py`, `position.py`
- 报告层: `reports/daily.py`
- CLI: `cli.py` + wrapper `~/bin/manbo-quant`
- 数据迁移: 276只股票从旧 stock-monitor DB 导入
- stock-monitor SKILL.md 已更新指向 manbo-quant CLI
- cron 报告脚本: `~/bin/mq-daily-report`

## CLI 用法
```bash
manbo-quant quote 600519        # 行情
manbo-quant analyze 600519      # 技术分析
manbo-quant score 600519        # 多维度评分
manbo-quant fund 600519 --save  # 基本面
manbo-quant pool list           # 股票池
manbo-quant screen              # 预警扫描
manbo-quant report              # 日报
```

## 后续方向
1. **独立 venv**: 当前依赖 stock-monitor venv，应创建独立虚拟环境
2. **推送到 GitHub**: 需要 GitHub token 推送到 fed4/manbo-quant
3. **供应链数据**: 接入 SEC 10-K NLP 提取供应链关系（scoring.py 的 supply_chain 维度）
4. **宏观数据**: 接入利率/CPI/PMI 等（scoring.py 的 macro 维度）
5. **评分校准**: 当前权重硬编码，需要回测调优
6. **cron 渐进迁移**: 现有 20 个 cron 任务逐步切换到 manbo-quant CLI
7. **Web UI**: FastAPI + 简单仪表板（可选）

## 技术债务
- screening.py import 路径需验证（from manbo_quant.data.market）
- yfinance 限流问题（需加缓存/限流逻辑）
- edgartools 未安装（pip install edgartools）
- 评分权重硬编码，后续应从 config.yaml 读取
