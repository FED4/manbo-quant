"""
screener.py — Quantitative condition screening engine
Evaluates alert rules against latest indicator data.
"""
import json
import logging
from datetime import datetime
from manbo_quant.storage.db import get_rules, log_alert, save_snapshot, get_pool
from manbo_quant.data.market import get_history
from manbo_quant.analysis.technical import compute_all, get_latest_indicators, detect_signals

log = logging.getLogger("stock-monitor")

# ── Condition Evaluators ──

def eval_condition(indicators: dict, rule_type: str, params: dict) -> bool:
    """Evaluate a single condition against indicator data."""
    close = indicators.get('close')
    if close is None:
        return False

    if rule_type == 'price_above':
        return close > params.get('break_price', float('inf'))
    elif rule_type == 'price_below':
        return close < params.get('support_price', 0)
    elif rule_type == 'pct_change_gt':
        pct = indicators.get('pct_change', 0) or 0
        return pct > params.get('threshold', 0)
    elif rule_type == 'pct_change_lt':
        pct = indicators.get('pct_change', 0) or 0
        return pct < params.get('threshold', 0)
    elif rule_type == 'volume_ratio_gt':
        vr = indicators.get('volume_ratio') or 0
        return vr > params.get('ratio', 2)
    elif rule_type == 'volume_surge':
        vr = indicators.get('volume_ratio') or 0
        return vr > params.get('ratio', 2)
    elif rule_type == 'rsi_above':
        rsi = indicators.get('rsi6') or indicators.get('rsi14')
        return rsi is not None and rsi > params.get('threshold', 70)
    elif rule_type == 'rsi_below':
        rsi = indicators.get('rsi6') or indicators.get('rsi14')
        return rsi is not None and rsi < params.get('threshold', 30)
    elif rule_type == 'kdj_j_below':
        j = indicators.get('kdj_j')
        return j is not None and j < params.get('threshold', -10)
    elif rule_type == 'kdj_j_above':
        j = indicators.get('kdj_j')
        return j is not None and j > params.get('threshold', 100)
    elif rule_type == 'macd_golden_cross':
        return 'MACD金叉' in params.get('_signals', [])
    elif rule_type == 'macd_death_cross':
        return 'MACD死叉' in params.get('_signals', [])
    elif rule_type == 'ma_cross_up':
        fast = params.get('fast', 'ma5')
        slow = params.get('slow', 'ma20')
        f = indicators.get(fast)
        s = indicators.get(slow)
        return f is not None and s is not None and f > s
    elif rule_type == 'ma_cross_down':
        fast = params.get('fast', 'ma5')
        slow = params.get('slow', 'ma20')
        f = indicators.get(fast)
        s = indicators.get(slow)
        return f is not None and s is not None and f < s
    elif rule_type == 'boll_upper_break':
        bu = indicators.get('boll_upper')
        return bu is not None and close > bu
    elif rule_type == 'boll_lower_break':
        bl = indicators.get('boll_lower')
        return bl is not None and close < bl
    elif rule_type == 'new_high':
        return '创20日新高' in params.get('_signals', [])
    elif rule_type == 'new_low':
        return '创20日新低' in params.get('_signals', [])
    else:
        log.warning(f"Unknown rule type: {rule_type}")
        return False

