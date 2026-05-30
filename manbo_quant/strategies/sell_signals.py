"""
strategy_sell_signals.py — 锐哥卖出策略信号检测
包含：滴滴战法、放飞信号(J钝化/背离/次高放量/突破前高/连续阳线)、
      止损(跌破白线)、3/4阴量、突信号、S1/S2/S3
"""
import pandas as pd
import numpy as np
import logging
from manbo_quant.data.market import get_history
from manbo_quant.storage.db import get_pool

log = logging.getLogger("stock-monitor")

# ── 工具函数 ──

def ema(series, period):
    return series.ewm(span=period, adjust=False).mean()

def sma(series, n, m):
    return series.ewm(alpha=m/n, adjust=False).mean()

# ── 知行指标 ──

def compute_zhixing(df, M1=14, M2=28, M3=57, M4=114):
    df['white_line'] = ema(ema(df['close'], 10), 10)  # 知行短期趋势线(白色)
    df['yellow_line'] = (                              # 知行多空线(黄色)
        df['close'].rolling(M1).mean() +
        df['close'].rolling(M2).mean() +
        df['close'].rolling(M3).mean() +
        df['close'].rolling(M4).mean()
    ) / 4
    return df

# ── KDJ ──

def compute_kdj(df, n=9, m1=3, m2=3):
    low_n = df['low'].rolling(n).min()
    high_n = df['high'].rolling(n).max()
    rsv = (df['close'] - low_n) / (high_n - low_n) * 100
    rsv = rsv.replace([np.inf, -np.inf], 50).fillna(50)
    df['k'] = sma(rsv, m1, 1)
    df['d'] = sma(df['k'], m2, 1)
    df['j'] = 3 * df['k'] - 2 * df['d']
    return df

# ── 滴滴战法 ──

def check_didi(df, i):
    """滴滴战法卖点"""
    if i < 2:
        return False
    c, h, l = df['close'], df['high'], df['low']
    white, yellow = df['white_line'], df['yellow_line']

    # 跳空起点
    up_gap = l.iloc[i-1] > h.iloc[i-2]
    down_gap = h.iloc[i-1] < l.iloc[i-2]
    if up_gap:
        gap_start = h.iloc[i-2]
    elif down_gap:
        gap_start = l.iloc[i-2]
    else:
        gap_start = l.iloc[i-1]

    cond_gap = c.iloc[i] < gap_start
    cond_above_white = c.iloc[i-1] > white.iloc[i-1]
    cond_white_above_yellow = white.iloc[i] > yellow.iloc[i]
    cond_deviation = (c.iloc[i-1] - white.iloc[i-1]) > (white.iloc[i] - yellow.iloc[i])

    return cond_gap and cond_above_white and cond_white_above_yellow and cond_deviation

# ── 放飞信号 ──

def check_j_dunhua(df, i):
    """条件1: J值钝化 — 连续3天J>100且当前J>100"""
    if i < 3:
        return False
    j = df['j']
    return (j.iloc[i] > 100 and j.iloc[i-1] > 100 and j.iloc[i-2] > 100)

def check_beili(df, i):
    """条件1: 背离 — 价格创新高但J值下降"""
    if i < 10:
        return False
    c, j = df['close'], df['j']
    price_new_high = c.iloc[i] > c.iloc[i-10:i].max()
    j_not_new_high = j.iloc[i] < j.iloc[i-10:i].max()
    return price_new_high and j_not_new_high

def check_cigao_fangliang(df, i):
    """条件2: 次高点放量放飞"""
    if i < 20:
        return False
    c, v = df['close'], df['volume']
    high_10 = c.iloc[i-10:i].max()
    low_5 = c.iloc[i-5:i].min()
    vol_ma20 = v.iloc[i-20:i].mean()
    cond_cigao = c.iloc[i] < high_10 and c.iloc[i] > low_5
    cond_fangliang = v.iloc[i] / vol_ma20 > 1.5 if vol_ma20 > 0 else False
    return cond_cigao and cond_fangliang

