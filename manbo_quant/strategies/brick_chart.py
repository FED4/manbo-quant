"""
strategy_brick_chart.py — 砖形图共振买入策略 (ZXB1+砖形图)

完整TDX公式转Python，包含:
1. 砖型图计算
2. 知行趋势线 (白线/黄线/BBI)
3. SHORT/LONG 位置指标
4. 7种买入B信号 (存在B)
5. 黄柱 / X动能
6. 红绿判定 / 强红
7. 共振买入条件 (XG)
"""
import pandas as pd
import numpy as np
import logging
from manbo_quant.data.market import get_history, get_quote, normalize_code
from manbo_quant.storage.db import get_pool

log = logging.getLogger("stock-monitor")


# ── TDX helper functions ──────────────────────────────────────────────────────

def sma_tdx(series, n, m):
    """SMA(X, N, M) = (M*X + (N-M)*Y') / N"""
    return series.ewm(alpha=m / n, adjust=False).mean()


def hhv(series, n):
    """HHV(X, N) — N周期最高值"""
    return series.rolling(n, min_periods=1).max()


def llv(series, n):
    """LLV(X, N) — N周期最低值"""
    return series.rolling(n, min_periods=1).min()


def ref(series, n):
    """REF(X, N) — N周期前的值"""
    return series.shift(n)


def cross_above(a, b):
    """CROSS(A, B) — A上穿B"""
    return (a > b) & (a.shift(1) <= b.shift(1))


def tdx_count(condition, n):
    """COUNT(condition, N) — N周期内满足条件次数"""
    return condition.astype(int).rolling(n, min_periods=1).sum()


def tdx_every(condition, n):
    """EVERY(condition, N) — N周期内全满足"""
    return condition.astype(int).rolling(n, min_periods=1).min().astype(bool)


def tdx_exist(condition, n):
    """EXIST(condition, N) — N周期内至少满足一次"""
    return condition.astype(int).rolling(n, min_periods=1).max().astype(bool)


def hhvbars(series, n):
    """HHVBARS(X, N) — 距N周期内最高值的周期数"""
    return series.rolling(n, min_periods=1).apply(
        lambda x: len(x) - 1 - np.argmax(x), raw=True
    )


def barslast(condition):
    """BARSLAST(condition) — 距上次满足的周期数"""
    result = pd.Series(np.nan, index=condition.index, dtype=float)
    last_true = -1
    for i in range(len(condition)):
        if condition.iat[i]:
            last_true = i
        result.iat[i] = i - last_true if last_true >= 0 else np.nan
    return result


# ── Board type detection ─────────────────────────────────────────────────────

def is_wide_board(code):
    """判断是否宽振幅板块 (科创板/创业板/北交所, ±20%或±30%)"""
    code = str(code).strip().zfill(6)
    if code.startswith('68') or code.startswith('30'):
        return True
    if code[0] in ('4', '8'):
        return True
    return False


# ── Indicator computation ─────────────────────────────────────────────────────

