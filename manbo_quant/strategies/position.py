"""
position_kelly.py — 半凯利仓位管理模块

核心公式：Half-Kelly f* = (p*b - q) / (2*b)
- b = RR比（赔率）
- p = 胜率估算
- q = 1 - p

结合 Z哥实战规则调整：
- 空头区间 ×0.5
- J钝化/顶背离 ×0.7（信号可靠但滞后）
- 多信号共振 ×1.2
- 永不超过 50% 单只持仓
"""
import logging

log = logging.getLogger("stock-monitor")


# ── 胜率估算表 ──────────────────────────────────────────────────────────────
# 基于信号类型的胜率估算（经验值，来自 Z哥 + 回测统计）
SIGNAL_WIN_RATE = {
    # 卖出信号 — 越高表示"卖出后下跌"的概率越高
    '滴滴战法': 0.80,       # Z哥核心战法，纪律性最高
    '破黄线':  0.70,       # 趋势反转信号
    '跌破白线': 0.65,       # 短期趋势破位
    '盈转亏':  0.55,       # 心理止损信号
    'J钝化':   0.60,       # 超买钝化，常见回调
    '顶背离':  0.65,       # 量价背离
    '次高放量': 0.60,       # 放量滞涨
    '突信号':  0.70,       # 急涨急跌
    'S1':      0.50,       # 第一次警示
    'S2':      0.60,       # 第二次警示
    'S3':      0.75,       # 第三次警示，必须走
    '死叉':    0.55,       # MACD 死叉
    '连续阳线': 0.50,       # 加速赶顶
    '趋势线双阳': 0.50,    # 短期过热
    '突破前高': 0.45,       # 放飞信号，可能继续涨
    '3/4阴量': 0.55,       # 量能衰竭

    # 买入信号
    '超卖缩量拐头B': 0.55,
    '超卖缩量B':     0.55,
    '原始B1':        0.50,
    '超卖超缩量B':   0.55,
    '回踩白线B':     0.60,
    '回踩超级B':     0.50,
    '回踩黄线B':     0.55,
    '共振买入':      0.60,
    '强红':          0.55,
}

# 默认胜率（未知信号）
DEFAULT_WIN_RATE = 0.50


def estimate_win_rate(signals: list, market_sentiment: str = 'neutral') -> float:
    """根据信号列表和市场情绪估算综合胜率。

    多信号共振时取加权平均，并加上共振加成。

    Args:
        signals: 触发的信号名称列表
        market_sentiment: 'bull' / 'neutral' / 'bear'

    Returns:
        综合胜率 (0-1)
    """
    if not signals:
        return DEFAULT_WIN_RATE

    # 取各信号的胜率
    rates = [SIGNAL_WIN_RATE.get(s, DEFAULT_WIN_RATE) for s in signals]

    # 加权平均（胜率高的信号权重更大）
    weighted = sum(r * r for r in rates) / sum(rates)  # r²加权

    # 多信号共振加成
    if len(signals) >= 3:
        weighted = min(weighted + 0.05, 0.85)
    elif len(signals) >= 2:
        weighted = min(weighted + 0.03, 0.80)

    # 市场情绪调整
    if market_sentiment == 'bear':
        weighted = min(weighted + 0.05, 0.85)  # 空头区间卖出信号更可靠
    elif market_sentiment == 'bull':
        weighted = max(weighted - 0.05, 0.40)  # 多头区间卖出信号可能误判

    return round(weighted, 3)


def half_kelly(rr_ratio: float, win_rate: float) -> float:
    """半凯利公式计算建议仓位比例。

    f* = (p*b - q) / (2*b)

    Args:
        rr_ratio: 风险收益比（>1 表示收益大于风险）
        win_rate: 胜率估算 (0-1)

    Returns:
        建议仓位比例 (0-0.5)
    """
    if rr_ratio <= 0 or win_rate <= 0:
        return 0.0

    b = rr_ratio
    p = win_rate
    q = 1 - p

    # 完整凯利
    kelly = (p * b - q) / b

    # 如果 edge 为负，不建仓
    if kelly <= 0:
        return 0.0

    # 半凯利
    half = kelly / 2.0

    return half