def check_tupo_qiangao(df, i):
    """条件3: 突破前高"""
    if i < 30:
        return False
    c = df['close']
    return c.iloc[i] > c.iloc[i-30:i].max()

def check_lianxu_yangxian(df, i):
    """条件3: 连续加速阳线"""
    if i < 2:
        return False
    c, o = df['close'], df['open']
    cond3yang = c.iloc[i] > o.iloc[i] and c.iloc[i-1] > o.iloc[i-1] and c.iloc[i-2] > o.iloc[i-2]
    if not cond3yang:
        return False
    pct1 = (c.iloc[i] - c.iloc[i-1]) / c.iloc[i-1]
    pct2 = (c.iloc[i-1] - c.iloc[i-2]) / c.iloc[i-2]
    return pct1 > 0.03 and pct2 > 0.03

def check_zhixing_yangxian(df, i):
    """条件5: 知行短期趋势线上方两根中大阳线"""
    if i < 1:
        return False
    c, o, white = df['close'], df['open'], df['white_line']
    above = c.iloc[i] > white.iloc[i]
    big_yang1 = (c.iloc[i] - o.iloc[i]) / o.iloc[i] > 0.035 and c.iloc[i] > o.iloc[i]
    big_yang2 = (c.iloc[i-1] - o.iloc[i-1]) / o.iloc[i-1] > 0.035 and c.iloc[i-1] > o.iloc[i-1]
    return above and big_yang1 and big_yang2

# ── 止损信号 ──

def check_stop_loss(df, i):
    """条件4: 连续2天跌破白线"""
    if i < 2:
        return False
    c, white = df['close'], df['white_line']
    return (c.iloc[i] < white.iloc[i] and c.iloc[i-1] < white.iloc[i-1]
            and c.iloc[i-2] > white.iloc[i-2])

# ── 3/4 阴量线 ──

def check_34_yin(df, i):
    """突破后第二天阴线且量比0.66-0.88"""
    if i < 35:
        return False
    c, o, h, v = df['close'], df['open'], df['high'], df['volume']
    prev_high30 = h.iloc[i-6:i-1].max()
    yesterday_tupo = c.iloc[i-1] > prev_high30
    yesterday_stand = o.iloc[i-1] < prev_high30
    today_yin = c.iloc[i] < o.iloc[i]
    vol_ratio = v.iloc[i] / v.iloc[i-1] if v.iloc[i-1] > 0 else 0
    return yesterday_stand and yesterday_tupo and today_yin and 0.66 <= vol_ratio <= 0.88

# ── 突信号 ──

def check_tu_xinhao(df, i):
    """突破后阳线缩半量"""
    if i < 35:
        return False
    c, o, h, v = df['close'], df['open'], df['high'], df['volume']
    prev_high30 = h.iloc[i-6:i-1].max()
    yesterday_tupo = c.iloc[i-1] > prev_high30
    yesterday_stand = o.iloc[i-1] < prev_high30
    today_yang = c.iloc[i] > o.iloc[i]
    vol_ratio = v.iloc[i] / v.iloc[i-1] if v.iloc[i-1] > 0 else 0
    pct = (c.iloc[i] - c.iloc[i-1]) / c.iloc[i-1] * 100
    return (yesterday_stand and yesterday_tupo and today_yang
            and 0.40 <= vol_ratio <= 0.66 and pct < 3)

# ── 破黄线 / 死叉 / 盈转亏 ──

def check_break_yellow(df, i):
    """破黄线: 当天收盘跌破知行多空线(黄线)"""
    if i < 1:
        return False
    c = df['close']
    yl = df['yellow_line']
    return c.iloc[i] < yl.iloc[i] and c.iloc[i-1] >= yl.iloc[i-1]

def check_death_cross(df, i):
    """死叉: 白线下穿黄线 — 最强清仓信号"""
    if i < 1:
        return False
    wl, yl = df['white_line'], df['yellow_line']
    return wl.iloc[i] < yl.iloc[i] and wl.iloc[i-1] >= yl.iloc[i-1]