def compute_all_indicators(df, code):
    """计算砖形图策略所需的全部中间指标，添加为 DataFrame 列"""
    c = df['close']
    o = df['open']
    h = df['high']
    l = df['low']
    v = df['volume']

    # ── 1. 砖型图 ──
    hhv_h4 = hhv(h, 4)
    llv_l4 = llv(l, 4)
    range_hl = (hhv_h4 - llv_l4).replace(0, np.nan)

    var1a = (hhv_h4 - c) / range_hl * 100 - 90
    var2a = sma_tdx(var1a, 4, 1) + 100
    var3a = (c - llv_l4) / range_hl * 100
    var4a = sma_tdx(var3a, 6, 1)
    var5a = sma_tdx(var4a, 6, 1) + 100
    var6a = var5a - var2a
    df['brick'] = np.where(var6a > 4, var6a - 4, 0)

    # ── 2. 趋势线 ──
    df['white_line'] = c.ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    df['yellow_line'] = (
        c.rolling(14, min_periods=1).mean() +
        c.rolling(28, min_periods=1).mean() +
        c.rolling(57, min_periods=1).mean() +
        c.rolling(114, min_periods=1).mean()
    ) / 4
    df['bbi'] = (
        c.rolling(3, min_periods=1).mean() + c.rolling(6, min_periods=1).mean() +
        c.rolling(12, min_periods=1).mean() + c.rolling(24, min_periods=1).mean()
    ) / 4

    # ── 3. SHORT / LONG 位置 ──
    range_sc = (hhv(c, 3) - llv(l, 3)).replace(0, np.nan)
    df['short_pos'] = (100 * (c - llv(l, 3)) / range_sc).replace([np.inf, -np.inf], 50).fillna(50)

    range_lc = (hhv(c, 31) - llv(l, 31)).replace(0, np.nan)
    df['long_pos'] = (100 * (c - llv(l, 31)) / range_lc).replace([np.inf, -np.inf], 50).fillna(50)

    # ── 4. KDJ ──
    rsv = ((c - llv(l, 9)) / (hhv(h, 9) - llv(l, 9)).replace(0, np.nan) * 100)
    rsv = rsv.replace([np.inf, -np.inf], 50).fillna(50)
    df['k'] = sma_tdx(rsv, 3, 1)
    df['d'] = sma_tdx(df['k'], 3, 1)
    df['j'] = 3 * df['k'] - 2 * df['d']

    # ── 5. RSI(3) ──
    lc = ref(c, 1)
    temp1 = (c - lc).clip(lower=0)
    temp2 = (c - lc).abs()
    sma_t2 = sma_tdx(temp2, 3, 1).replace(0, np.nan)
    df['rsi3'] = (sma_tdx(temp1, 3, 1) / sma_t2 * 100).replace([np.inf, -np.inf], 50).fillna(50)

    # ── 6. 板块判定 ──
    wide = is_wide_board(code)
    has_big_move = tdx_exist((c.pct_change() * 100) > 15, min(200, len(df)))
    is_wide = pd.Series(wide, index=df.index) | has_big_move
    df['amp_zone'] = np.where(is_wide, 8, 5)
    df['relax_factor'] = np.where(is_wide, 0.9, 1.0)

    # ── 7. 基础判定 ──
    df['day_amplitude'] = (h - l) / l.replace(0, np.nan) * 100
    df['day_pct_abs'] = (c - ref(c, 1)).abs() / ref(c, 1).replace(0, np.nan) * 100 * df['relax_factor']

    # 上涨十字星: C>REF(C,1) AND (ABS(C-O)/O*100 * 放宽系数)<1.8
    df['bullish_doji'] = (c > ref(c, 1)) & ((c - o).abs() / o.replace(0, np.nan) * 100 * df['relax_factor'] < 1.8)

    # 单针下20
    df['single_needle_20'] = (
        ((df['short_pos'] <= 20) & (df['long_pos'] >= 75)) |
        ((df['long_pos'] - df['short_pos']) >= 70)
    )

    # 聚宝盆
    df['jubaopen'] = (
        (tdx_count(df['long_pos'] >= 75, 8) >= 6) &
        (tdx_count(df['short_pos'] <= 70, 7) >= 4) &
        (tdx_count(df['short_pos'] <= 50, 8) >= 1)
    )

    # 双叉戟
    df['shuangchaji'] = (
        tdx_every(df['long_pos'] >= 75, 8) &
        (tdx_count(df['short_pos'] <= 50, 6) >= 2) &
        (tdx_count(df['short_pos'] <= 20, 7) >= 1)
    )

    # 红肥绿瘦
    df['hongfei'] = (tdx_count(c >= o, 15) > 7) | (tdx_count(c > ref(c, 1), 11) > 5)

    # ── 8. 大绿棒 ──
    vday = hhvbars(v, 40)
    not_big_green = pd.Series(True, index=df.index)
    for i in range(len(df)):
        d = vday.iat[i]
        if pd.isna(d):
            continue
        d = int(d)
        idx_d = i - d
        if idx_d < 0 or idx_d >= len(df):
            continue
        c_d = c.iat[idx_d]
        c_d1 = c.iat[idx_d - 1] if idx_d >= 1 else float('inf')
        o_d = o.iat[idx_d]
        not_big_green.iat[i] = (c_d >= c_d1) or (c_d >= o_d)

    df['big_green'] = ~not_big_green
    df['big_green_far'] = (vday >= 15) & df['big_green']

    # ── 9. 缩量条件 ──
    hhv_v20 = hhv(v, 20)
    hhv_v30 = hhv(v, 30)
    hhv_v50 = hhv(v, 50)
    df['vol_shrink'] = (v < hhv_v20 * 0.416) | (v < hhv_v50 / 3)
    df['vol_shrink_pb'] = (v < hhv_v20 * 0.45) | (v < hhv_v50 / 3)
    df['vol_shrink_mod'] = (v < hhv_v20 * 0.618) | (v < hhv_v50 / 3)
    df['vol_supershrink'] = (v < hhv_v30 / 4) | (v < hhv_v50 / 6)

    # ── 10. 距离 / 回踩 ──
    df['dist_white'] = (c - df['white_line']).abs() / c.replace(0, np.nan) * 100
    df['ldist_white'] = (l - df['white_line']).abs() / df['white_line'].replace(0, np.nan) * 100
    df['dist_bbi'] = (c - df['bbi']).abs() / c.replace(0, np.nan) * 100
    df['ldist_bbi'] = (l - df['bbi']).abs() / df['bbi'].replace(0, np.nan) * 100
    df['dist_yellow'] = (c - df['yellow_line']).abs() / df['yellow_line'].replace(0, np.nan) * 100

    # 回踩白线
    df['pullback_white'] = (
        ((c >= df['white_line']) & (df['dist_white'] <= 2)) |
        ((c < df['white_line']) & (df['dist_white'] < 0.8)) |
        ((c >= df['bbi']) & (df['dist_bbi'] < 2.5) & (df['ldist_bbi'] < 1) &
         (df['dist_white'] <= 3) & (df['day_pct_abs'] < 1) & (c > ref(c, 1)))
    )

    df['white_support'] = (c >= df['white_line']) & (df['dist_white'] < 1.5)

    df['strong_pb_hold'] = (
        ((df['ldist_white'] < 1) | (df['ldist_bbi'] < 0.5)) &
        (c > df['white_line']) &
        (df['dist_white'] <= 3.5)
    )

    # 回踩黄线
    df['pullback_yellow'] = (
        ((c >= df['yellow_line']) & (
            (df['dist_yellow'] <= 1.5) |
            ((df['dist_yellow'] <= 2) & (df['day_pct_abs'] < 1))
        )) |
        ((c < df['yellow_line']) & (df['dist_yellow'] <= 0.8))
    )

    # ── 11. 振幅 / 异动 ──
    df['recent_amp'] = (hhv(h, 20) - llv(l, 20)) / llv(l, 20).replace(0, np.nan) * 100
    df['far_amp'] = (hhv(h, 50) - llv(l, 50)) / llv(l, 50).replace(0, np.nan) * 100

    df['recent_move'] = (
        (df['recent_amp'] >= 15) |
        ((hhv(h, 12) - llv(l, 14)) / llv(l, 14).replace(0, np.nan) * 100 >= 11)
    )
    df['far_move'] = df['far_amp'] >= 30
    df['super_move'] = df['recent_amp'] >= 60
    df['wash_move'] = (tdx_count(df['single_needle_20'], 10) >= 2) | df['jubaopen'] | df['shuangchaji']

    # ── 12. 趋势定义 ──
    df['uptrend'] = (
        (df['white_line'] >= df['yellow_line'] * 0.999) &
        ((c >= df['yellow_line']) | ((c > df['yellow_line'] * 0.975) & (c > o)))
    )

    df['strong_trend'] = (
        tdx_every(df['yellow_line'] >= ref(df['yellow_line'], 1) * 0.999, 13) &
        (df['white_line'] >= ref(df['white_line'], 1)) &
        tdx_every(df['white_line'] > df['yellow_line'], 20) &
        tdx_every(df['white_line'] >= ref(df['white_line'], 1), 11) &
        df['hongfei']
    )

    cross_c_yl = cross_above(c, df['yellow_line'])
    bars_cross = barslast(cross_c_yl)
    df['super_bull'] = (
        (
            tdx_every(df['bbi'] >= ref(df['bbi'], 1) * 0.999, 20) |
            (tdx_count(df['bbi'] >= ref(df['bbi'], 1), 25) >= 23)
        ) &
        ((df['recent_amp'] >= 30) | (df['far_amp'] > 80)) &
        (bars_cross > 12)
    )

    # MA60 for b7
    df['ma60'] = c.rolling(60, min_periods=1).mean()

    return df


