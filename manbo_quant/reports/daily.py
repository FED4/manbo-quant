"""
reports/daily.py — Daily market scan report
"""
import logging
from datetime import datetime

log = logging.getLogger("manbo-quant")


def generate_daily_report(market: str = None) -> str:
    """Generate a daily scan report for all active stocks.

    Args:
        market: Optional market filter (A/HK/US)

    Returns:
        Formatted report string
    """
    from manbo_quant.storage.db import get_pool
    from manbo_quant.data.market import get_quote, get_history, normalize_code
    from manbo_quant.analysis.technical import compute_all, get_latest_indicators, detect_signals
    from manbo_quant.analysis.scoring import score_stock

    pool = get_pool(active_only=True)
    if market:
        pool = [s for s in pool if s['market'] == market]

    lines = [f"=== manbo-quant 日报 {datetime.now().strftime('%Y-%m-%d %H:%M')} ==="]
    lines.append(f"扫描 {len(pool)} 只股票\n")

    alerts = []
    gainers = []
    losers = []

    for stock in pool:
        try:
            code, mkt = stock['code'], stock['market']
            q = get_quote(code, mkt)
            if not q:
                continue

            pct = q.get('pct_change', 0) or 0
            name = q.get('name', stock.get('name', code))

            # Technical analysis
            df = get_history(code, mkt, days=120)
            signals = []
            ind = {}
            if df is not None and len(df) > 1:
                df = compute_all(df)
                ind = get_latest_indicators(df)
                signals = detect_signals(df)

            # Score
            sc = score_stock(code, mkt, ind, q)

            entry = {
                'code': code, 'name': name, 'market': mkt,
                'close': q.get('close'), 'pct': pct,
                'signals': signals, 'composite': sc['composite'],
            }

            if signals:
                alerts.append(entry)
            if pct > 3:
                gainers.append(entry)
            elif pct < -3:
                losers.append(entry)

        except Exception as e:
            log.debug(f"Report error for {stock['code']}: {e}")

    # Format report
    if alerts:
        lines.append(f"--- 信号预警 ({len(alerts)}) ---")
        for a in sorted(alerts, key=lambda x: abs(x['pct']), reverse=True):
            sig_str = ', '.join(a['signals'])
            lines.append(f"  {a['name']}({a['code']}) {a['close']} {a['pct']:+.2f}% | {sig_str}")

    if gainers:
        lines.append(f"\n--- 涨幅前5 ---")
        for g in sorted(gainers, key=lambda x: x['pct'], reverse=True)[:5]:
            lines.append(f"  {g['name']}({g['code']}) {g['close']} {g['pct']:+.2f}%")

    if losers:
        lines.append(f"\n--- 跌幅前5 ---")
        for l in sorted(losers, key=lambda x: x['pct'])[:5]:
            lines.append(f"  {l['name']}({l['code']}) {l['close']} {l['pct']:+.2f}%")

    if not alerts and not gainers and not losers:
        lines.append("今日无明显异常")

    return '\n'.join(lines)