def check_profit_to_loss(df, i, lookback=10):
    """盈转亏: 近期曾有浮盈(收盘>买入价)但当前已浮亏
    简化: 近lookback天内最高收盘价高于当前价且当前价低于均价
    """
    if i < lookback:
        return False
    c = df['close']
    recent_high = c.iloc[i-lookback:i+1].max()
    avg = c.iloc[i-lookback:i+1].mean()
    return c.iloc[i] < avg and recent_high > avg * 1.02

# ── S1/S2/S3 ──

def check_S1(df, i):
    """S1: 破前高后放量大阴线"""
    if i < 20:
        return False
    c, v = df['close'], df['volume']
    vol_ma20 = v.iloc[i-20:i].mean()
    fangliang = v.iloc[i] > vol_ma20 * 1.5 if vol_ma20 > 0 else False
    big_yin = (c.iloc[i-1] - c.iloc[i]) / c.iloc[i-1] > 0.04
    return fangliang and big_yin

def check_S2(df, i):
    """S2: 一周内反包再创新高"""
    if i < 10:
        return False
    c, o, h = df['close'], df['open'], df['high']
    h20_5ago = h.iloc[i-6:i-1].max()
    fanbao = c.iloc[i] > h.iloc[i-1] and c.iloc[i-1] < o.iloc[i-1]
    new_high = c.iloc[i] > h20_5ago
    return fanbao and new_high

def check_S3(df, i):
    """S3: 回到前高90%"""
    if i < 30:
        return False
    c, h, l = df['close'], df['high'], df['low']
    high60_20ago = h.iloc[i-30:i-10].max()
    recent_low_10 = l.iloc[i-10:i].min()
    huiluo = recent_low_10 < high60_20ago * 0.8
    fantan = c.iloc[i] >= high60_20ago * 0.9
    return huiluo and fantan

# ── 风险管理: RR比和仓位 ──

def compute_rr_position(df, i, win=0.2):
    """计算RR比和建议仓位"""
    if i < 20:
        return None, None
    c, h = df['close'], df['high']
    h20 = h.iloc[i-20:i+1].max()
    stop = c.iloc[i] * 0.97
    if c.iloc[i] == stop:
        return None, None
    rr = (h20 / c.iloc[i] - 1) / (1 - stop / c.iloc[i])
    k1 = (win * rr - (1 - win)) / rr if rr > 0 else 0
    pos = max(0, k1 * 0.5 * 100)
    return round(rr, 2), round(pos, 1)


# ── 市场多空判断（活跃市值代理）──

_market_sentiment_cache = {}

def get_market_sentiment() -> str:
    """判断当前市场多空状态。
    用上证指数(000001)的知行指标代理活跃市值：
    - 白线 > 黄线 → 多头区间
    - 白线 < 黄线 → 空头区间
    结果缓存，避免重复请求。
    """
    global _market_sentiment_cache
    if _market_sentiment_cache:
        return _market_sentiment_cache.get('sentiment', 'bull')

    df = get_history('000001', 'A', days=250)
    if df is None or len(df) < 120:
        _market_sentiment_cache = {'sentiment': 'bull'}
        return 'bull'

    df = compute_zhixing(df)
    cur = df.iloc[-1]
    bull = cur['white_line'] > cur['yellow_line']

    _market_sentiment_cache = {
        'sentiment': 'bull' if bull else 'bear',
        'sh_white': round(cur['white_line'], 2),
        'sh_yellow': round(cur['yellow_line'], 2),
    }
    return _market_sentiment_cache['sentiment']


# ── 主筛选函数 ──