# ── Signal evaluation ─────────────────────────────────────────────────────────

def evaluate_signals(df, turnover_rate=0.01):
    """评估全部买入信号（在已计算指标的 DataFrame 上）。

    Args:
        df: 已通过 compute_all_indicators 处理的 DataFrame
        turnover_rate: 当日换手率 (DYNAINFO(37))

    Returns:
        dict: 最新一日的全部信号结果，或 None（数据不足）
    """
    if len(df) < 120:
        return None

    c = df['close']
    o = df['open']
    h = df['high']
    l = df['low']
    v = df['volume']
    i = -1  # always use .iat[i] for latest bar

    # ── 辅助 Series ──
    rsi_j = df['rsi3'] + df['j']
    j_llv20 = df['j'].rolling(20, min_periods=1).min()
    rsi_llv14 = df['rsi3'].rolling(14, min_periods=1).min()
    rsi_llv15 = rsi_j.rolling(15, min_periods=1).min()
    rsi_j_llv25 = rsi_j.rolling(25, min_periods=1).min()
    v_llv20 = v.rolling(20, min_periods=1).min()

    # 检查 NaN
    for col in ('j', 'rsi3', 'white_line', 'yellow_line', 'bbi',
                'short_pos', 'long_pos', 'brick', 'day_amplitude'):
        if pd.isna(df[col].iat[i]):
            return None

    # ── B1: 超卖缩量拐头B ──
    b1 = (
        df['uptrend'].iat[i] &
        bool((df['rsi3'].iat[i] - 15) >= df['rsi3'].iat[-2]) &
        bool((df['rsi3'].iat[-2] < 20) | (df['j'].iat[-2] < 14)) &
        bool(df['day_amplitude'].iat[i] < (df['amp_zone'].iat[i] + 0.5)) &
        bool((df['day_pct_abs'].iat[i] < 2.3) | (df['bullish_doji'].iat[i] & (df['day_pct_abs'].iat[i] < 4))) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i]) &
        bool(c.iat[i] >= df['yellow_line'].iat[i])
    )

    # ── B2: 超卖缩量B ──
    j_at_min = abs(df['j'].iat[i] - j_llv20.iat[i]) < 0.01  # J ≈ LLV(J,20)
    b2 = (
        df['uptrend'].iat[i] &
        bool((df['j'].iat[i] < 14) | (df['rsi3'].iat[i] < 23)) &
        bool((df['rsi3'].iat[i] + df['j'].iat[i] < 55) | j_at_min) &
        bool(df['day_amplitude'].iat[i] < df['amp_zone'].iat[i]) &
        bool((df['day_pct_abs'].iat[i] < 2.5) | df['bullish_doji'].iat[i]) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(df['vol_shrink'].iat[i] | (df['vol_shrink_mod'].iat[i] & (df['day_pct_abs'].iat[i] < 1))) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i])
    )

    # ── B3: 原始B1 ──
    body_pct = (c - o).abs() / o.replace(0, np.nan) * 100
    v_near_min = v.iat[i] < v_llv20.iat[i] * 1.1

    b3 = (
        bool(df['white_line'].iat[i] > df['yellow_line'].iat[i]) &
        bool(c.iat[i] >= df['yellow_line'].iat[i] * 0.99) &
        bool(df['yellow_line'].iat[i] >= df['yellow_line'].iat[-2]) &
        bool((df['j'].iat[i] < 13) | (df['rsi3'].iat[i] < 21)) &
        bool(rsi_j.iat[i] < rsi_llv15.iat[i] * 1.5) &
        bool(df['vol_shrink_mod'].iat[i]) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(
            (body_pct.iat[i] < 1.5) |
            df['vol_supershrink'].iat[i] |
            (df['vol_shrink_mod'].iat[i] & v_near_min & j_at_min) |
            (df['vol_shrink_mod'].iat[i] & (
                (df['dist_white'].iat[i] < 1.8) |
                (df['dist_bbi'].iat[i] < 1.5) |
                (df['dist_yellow'].iat[i] < 2.8)
            ))
        ) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i])
    )

    # ── B4: 超卖超缩量B ──
    b4 = (
        df['uptrend'].iat[i] &
        bool((df['j'].iat[i] < 14) | (df['rsi3'].iat[i] < 23)) &
        bool(df['rsi3'].iat[i] + df['j'].iat[i] < 60) &
        bool(df['far_amp'].iat[i] >= 45) &
        bool(
            (df['day_amplitude'].iat[i] < df['amp_zone'].iat[i]) |
            (df['super_move'].iat[i] & (df['day_amplitude'].iat[i] < df['amp_zone'].iat[i] + 3.2) &
             (c.iat[i] > o.iat[i]) & (c.iat[i] > df['white_line'].iat[i]))
        ) &
        bool(
            ((c.iat[i] < o.iat[i]) & (v.iat[i] < v.iat[-2]) & (c.iat[i] >= df['yellow_line'].iat[i])) |
            (c.iat[i] >= o.iat[i])
        ) &
        bool((df['day_pct_abs'].iat[i] < 2) | df['bullish_doji'].iat[i]) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(df['vol_supershrink'].iat[i]) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i])
    )

    # ── B5: 回踩白线B ──
    b5 = (
        df['strong_trend'].iat[i] &
        bool((df['j'].iat[i] < 30) | (df['rsi3'].iat[i] < 40) | df['wash_move'].iat[i]) &
        bool(df['rsi3'].iat[i] + df['j'].iat[i] < 70) &
        bool(
            (df['day_amplitude'].iat[i] < df['amp_zone'].iat[i] + 0.5) |
            (df['dist_white'].iat[i] < 1) |
            (df['dist_bbi'].iat[i] < 1)
        ) &
        bool(df['pullback_white'].iat[i]) &
        bool(
            (df['day_pct_abs'].iat[i] < 2) |
            ((df['day_pct_abs'].iat[i] < 5) & df['white_support'].iat[i])
        ) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(df['vol_shrink_pb'].iat[i]) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i]) &
        bool(l.iat[i] <= c.iat[-2])
    )

    # ── B6: 回踩超级B ──
    rsi_j_at_min = abs(rsi_j.iat[i] - rsi_j_llv25.iat[i]) < 0.01
    b6 = (
        df['super_bull'].iat[i] &
        bool((df['j'].iat[i] < 35) | (df['rsi3'].iat[i] < 45) | df['wash_move'].iat[i]) &
        bool(df['rsi3'].iat[i] + df['j'].iat[i] < 80) &
        rsi_j_at_min &
        bool(df['day_amplitude'].iat[i] < df['amp_zone'].iat[i] + 1) &
        bool((df['day_pct_abs'].iat[i] < 2.5) | (df['dist_white'].iat[i] < 2)) &
        bool(df['strong_pb_hold'].iat[i]) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(df['recent_move'].iat[i] | df['far_move'].iat[i] | df['wash_move'].iat[i]) &
        bool(df['vol_shrink_mod'].iat[i])
    )

    # ── B7: 回踩黄线B ──
    rsi_at_min14 = abs(df['rsi3'].iat[i] - rsi_llv14.iat[i]) < 0.01
    b7 = (
        bool(df['white_line'].iat[i] >= df['yellow_line'].iat[i]) &
        bool(c.iat[i] >= df['yellow_line'].iat[i] * 0.975) &
        bool((df['j'].iat[i] < 13) | (df['rsi3'].iat[i] < 18)) &
        bool(df['pullback_yellow'].iat[i]) &
        bool(~df['big_green'].iat[i] | df['big_green_far'].iat[i]) &
        bool(
            df['vol_shrink'].iat[i] |
            (df['vol_shrink_mod'].iat[i] & (j_at_min | rsi_at_min14))
        ) &
        bool(df['yellow_line'].iat[i] >= df['yellow_line'].iat[-2] * 0.997) &
        bool(df['ma60'].iat[i] >= df['ma60'].iat[-2]) &
        bool(df['recent_amp'].iat[i] >= 11.9) &
        bool(df['far_amp'].iat[i] >= 19.5)
    )

    # ── 存在B (Series for tdx_exist) ──
    # Re-compute as Series for resonance
    exists_b_series = (
        df['uptrend'] &  # simplified: at least uptrend must hold
        (df['recent_move'] | df['far_move'] | df['wash_move'])
    )
    # More precise: store which bars had B signals
    # We need to check all 7 B conditions as Series for tdx_exist(exists_b, 2)
    b1_s = (
        df['uptrend'] &
        ((df['rsi3'] - 15) >= ref(df['rsi3'], 1)) &
        ((ref(df['rsi3'], 1) < 20) | (ref(df['j'], 1) < 14)) &
        (df['day_amplitude'] < (df['amp_zone'] + 0.5)) &
        ((df['day_pct_abs'] < 2.3) | (df['bullish_doji'] & (df['day_pct_abs'] < 4))) &
        (~df['big_green'] | df['big_green_far']) &
        (df['recent_move'] | df['far_move'] | df['wash_move']) &
        (c >= df['yellow_line'])
    )
    b2_s = (
        df['uptrend'] &
        ((df['j'] < 14) | (df['rsi3'] < 23)) &
        ((df['rsi3'] + df['j'] < 55) | (abs(df['j'] - j_llv20) < 0.01)) &
        (df['day_amplitude'] < df['amp_zone']) &
        ((df['day_pct_abs'] < 2.5) | df['bullish_doji']) &
        (~df['big_green'] | df['big_green_far']) &
        (df['vol_shrink'] | (df['vol_shrink_mod'] & (df['day_pct_abs'] < 1))) &
        (df['recent_move'] | df['far_move'] | df['wash_move'])
    )
    b5_s = (
        df['strong_trend'] &
        ((df['j'] < 30) | (df['rsi3'] < 40) | df['wash_move']) &
        (df['rsi3'] + df['j'] < 70) &
        ((df['day_amplitude'] < df['amp_zone'] + 0.5) | (df['dist_white'] < 1) | (df['dist_bbi'] < 1)) &
        df['pullback_white'] &
        ((df['day_pct_abs'] < 2) | ((df['day_pct_abs'] < 5) & df['white_support'])) &
        (~df['big_green'] | df['big_green_far']) &
        df['vol_shrink_pb'] &
        (df['recent_move'] | df['far_move'] | df['wash_move']) &
        (l <= ref(c, 1))
    )
    exists_b_series = b1_s | b2_s | b5_s  # primary B signals as Series

    # Scalar exists_b for latest bar
    exists_b = b1 | b2 | b3 | b4 | b5 | b6 | b7

    # ── 动量指标 ──
    n1 = df['j'] - ref(df['j'], 1)
    n2 = df['rsi3'] - ref(df['rsi3'], 1)

    # 成交量系数
    vol_ratio_prev = v / ref(v, 1).replace(0, np.nan)
    vol_coeff = np.where(
        v < ref(v, 1) * 0.99,
        (1 - 5 * (ref(v, 1) - v) / ref(v, 1).replace(0, np.nan)) * 0.8,
        1.0
    )
    vol_coeff = pd.Series(np.nan_to_num(vol_coeff, nan=1.0), index=df.index)

    # 倍量系数
    multi_coeff = np.where(vol_ratio_prev >= 4, 1.4, 0.1 * np.nan_to_num(vol_ratio_prev, nan=1.0) + 1)
    multi_coeff = pd.Series(multi_coeff, index=df.index)

    # 倍量系数加成
    multi_bonus = np.where(
        (c > o) & (c > ref(c, 1)) & (v > ref(v, 1) * 1.8),
        multi_coeff, 1.0
    )
    multi_bonus = pd.Series(multi_bonus, index=df.index)

    # 影线系数
    min_co = pd.concat([o, ref(c, 1)], axis=1).min(axis=1)
    denom = (h - min_co).replace(0, np.nan)
    shadow_coeff = np.where(
        (c > ref(c, 1)) & (c > o),
        (0.75 - (h - c) / denom) * 1.3,
        1.0
    )
    shadow_coeff = pd.Series(np.nan_to_num(shadow_coeff, nan=1.0), index=df.index)

    # 黄柱 = (N1+N2)/2 * 影线系数 * 倍量系数加成
    yellow_bar = (n1 + n2) / 2 * shadow_coeff * multi_bonus

    # X动能
    x_momentum = np.where(
        (c > o) & (c > ref(c, 1)) & ((n1 + n2) > (ref(n1, 1) + ref(n2, 1))),
        ((n1 + n2) - (ref(n1, 1) + ref(n2, 1))) / 2 * shadow_coeff * vol_coeff * multi_bonus,
        0.0
    )
    x_momentum = pd.Series(x_momentum, index=df.index)

    # ── 红绿判定 ──
    brick = df['brick']
    is_red = brick > ref(brick, 1)
    prev_green = ref(brick <= ref(brick, 1), 1).fillna(False)

    red_length = pd.Series(np.where(is_red, brick - ref(brick, 1), 0), index=df.index)
    brick_length = brick - ref(brick, 1)
    prev_green_length = pd.Series(np.where(prev_green, ref(brick, 2) - ref(brick, 1), 0), index=df.index)

    ratio = pd.Series(
        np.where(prev_green_length > 0, red_length / prev_green_length.replace(0, np.nan), 0),
        index=df.index
    ).fillna(0)

    strong_red = is_red & prev_green & (ratio > 0.666)

    # ── 共振条件 ──
    trend_cond = (
        (df['white_line'] >= df['yellow_line'] * 0.995) &
        (df['yellow_line'] >= ref(df['yellow_line'], 1) * 0.997) &
        (c >= df['yellow_line'] * 0.997)
    )

    denom2 = (h - pd.concat([l, ref(c, 1)], axis=1).min(axis=1)).replace(0, np.nan)
    shadow_cond = (
        ((c >= o) | (c > ref(c, 1))) &
        ((1 - (h - c) / denom2) > 0.618)
    )

    turnover_cond = turnover_rate >= 0.0099

    # 共振条件1
    res1 = (
        strong_red &
        ((yellow_bar >= 7.5) | (x_momentum >= 7.5)) &
        (
            tdx_exist(exists_b_series, 2) |
            ((ref(df['long_pos'], 1) > 85) & (ref(df['short_pos'], 1) < 30))
        )
    )

    # 共振条件2
    res2 = (
        strong_red &
        ((yellow_bar >= 10) | (x_momentum >= 10)) &
        (
            (tdx_exist((df['long_pos'] - df['short_pos']) > 60, 4) &
             (df['long_pos'] > 98) & (df['short_pos'] > 98)) |
            ((yellow_bar > 20) & (c > df['white_line'])) |
            (yellow_bar > 30) |
            ((yellow_bar + brick_length) > 50) |
            (x_momentum > 40)
        )
    )

    resonance = res1 | res2

    # ── 最终买入条件 ──
    buy_signal = resonance & shadow_cond & trend_cond & turnover_cond

    # ── 汇总结果 ──
    b_signals = []
    if b1: b_signals.append('超卖缩量拐头B')
    if b2: b_signals.append('超卖缩量B')
    if b3: b_signals.append('原始B1')
    if b4: b_signals.append('超卖超缩量B')
    if b5: b_signals.append('回踩白线B')
    if b6: b_signals.append('回踩超级B')
    if b7: b_signals.append('回踩黄线B')

    return {
        'brick': round(brick.iat[i], 2),
        'white_line': round(df['white_line'].iat[i], 2),
        'yellow_line': round(df['yellow_line'].iat[i], 2),
        'bbi': round(df['bbi'].iat[i], 2),
        'short_pos': round(df['short_pos'].iat[i], 2),
        'long_pos': round(df['long_pos'].iat[i], 2),
        'j': round(df['j'].iat[i], 2),
        'k': round(df['k'].iat[i], 2),
        'd': round(df['d'].iat[i], 2),
        'rsi3': round(df['rsi3'].iat[i], 2),
        'yellow_bar': round(yellow_bar.iat[i], 2),
        'x_momentum': round(x_momentum.iat[i], 2),
        'strong_red': bool(strong_red.iat[i]),
        'ratio': round(ratio.iat[i], 4),
        'brick_length': round(brick_length.iat[i], 2),
        # B signals
        'b_signals': b_signals,
        'exists_B': exists_b,
        'B_oversold_turn': b1,
        'B_oversold_shrink': b2,
        'B_original': b3,
        'B_oversold_supershrink': b4,
        'B_pullback_white': b5,
        'B_pullback_super': b6,
        'B_pullback_yellow': b7,
        # 共振
        'resonance': bool(resonance.iat[i]),
        'res1': bool(res1.iat[i]),
        'res2': bool(res2.iat[i]),
        'trend_cond': bool(trend_cond.iat[i]),
        'shadow_cond': bool(shadow_cond.iat[i]),
        'turnover_cond': turnover_cond,
        'buy_signal': bool(buy_signal.iat[i]),
        # Context
        'close': round(c.iat[i], 2),
        'volume': round(v.iat[i], 0),
        'day_amplitude': round(df['day_amplitude'].iat[i], 2),
        'day_pct_abs': round(df['day_pct_abs'].iat[i], 2),
        'recent_amp': round(df['recent_amp'].iat[i], 2),
        'far_amp': round(df['far_amp'].iat[i], 2),
        'turnover_rate': turnover_rate,
        'dist_white': round(df['dist_white'].iat[i], 2),
        'dist_yellow': round(df['dist_yellow'].iat[i], 2),
    }


