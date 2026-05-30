"""
strategy_trend_pullback.py — 趋势中超买回踩选股策略

条件：
1. KDJ J < 5（超卖）
2. 知行短期趋势线 > 知行多空线（多头排列）
3. 知行短期趋势线 > 15日前值（趋势向上）
4. MACD DIF > 0 且 DEA > 0（零轴上方）

支持日线和周线双周期筛选
"""
import pandas as pd
import numpy as np
import logging
from manbo_quant.data.market import get_history, normalize_code, _a_prefix
from manbo_quant.storage.db import get_pool, log_alert

log = logging.getLogger("stock-monitor")


def ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def sma(series, n, m):
    """SMA(X, N, M) = (M*X + (N-M)*Y') / N where Y' is previous value"""
    result = series.copy().astype(float)
    alpha = m / n
    return result.ewm(alpha=alpha, adjust=False).mean()


def compute_zhixing_indicators(df, params=None):
    """计算知行指标。params=(P1,P2,P3,P4) 默认日线(14,28,57,114)"""
    P1, P2, P3, P4 = params or (14, 28, 57, 114)
    # 知行短期趋势线 = EMA(EMA(C,10),10)
    df['zhixing_short'] = ema(ema(df['close'], 10), 10)
    # 知行多空线 = (MA(P1)+MA(P2)+MA(P3)+MA(P4))/4
    df['zhixing_long'] = (
        df['close'].rolling(P1).mean() +
        df['close'].rolling(P2).mean() +
        df['close'].rolling(P3).mean() +
        df['close'].rolling(P4).mean()
    ) / 4
    return df


def compute_kdj(df, n=9, m1=3, m2=3):
    """计算KDJ"""
    low_n = df['low'].rolling(n).min()
    high_n = df['high'].rolling(n).max()
    rsv = (df['close'] - low_n) / (high_n - low_n) * 100
    rsv = rsv.replace([np.inf, -np.inf], 50).fillna(50)
    df['k'] = sma(rsv, m1, 1)
    df['d'] = sma(df['k'], m2, 1)
    df['j'] = 3 * df['k'] - 2 * df['d']
    return df


def compute_macd(df, fast=12, slow=26, signal=9):
    """计算MACD"""
    ema_fast = ema(df['close'], fast)
    ema_slow = ema(df['close'], slow)
    df['dif'] = ema_fast - ema_slow
    df['dea'] = ema(df['dif'], signal)
    return df


def screen_trend_pullback_daily(code: str, market: str = 'A') -> dict:
    """日线级别筛选"""
    df = get_history(code, market, days=250)
    if df is None or len(df) < 120:
        return None

    df = compute_zhixing_indicators(df)
    df = compute_kdj(df)
    df = compute_macd(df)

    cur = df.iloc[-1]

    # Check NaN
    if pd.isna(cur.get('j')) or pd.isna(cur.get('zhixing_short')) or \
       pd.isna(cur.get('zhixing_long')) or pd.isna(cur.get('dif')) or \
       pd.isna(cur.get('dea')):
        return None

    # 条件1: J < 5
    cond1 = cur['j'] < 5

    # 条件3.1: 知行短期 > 知行多空
    cond3_1 = cur['zhixing_short'] > cur['zhixing_long']

    # 条件3.2: 知行短期 > 15日前
    if len(df) > 15:
        cond3_2 = cur['zhixing_short'] > df['zhixing_short'].iloc[-16]
    else:
        cond3_2 = False

    # 条件4: DIF > 0 且 DEA > 0
    cond4 = cur['dif'] > 0 and cur['dea'] > 0

    all_met = cond1 and cond3_1 and cond3_2 and cond4

    return {
        'code': code,
        'market': market,
        'close': round(cur['close'], 2),
        'pct_change': round(cur.get('pct_change', 0) or 0, 2),
        'j': round(cur['j'], 2),
        'k': round(cur['k'], 2),
        'd': round(cur['d'], 2),
        'dif': round(cur['dif'], 4),
        'dea': round(cur['dea'], 4),
        'zhixing_short': round(cur['zhixing_short'], 2),
        'zhixing_long': round(cur['zhixing_long'], 2),
        'cond1_j_lt5': cond1,
        'cond3_1_zhixing_bull': cond3_1,
        'cond3_2_zhixing_up': cond3_2,
        'cond4_macd_above0': cond4,
        'all_daily': all_met,
    }


