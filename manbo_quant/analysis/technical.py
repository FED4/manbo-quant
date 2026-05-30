"""
analysis/technical.py — Technical indicator calculation engine
Uses pandas + ta library. Input: DataFrame with OHLCV columns.
"""
import pandas as pd
import ta

def compute_all(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all technical indicators on OHLCV DataFrame.
    Expects columns: open, high, low, close, volume.
    Returns DataFrame with indicator columns appended.
    """
    if df is None or len(df) < 2:
        return df

    df = df.copy()
    c = df['close']
    h = df['high']
    l = df['low']
    v = df['volume']

    # Moving Averages
    for w in [5, 10, 20, 60]:
        df[f'ma{w}'] = c.rolling(w).mean()

    # MACD (12, 26, 9)
    macd = ta.trend.MACD(c, window_slow=26, window_fast=12, window_sign=9)
    df['macd_dif'] = macd.macd()
    df['macd_dea'] = macd.macd_signal()
    df['macd_hist'] = macd.macd_diff()

    # KDJ (9, 3, 3)
    k = ta.momentum.StochasticOscillator(h, l, c, window=9, smooth_window=3)
    df['kdj_k'] = k.stoch()
    df['kdj_d'] = k.stoch_signal()
    df['kdj_j'] = 3 * df['kdj_k'] - 2 * df['kdj_d']

    # RSI
    for w in [6, 12, 24]:
        df[f'rsi{w}'] = ta.momentum.RSIIndicator(c, window=w).rsi()

    # Bollinger Bands (20, 2)
    boll = ta.volatility.BollingerBands(c, window=20, window_dev=2)
    df['boll_upper'] = boll.bollinger_hband()
    df['boll_mid'] = boll.bollinger_mavg()
    df['boll_lower'] = boll.bollinger_lband()

    # ATR (14)
    df['atr14'] = ta.volatility.AverageTrueRange(h, l, c, window=14).average_true_range()

    # Volume Ratio (today's vol / MA5 vol)
    vol_ma5 = v.rolling(5).mean()
    df['volume_ratio'] = v / vol_ma5.replace(0, pd.NA)

    return df

def get_latest_indicators(df: pd.DataFrame) -> dict:
    """Extract the latest row of indicators as a dict."""
    if df is None or df.empty:
        return {}
    row = df.iloc[-1]
    keys = [
        'open', 'high', 'low', 'close', 'volume',
        'ma5', 'ma10', 'ma20', 'ma60',
        'macd_dif', 'macd_dea', 'macd_hist',
        'kdj_k', 'kdj_d', 'kdj_j',
        'rsi6', 'rsi12', 'rsi24',
        'boll_upper', 'boll_mid', 'boll_lower',
        'atr14', 'volume_ratio', 'pct_change',
    ]
    result = {}
    for k in keys:
        val = row.get(k)
        if pd.notna(val):
            result[k] = round(float(val), 4) if isinstance(val, float) else val
        else:
            result[k] = None
    if 'date' in row:
        result['date'] = str(row['date'])
    return result

def detect_signals(df: pd.DataFrame) -> list:
    """Detect technical signals from the latest 2 rows.
    Returns list of signal strings.
    """
    if df is None or len(df) < 2:
        return []

    signals = []
    cur = df.iloc[-1]
    prev = df.iloc[-2]

    # MACD golden cross / death cross
    if pd.notna(prev['macd_dif']) and pd.notna(prev['macd_dea']):
        if prev['macd_dif'] <= prev['macd_dea'] and cur['macd_dif'] > cur['macd_dea']:
            signals.append('MACD金叉')
        elif prev['macd_dif'] >= prev['macd_dea'] and cur['macd_dif'] < cur['macd_dea']:
            signals.append('MACD死叉')

    # MA crosses
    for fast, slow in [('ma5', 'ma10'), ('ma10', 'ma20')]:
        if pd.notna(prev[fast]) and pd.notna(prev[slow]):
            if prev[fast] <= prev[slow] and cur[fast] > cur[slow]:
                signals.append(f'{fast.upper()}上穿{slow.upper()}')
            elif prev[fast] >= prev[slow] and cur[fast] < cur[slow]:
                signals.append(f'{fast.upper()}下穿{slow.upper()}')

    # KDJ J extreme
    if pd.notna(cur['kdj_j']):
        if cur['kdj_j'] < -10:
            signals.append(f'KDJ_J超卖({cur["kdj_j"]:.1f})')
        elif cur['kdj_j'] > 100:
            signals.append(f'KDJ_J超买({cur["kdj_j"]:.1f})')

    # RSI extreme
    if pd.notna(cur.get('rsi6')):
        if cur['rsi6'] < 20:
            signals.append(f'RSI6超卖({cur["rsi6"]:.1f})')
        elif cur['rsi6'] > 80:
            signals.append(f'RSI6超买({cur["rsi6"]:.1f})')

    # Bollinger breakout
    if pd.notna(cur.get('boll_upper')) and pd.notna(cur['close']):
        if cur['close'] > cur['boll_upper']:
            signals.append('突破布林上轨')
        elif cur['close'] < cur['boll_lower']:
            signals.append('跌破布林下轨')

    # Volume surge
    if pd.notna(cur.get('volume_ratio')):
        if cur['volume_ratio'] > 2.0:
            signals.append(f'放量({cur["volume_ratio"]:.1f}倍)')
        elif cur['volume_ratio'] < 0.5:
            signals.append(f'缩量({cur["volume_ratio"]:.1f}倍)')

    # New high / new low (20-day)
    if len(df) >= 20:
        high20 = df['high'].iloc[-20:].max()
        low20 = df['low'].iloc[-20:].min()
        if cur['close'] >= high20:
            signals.append('创20日新高')
        elif cur['close'] <= low20:
            signals.append('创20日新低')

    return signals