# ── Stock screening ───────────────────────────────────────────────────────────

def screen_stock(code, market='A'):
    """筛选单只股票，返回信号结果 dict 或 None"""
    df = get_history(code, market, days=400)
    if df is None or len(df) < 120:
        return None

    df = compute_all_indicators(df, code)

    # 获取换手率
    turnover_rate = 0.01  # default
    try:
        q = get_quote(code, market)
        if q and 'turnover_rate' in q:
            turnover_rate = q['turnover_rate'] / 100 if q['turnover_rate'] > 1 else q['turnover_rate']
    except Exception:
        pass

    result = evaluate_signals(df, turnover_rate)
    if result:
        result['code'] = code
        result['market'] = market
    return result


def screen_all_stocks(market='A'):
    """全量筛选股票池"""
    pool = get_pool(active_only=True)
    if market:
        pool = [s for s in pool if s['market'] == market]

    buy_hits = []
    b_hits = []
    strong_red_hits = []

    for stock in pool:
        code = stock['code']
        mkt = stock['market']
        name = stock['name']

        try:
            result = screen_stock(code, mkt)
            if result is None:
                continue

            result['name'] = name

            if result['buy_signal']:
                buy_hits.append(result)
            elif result['exists_B']:
                b_hits.append(result)

            if result['strong_red'] and not result['buy_signal']:
                strong_red_hits.append(result)

        except Exception as e:
            log.warning(f"Brick screen error {code}: {e}")

        import time
        time.sleep(0.3)

    return {
        'buy_signals': buy_hits,
        'b_signals': b_hits,
        'strong_red': strong_red_hits,
    }