def screen_trend_pullback_weekly(code: str, market: str = 'A') -> dict:
    """周线级别筛选 — 先获取日线再聚合为周线，知行参数按1/5缩放"""
    df = get_history(code, market, days=600)
    if df is None or len(df) < 150:
        return None

    # 日线 → 周线聚合
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date')
    weekly = df.resample('W').agg({
        'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum'
    }).dropna()
    weekly = weekly.reset_index()
    weekly['date'] = weekly['date'].dt.strftime('%Y-%m-%d')

    if len(weekly) < 30:
        return None

    # 周线知行参数：日线参数/5，向上取整（P1=3,P2=6,P3=12,P4=23）
    weekly = compute_zhixing_indicators(weekly, params=(3, 6, 12, 23))
    weekly = compute_kdj(weekly)
    weekly = compute_macd(weekly)

    cur = weekly.iloc[-1]

    if pd.isna(cur.get('j')) or pd.isna(cur.get('zhixing_short')) or \
       pd.isna(cur.get('zhixing_long')) or pd.isna(cur.get('dif')) or \
       pd.isna(cur.get('dea')):
        return None

    cond1 = cur['j'] < 5
    cond3_1 = cur['zhixing_short'] > cur['zhixing_long']
    cond3_2 = cur['zhixing_short'] > weekly['zhixing_short'].iloc[-16] if len(weekly) > 15 else False
    cond4 = cur['dif'] > 0 and cur['dea'] > 0
    all_met = cond1 and cond3_1 and cond3_2 and cond4

    return {
        'code': code,
        'weekly_close': round(cur['close'], 2),
        'weekly_j': round(cur['j'], 2),
        'weekly_dif': round(cur['dif'], 4),
        'weekly_dea': round(cur['dea'], 4),
        'weekly_zhixing_short': round(cur['zhixing_short'], 2),
        'weekly_zhixing_long': round(cur['zhixing_long'], 2),
        'weekly_cond1': cond1,
        'weekly_cond3_1': cond3_1,
        'weekly_cond3_2': cond3_2,
        'weekly_cond4': cond4,
        'all_weekly': all_met,
    }


def screen_all_stocks(market='A'):
    """全量筛选股票池"""
    pool = get_pool(active_only=True)
    if market:
        pool = [s for s in pool if s['market'] == market]

    daily_hits = []
    weekly_hits = []
    both_hits = []

    for stock in pool:
        code = stock['code']
        mkt = stock['market']
        name = stock['name']

        try:
            d_result = screen_trend_pullback_daily(code, mkt)
            w_result = screen_trend_pullback_weekly(code, mkt)

            if d_result and d_result['all_daily']:
                d_result['name'] = name
                daily_hits.append(d_result)

            if w_result and w_result['all_weekly']:
                w_result['name'] = name
                weekly_hits.append(w_result)

            # 日线+周线都满足
            if d_result and w_result and d_result['all_daily'] and w_result['all_weekly']:
                merged = {**d_result, **w_result, 'name': name}
                both_hits.append(merged)

        except Exception as e:
            log.warning(f"Screen error {code}: {e}")

        import time
        time.sleep(0.3)  # rate limit

    return {
        'daily_only': daily_hits,
        'weekly_only': weekly_hits,
        'both': both_hits,
    }


def format_results(results: dict) -> str:
    """格式化输出结果"""
    lines = []

    if results['both']:
        lines.append(f"=== 日线+周线同时满足 ({len(results['both'])}只) ===")
        for r in results['both']:
            lines.append(
                f"  {r['name']}({r['code']}) "
                f"收盘:{r['close']} 涨跌:{r['pct_change']}% "
                f"J={r['j']:.1f} DIF={r['dif']:.4f} "
                f"周J={r['weekly_j']:.1f} 周DIF={r['weekly_dif']:.4f}"
            )

    if results['daily_only']:
        # Exclude those already in 'both'
        both_codes = {r['code'] for r in results['both']}
        daily_only = [r for r in results['daily_only'] if r['code'] not in both_codes]
        if daily_only:
            lines.append(f"\n=== 仅日线满足 ({len(daily_only)}只) ===")
            for r in daily_only:
                lines.append(
                    f"  {r['name']}({r['code']}) "
                    f"收盘:{r['close']} 涨跌:{r['pct_change']}% "
                    f"J={r['j']:.1f} DIF={r['dif']:.4f} "
                    f"知行短={r['zhixing_short']:.2f} 知行长={r['zhixing_long']:.2f}"
                )

    if results['weekly_only']:
        both_codes = {r['code'] for r in results['both']}
        weekly_only = [r for r in results['weekly_only'] if r['code'] not in both_codes]
        if weekly_only:
            lines.append(f"\n=== 仅周线满足 ({len(weekly_only)}只) ===")
            for r in weekly_only:
                lines.append(
                    f"  {r['name']}({r['code']}) "
                    f"周收盘:{r['weekly_close']} "
                    f"周J={r['weekly_j']:.1f} 周DIF={r['weekly_dif']:.4f}"
                )

    if not lines:
        lines.append("无股票满足趋势中超买回踩条件")

    return "\n".join(lines)


if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

    mkt = sys.argv[1] if len(sys.argv) > 1 else 'A'
    print(f"正在筛选 {mkt} 股票池 (趋势中超买回踩) ...")
    results = screen_all_stocks(market=mkt)
    print(format_results(results))