def compute_position_advice(
    signals: list,
    rr_ratio: float,
    market_sentiment: str = 'neutral',
    j_value: float = None,
    white_above_yellow: bool = True,
    signal_direction: str = 'sell',  # 'sell' or 'buy'
) -> dict:
    """综合计算仓位建议。

    结合半凯利公式 + Z哥实战规则。

    Args:
        signals: 触发的信号列表
        rr_ratio: 风险收益比
        market_sentiment: 'bull' / 'neutral' / 'bear'
        j_value: 当前 J 值（用于 Z哥调整）
        white_above_yellow: 白线是否在黄线上方
        signal_direction: 'sell'（卖出建议）或 'buy'（买入建议）

    Returns:
        dict with keys: position_pct, action, kelly_raw, win_rate, reasoning
    """
    # 1. 估算胜率
    win_rate = estimate_win_rate(signals, market_sentiment)

    # 2. 计算半凯利原始值
    kelly_raw = half_kelly(rr_ratio, win_rate)

    # 3. Z哥实战调整
    z_multiplier = 1.0
    z_reasons = []

    # 市场环境调整
    if market_sentiment == 'bear':
        z_multiplier *= 0.5
        z_reasons.append('空头区间仓位减半')

    # 多头排列状态
    if not white_above_yellow:
        z_multiplier *= 0.3
        z_reasons.append('白线<黄线(趋势偏空)')

    # J 值极端调整
    if j_value is not None:
        if signal_direction == 'sell':
            if j_value > 100:
                z_multiplier *= 1.2
                z_reasons.append(f'J={j_value:.0f}严重超买，卖出信号加成')
            elif j_value > 80:
                z_multiplier *= 1.0
            elif j_value < 20:
                z_multiplier *= 0.7
                z_reasons.append(f'J={j_value:.0f}超卖区，卖出信号弱化')
        elif signal_direction == 'buy':
            if j_value < 10:
                z_multiplier *= 1.2
                z_reasons.append(f'J={j_value:.0f}深度超卖，买入信号加成')
            elif j_value < 20:
                z_multiplier *= 1.0
            elif j_value > 80:
                z_multiplier *= 0.7
                z_reasons.append(f'J={j_value:.0f}偏高，买入信号弱化')

    # 特殊信号覆盖（Z哥硬规则）
    if signal_direction == 'sell':
        if '滴滴战法' in signals and market_sentiment == 'bear':
            # 空头区间滴滴 = 全走，直接返回 100% 减仓
            return {
                'position_pct': 0,
                'action': '全仓清仓',
                'exit_pct': 100,
                'kelly_raw': kelly_raw,
                'win_rate': win_rate,
                'reasoning': '空头区间滴滴战法=全走（Z哥硬规则）',
            }
        if '跌破白线' in signals and not white_above_yellow:
            return {
                'position_pct': 0,
                'action': '清仓',
                'exit_pct': 100,
                'kelly_raw': kelly_raw,
                'win_rate': win_rate,
                'reasoning': '跌破白线+白<黄=趋势反转，清仓',
            }
        if 'S3' in signals:
            return {
                'position_pct': 0,
                'action': '清仓',
                'exit_pct': 100,
                'kelly_raw': kelly_raw,
                'win_rate': win_rate,
                'reasoning': 'S3第三次警示=清仓',
            }

    # 4. 应用 Z哥调整
    adjusted = kelly_raw * z_multiplier

    # 5. 上限 50%，下限 0%
    adjusted = min(max(adjusted, 0.0), 0.50)

    # 6. 确定操作建议
    if signal_direction == 'sell':
        # 卖出方向：position_pct 是建议剩余持仓比例
        exit_pct = round((1 - adjusted) * 100, 0)  # 减仓百分比
        if exit_pct >= 80:
            action = '清仓'
        elif exit_pct >= 40:
            action = '减半'
        elif exit_pct >= 20:
            action = '减仓1/3'
        else:
            action = '观察'

        reasoning = f'半凯利={kelly_raw:.1%}'
        if z_reasons:
            reasoning += ' × ' + ' × '.join(z_reasons)
        reasoning += f' → 建议{action}'

        return {
            'position_pct': round(adjusted * 100, 1),
            'action': action,
            'exit_pct': exit_pct,
            'kelly_raw': kelly_raw,
            'win_rate': win_rate,
            'reasoning': reasoning,
        }
    else:
        # 买入方向：position_pct 是建议建仓比例
        if adjusted >= 0.40:
            action = '可建仓'
        elif adjusted >= 0.20:
            action = '轻仓试探'
        elif adjusted > 0:
            action = '观察'
        else:
            action = '不建仓'

        reasoning = f'半凯利={kelly_raw:.1%}'
        if z_reasons:
            reasoning += ' × ' + ' × '.join(z_reasons)
        reasoning += f' → {action}'

        return {
            'position_pct': round(adjusted * 100, 1),
            'action': action,
            'kelly_raw': kelly_raw,
            'win_rate': win_rate,
            'reasoning': reasoning,
        }


def format_position_advice(advice: dict) -> str:
    """格式化仓位建议为一行文字"""
    if advice.get('exit_pct') is not None:
        # 卖出建议
        return f"{advice['action']}({advice['exit_pct']:.0f}%) | {advice['reasoning']}"
    else:
        # 买入建议
        return f"{advice['action']} {advice['position_pct']:.1f}% | {advice['reasoning']}"