# ── Output formatting ─────────────────────────────────────────────────────────

def format_results(results):
    """格式化输出结果"""
    lines = []

    if results['buy_signals']:
        lines.append(f"=== 共振买入信号 ({len(results['buy_signals'])}只) ===")
        for r in results['buy_signals']:
            bs = '+'.join(r['b_signals']) if r['b_signals'] else '无B'
            lines.append(
                f"  {r['name']}({r['code']}) 收盘:{r['close']} "
                f"砖型图:{r['brick']} 强红:是 "
                f"黄柱:{r['yellow_bar']} X动能:{r['x_momentum']} "
                f"B信号:{bs}"
            )

    if results['b_signals']:
        lines.append(f"\n=== 存在B信号 ({len(results['b_signals'])}只) ===")
        for r in results['b_signals']:
            bs = '+'.join(r['b_signals'])
            lines.append(
                f"  {r['name']}({r['code']}) 收盘:{r['close']} "
                f"J={r['j']:.1f} RSI={r['rsi3']:.1f} "
                f"SHORT={r['short_pos']:.0f} LONG={r['long_pos']:.0f} "
                f"B:{bs}"
            )

    if results['strong_red']:
        lines.append(f"\n=== 强红 (未触发买入) ({len(results['strong_red'])}只) ===")
        for r in results['strong_red']:
            lines.append(
                f"  {r['name']}({r['code']}) 收盘:{r['close']} "
                f"砖型图:{r['brick']} 比值:{r['ratio']:.2f} "
                f"黄柱:{r['yellow_bar']} X动能:{r['x_momentum']}"
            )

    if not lines:
        lines.append("无股票满足砖形图共振买入条件")

    return '\n'.join(lines)


# ── Main ───────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

    if len(sys.argv) > 1 and sys.argv[1] != 'A':
        target = sys.argv[1]
        # Single stock mode
        print(f"正在筛选 {target} (砖形图共振) ...")
        result = screen_stock(target)
        if result:
            for k, v in sorted(result.items()):
                print(f"  {k}: {v}")
        else:
            print("数据不足或无信号")
    else:
        mkt = sys.argv[1] if len(sys.argv) > 1 else 'A'
        print(f"正在筛选 {mkt} 股票池 (砖形图共振买入) ...")
        results = screen_all_stocks(market=mkt)
        print(format_results(results))