def screen_sell_signals(code: str, market: str = 'A', sentiment: str = None) -> dict:
    """扫描单只股票的所有卖出信号。
    sentiment: 'bull'=多头区间, 'bear'=空头区间, None=自动判断
    """
    df = get_history(code, market, days=250)
    if df is None or len(df) < 120:
        return None

    df = compute_zhixing(df)
    df = compute_kdj(df)

    if sentiment is None:
        sentiment = get_market_sentiment()
    is_bear = (sentiment == 'bear')

    i = len(df) - 1  # 最新一天
    cur = df.iloc[i]

    signals = []

    # 滴滴战法：多头减半，空头全走
    if check_didi(df, i):
        level = 'sell' if is_bear else 'fly_half'
        desc_suffix = '→空头全走' if is_bear else '→多头减半'
        signals.append({'type': '滴滴战法', 'level': level,
                        'desc': f'收盘低于跳空起点+乖离白线 {desc_suffix}'})

    # J钝化：空头升级为全走
    if check_j_dunhua(df, i):
        level = 'sell' if is_bear else 'fly_half'
        signals.append({'type': 'J钝化', 'level': level,
                        'desc': f'J值连续>100，当前J={cur["j"]:.1f}'})

    # 背离：空头升级为全走
    if check_beili(df, i):
        level = 'sell' if is_bear else 'fly_half'
        signals.append({'type': '顶背离', 'level': level,
                        'desc': '价格创新高但J值下降'})

    # 次高点放量
    if check_cigao_fangliang(df, i):
        level = 'sell' if is_bear else 'fly_half'
        signals.append({'type': '次高放量', 'level': level,
                        'desc': '次高点+放量(>1.5倍)'})

    # 突破前高
    if check_tupo_qiangao(df, i):
        signals.append({'type': '突破前高', 'level': 'fly_half', 'desc': '突破30日新高'})

    # 连续加速阳线
    if check_lianxu_yangxian(df, i):
        signals.append({'type': '连续阳线', 'level': 'fly_half', 'desc': '连续3根加速阳线(>3%)'})

    # 知行线上双阳
    if check_zhixing_yangxian(df, i):
        level = 'fly_half' if is_bear else 'fly_third'
        signals.append({'type': '趋势线双阳', 'level': level,
                        'desc': '白线上方连续2根中大阳线(>3.5%)'})

    # 止损：不受多空影响，始终止损
    if check_stop_loss(df, i):
        signals.append({'type': '跌破白线', 'level': 'stop', 'desc': '连续2天跌破知行短期趋势线'})

    # 3/4阴量
    if check_34_yin(df, i):
        signals.append({'type': '3/4阴量', 'level': 'info', 'desc': '突破后阴线量比0.66-0.88'})

    # 突信号
    if check_tu_xinhao(df, i):
        signals.append({'type': '突信号', 'level': 'info', 'desc': '突破后阳线缩半量'})

    # S1：空头升级
    if check_S1(df, i):
        signals.append({'type': 'S1', 'level': 'sell', 'desc': '放量大阴线(>4%)'})

    # S2
    if check_S2(df, i):
        signals.append({'type': 'S2', 'level': 'info', 'desc': '一周内反包再创新高'})

    # S3
    if check_S3(df, i):
        signals.append({'type': 'S3', 'level': 'sell', 'desc': '回到前高90%'})

    # 破黄线 — 跌破知行多空线
    if check_break_yellow(df, i):
        signals.append({'type': '破黄线', 'level': 'sell',
                        'desc': '收盘跌破知行多空线(黄线)'})

    # 死叉 — 白线下穿黄线（最强清仓信号）
    if check_death_cross(df, i):
        signals.append({'type': '死叉', 'level': 'stop',
                        'desc': '知行短期线(白)下穿多空线(黄)，无条件清仓'})

    # 盈转亏
    if check_profit_to_loss(df, i):
        signals.append({'type': '盈转亏', 'level': 'sell',
                        'desc': '近期浮盈已转为浮亏，纪律要求出场'})

    # RR比
    rr, pos = compute_rr_position(df, i)

    # 半凯利仓位建议
    from manbo_quant.position_kelly import compute_position_advice, format_position_advice
    signal_types = [s['type'] for s in signals]
    sentiment_key = 'bull' if sentiment == 'bull' else 'bear'
    kelly_advice = compute_position_advice(
        signals=signal_types,
        rr_ratio=rr if rr and rr > 0 else 1.0,
        market_sentiment=sentiment_key,
        j_value=cur['j'],
        white_above_yellow=cur['white_line'] > cur['yellow_line'],
        signal_direction='sell',
    )

    return {
        'code': code,
        'market': market,
        'close': round(cur['close'], 2),
        'pct_change': round(cur.get('pct_change', 0) or 0, 2),
        'j': round(cur['j'], 1),
        'white_line': round(cur['white_line'], 2),
        'yellow_line': round(cur['yellow_line'], 2),
        'white_above_yellow': cur['white_line'] > cur['yellow_line'],
        'signals': signals,
        'rr': rr,
        'position': pos,
        'market_sentiment': sentiment,
        'kelly': kelly_advice,
    }