def format_alert_message(code: str, name: str, market: str, rule_type: str,
                         params: dict, indicators: dict) -> str:
    """Format alert notification message."""
    close = indicators.get('close', '?')
    pct = indicators.get('pct_change', 0) or 0
    pct_str = f"+{pct:.2f}%" if pct > 0 else f"{pct:.2f}%"

    rule_desc = {
        'price_above': f"突破 {params.get('break_price','?')}",
        'price_below': f"跌破 {params.get('support_price','?')}",
        'pct_change_gt': f"涨幅超 {params.get('threshold','?')}%",
        'pct_change_lt': f"跌幅超 {params.get('threshold','?')}%",
        'volume_ratio_gt': f"量比>{params.get('ratio','?')}",
        'volume_surge': f"放量(量比>{params.get('ratio','?')})",
        'rsi_above': f"RSI超买>{params.get('threshold','?')}",
        'rsi_below': f"RSI超卖<{params.get('threshold','?')}",
        'kdj_j_below': f"KDJ-J<{params.get('threshold','?')}",
        'kdj_j_above': f"KDJ-J>{params.get('threshold','?')}",
        'macd_golden_cross': "MACD金叉",
        'macd_death_cross': "MACD死叉",
        'ma_cross_up': f"均线多头{params.get('fast','ma5')}>{params.get('slow','ma20')}",
        'ma_cross_down': f"均线空头{params.get('fast','ma5')}<{params.get('slow','ma20')}",
        'boll_upper_break': "突破布林上轨",
        'boll_lower_break': "跌破布林下轨",
        'new_high': "创20日新高",
        'new_low': "创20日新低",
    }.get(rule_type, rule_type)

    lines = [
        f"📊 【{name}】({code}) 触发预警",
        f"条件: {rule_desc}",
        f"现价: {close}  涨跌: {pct_str}",
    ]
    # Add key indicators
    extras = []
    if indicators.get('volume_ratio'):
        extras.append(f"量比={indicators['volume_ratio']:.1f}")
    if indicators.get('rsi6'):
        extras.append(f"RSI6={indicators['rsi6']:.1f}")
    if indicators.get('kdj_j') is not None:
        extras.append(f"J={indicators['kdj_j']:.1f}")
    if indicators.get('macd_hist') is not None:
        extras.append(f"MACD柱={indicators['macd_hist']:.4f}")
    if extras:
        lines.append("指标: " + " | ".join(extras))

    return "\n".join(lines)


# ── Main Screening Logic ──

def screen_stock(code: str, market: str) -> list:
    """Screen a single stock against all its enabled rules.
    Returns list of (rule, message) tuples for triggered rules.
    """
    # Fetch history and compute indicators
    df = get_history(code, market, days=120)
    if df is None or df.empty:
        log.warning(f"No data for {code}")
        return []

    df = compute_all(df)
    indicators = get_latest_indicators(df)
    signals = detect_signals(df)

    # Save snapshot
    if indicators.get('date'):
        save_snapshot(code, indicators['date'], indicators)

    # Get rules for this stock
    rules = get_rules(code=code, enabled_only=True)

    triggered = []
    for rule in rules:
        params = dict(rule['params'])
        params['_signals'] = signals  # inject detected signals
        if eval_condition(indicators, rule['rule_type'], params):
            # Get stock name from pool
            pool = get_pool()
            name = next((s['name'] for s in pool if s['code'] == code), code)
            msg = format_alert_message(code, name, market, rule['rule_type'],
                                       rule['params'], indicators)
            triggered.append((rule, msg))
            log_alert(code, rule['rule_type'], msg)

    # Also check for detected signals even without explicit rules
    return triggered

def screen_all(market: str = None) -> list:
    """Screen all active stocks in pool.
    Returns all triggered alerts as list of messages.
    """
    pool = get_pool(active_only=True)
    if market:
        pool = [s for s in pool if s['market'] == market]

    all_alerts = []
    for stock in pool:
        try:
            alerts = screen_stock(stock['code'], stock['market'])
            all_alerts.extend(msg for _, msg in alerts)
        except Exception as e:
            log.error(f"Screen error for {stock['code']}: {e}")

    return all_alerts


# ── CLI entry point ──

if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

    market_filter = sys.argv[1] if len(sys.argv) > 1 else None
    alerts = screen_all(market=market_filter)

    if alerts:
        print(f"触发 {len(alerts)} 条预警:")
        for msg in alerts:
            print(msg)
            print("---")
    else:
        print("无预警触发")