def screen_all_sell_signals(market='A'):
    """扫描全部股票池的卖出信号"""
    global _market_sentiment_cache
    _market_sentiment_cache = {}  # reset cache for fresh run

    pool = get_pool(active_only=True)
    if market:
        pool = [s for s in pool if s['market'] == market]

    # Pre-fetch market sentiment
    sentiment = get_market_sentiment()

    results = []
    for stock in pool:
        try:
            r = screen_sell_signals(stock['code'], stock['market'], sentiment=sentiment)
            if r and r['signals']:
                r['name'] = stock['name']
                results.append(r)
        except Exception as e:
            log.warning(f"Sell signal error {stock['code']}: {e}")
        import time
        time.sleep(0.3)

    return results


def format_sell_results(results: list) -> str:
    """格式化输出"""
    from manbo_quant.position_kelly import format_position_advice
    if not results:
        return "无卖出信号触发"

    level_emoji = {
        'stop': '🛑', 'sell': '🔴', 'fly_half': '🟡',
        'fly_third': '🟠', 'info': 'ℹ️',
    }
    level_label = {
        'stop': '止损', 'sell': '卖出', 'fly_half': '放飞一半',
        'fly_third': '放飞1/3', 'info': '观察',
    }

    lines = []
    # Show market sentiment
    from manbo_quant.strategy_sell_signals import _market_sentiment_cache
    sent_info = _market_sentiment_cache
    if sent_info:
        sent_str = '多头' if sent_info.get('sentiment') == 'bull' else '空头'
        sh_w = sent_info.get('sh_white', '?')
        sh_y = sent_info.get('sh_yellow', '?')
        lines.append(f"当前市场: {sent_str}区间 (上证白线={sh_w} {'>' if sent_str=='多头' else '<'} 黄线={sh_y})")
        lines.append(f"{'='*40}")

    for r in results:
        lines.append(f"{'='*40}")
        lines.append(f"【{r['name']}】({r['code']})")
        lines.append(f"  收盘: {r['close']}  涨跌: {r['pct_change']}%")
        lines.append(f"  白线: {r['white_line']}  黄线: {r['yellow_line']}  "
                     f"{'白>黄(多头)' if r['white_above_yellow'] else '白<黄(空头)'}")
        lines.append(f"  J值: {r['j']}")
        if r['rr'] is not None:
            lines.append(f"  RR比: {r['rr']}  建议仓位: {r['position']}%")
        # 半凯利仓位建议
        kelly = r.get('kelly')
        if kelly:
            lines.append(f"  📐 半凯利: {format_position_advice(kelly)}")
        lines.append(f"  信号:")
        for sig in r['signals']:
            emoji = level_emoji.get(sig['level'], '')
            label = level_label.get(sig['level'], '')
            lines.append(f"    {emoji} [{label}] {sig['type']}: {sig['desc']}")
        lines.append('')

    return '\n'.join(lines)


if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    mkt = sys.argv[1] if len(sys.argv) > 1 else 'A'
    print(f"扫描 {mkt} 卖出信号...")
    results = screen_all_sell_signals(market=mkt)
    print(format_sell_results(results))
