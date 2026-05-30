"""
analysis/scoring.py — Multi-dimensional stock scoring engine
Integrates technical, fundamental, supply-chain, and macro perspectives.
"""
import logging
from datetime import datetime

log = logging.getLogger("manbo-quant")

# Default weights (from config.yaml)
DEFAULT_WEIGHTS = {
    'technical': 0.30,
    'fundamental': 0.30,
    'supply_chain': 0.20,
    'macro': 0.20,
}


def score_technical(indicators: dict) -> tuple:
    """Score technical dimension (0-100).

    Based on: trend (MA alignment), momentum (MACD/KDJ), volatility (Bollinger), volume.
    """
    score = 50  # neutral start
    details = []

    # Trend: MA alignment
    ma5 = indicators.get('ma5')
    ma20 = indicators.get('ma20')
    ma60 = indicators.get('ma60')
    close = indicators.get('close')

    if ma5 and ma20 and ma60 and close:
        if close > ma5 > ma20 > ma60:
            score += 20
            details.append("多头排列(收盘>MA5>MA20>MA60)")
        elif close < ma5 < ma20 < ma60:
            score -= 20
            details.append("空头排列")
        elif close > ma20:
            score += 10
            details.append("收盘>MA20")
        elif close < ma20:
            score -= 10
            details.append("收盘<MA20")

    # Momentum: MACD
    macd_dif = indicators.get('macd_dif')
    macd_hist = indicators.get('macd_hist')
    if macd_dif is not None:
        if macd_dif > 0:
            score += 10
            details.append("MACD零轴上方")
        else:
            score -= 10
            details.append("MACD零轴下方")
        if macd_hist is not None and macd_hist > 0:
            score += 5
            details.append("MACD红柱")

    # Momentum: KDJ
    kdj_j = indicators.get('kdj_j')
    if kdj_j is not None:
        if kdj_j > 100:
            score -= 5
            details.append(f"J={kdj_j:.0f}超买")
        elif kdj_j < 0:
            score += 5
            details.append(f"J={kdj_j:.0f}超卖(潜在反弹)")

    # RSI
    rsi6 = indicators.get('rsi6')
    if rsi6 is not None:
        if rsi6 > 70:
            score -= 10
            details.append(f"RSI6={rsi6:.0f}超买")
        elif rsi6 < 30:
            score += 10
            details.append(f"RSI6={rsi6:.0f}超卖")

    # Volume
    volume_ratio = indicators.get('volume_ratio')
    if volume_ratio is not None:
        if volume_ratio > 2:
            score += 5
            details.append(f"放量({volume_ratio:.1f}倍)")
        elif volume_ratio < 0.5:
            score -= 5
            details.append(f"缩量({volume_ratio:.1f}倍)")

    score = max(0, min(100, score))
    return score, details


def score_fundamental(quote: dict, fundamentals: dict = None) -> tuple:
    """Score fundamental dimension (0-100).

    Uses PE, PB, ROE, growth from quote info and fundamentals table.
    """
    score = 50
    details = []

    if not quote:
        return score, ["无基本面数据"]

    # PE valuation
    pe = quote.get('pe')
    if pe is not None:
        if pe < 0:
            score -= 15
            details.append(f"亏损(PE={pe:.1f})")
        elif pe < 15:
            score += 15
            details.append(f"低估值(PE={pe:.1f})")
        elif pe < 30:
            score += 5
            details.append(f"合理估值(PE={pe:.1f})")
        elif pe < 60:
            score -= 5
            details.append(f"偏高估值(PE={pe:.1f})")
        else:
            score -= 15
            details.append(f"高估值(PE={pe:.1f})")

    # PB
    pb = quote.get('pb')
    if pb is not None:
        if pb < 1:
            score += 10
            details.append(f"破净(PB={pb:.2f})")
        elif pb < 3:
            score += 5
            details.append(f"PB合理({pb:.2f})")
        else:
            score -= 5
            details.append(f"PB偏高({pb:.2f})")

    # From fundamentals table (if available)
    if fundamentals:
        roe = fundamentals.get('roe')
        if roe is not None:
            if roe > 15:
                score += 10
                details.append(f"高ROE={roe:.1f}%")
            elif roe > 8:
                score += 5
            else:
                score -= 5
                details.append(f"低ROE={roe:.1f}%")

        growth = fundamentals.get('revenue_growth')
        if growth is not None:
            if growth > 20:
                score += 10
                details.append(f"高增长={growth:.0f}%")
            elif growth > 0:
                score += 5
            else:
                score -= 10
                details.append(f"负增长={growth:.0f}%")

    score = max(0, min(100, score))
    return score, details


def score_supply_chain(code: str, market: str) -> tuple:
    """Score supply-chain position (0-100).

    Checks if stock is a known bottleneck/chokepoint node.
    """
    from manbo_quant.storage.db import get_conn
    score = 50  # default neutral
    details = ["无供应链数据"]

    try:
        conn = get_conn()
        row = conn.execute(
            "SELECT * FROM supply_chain_nodes WHERE company_code=? ORDER BY updated_at DESC LIMIT 1",
            (code,)
        ).fetchone()
        conn.close()
        if row:
            data = dict(row)
            score = data.get('chokepoint_score', 50)
            node_type = data.get('node_type', '')
            chain = data.get('chain_name', '')
            details = [f"{chain}链 - {node_type}节点"]
    except Exception as e:
        log.debug(f"Supply chain score error for {code}: {e}")

    return score, details


def score_macro(market: str) -> tuple:
    """Score macro environment (0-100).

    TODO: Integrate with macro indicators (interest rates, CPI, etc.)
    Currently returns neutral with guidance.
    """
    # Placeholder — will be enhanced with actual macro data
    score = 50
    details = ["宏观环境: 数据待接入"]

    # Simple heuristic based on market
    if market == 'A':
        details.append("A股市场: 需关注政策面")
    elif market == 'US':
        details.append("美股市场: 需关注美联储利率")

    return score, details


def score_stock(code: str, market: str, indicators: dict, quote: dict,
                weights: dict = None) -> dict:
    """Calculate composite score for a stock.

    Returns dict with scores per dimension and composite.
    """
    weights = weights or DEFAULT_WEIGHTS

    from manbo_quant.storage.db import get_latest_fundamentals
    fundamentals = get_latest_fundamentals(code)

    tech_score, tech_details = score_technical(indicators)
    fund_score, fund_details = score_fundamental(quote, fundamentals)
    chain_score, chain_details = score_supply_chain(code, market)
    macro_score, macro_details = score_macro(market)

    composite = (
        tech_score * weights['technical'] +
        fund_score * weights['fundamental'] +
        chain_score * weights['supply_chain'] +
        macro_score * weights['macro']
    )

    # Save to DB
    try:
        from manbo_quant.storage.db import save_score
        today = datetime.now().strftime('%Y-%m-%d')
        save_score(code, today, {
            'technical': tech_score,
            'fundamental': fund_score,
            'supply_chain': chain_score,
            'macro': macro_score,
            'composite': composite,
            'details': {
                'technical': '; '.join(tech_details),
                'fundamental': '; '.join(fund_details),
                'supply_chain': '; '.join(chain_details),
                'macro': '; '.join(macro_details),
            }
        })
    except Exception as e:
        log.debug(f"Score save error: {e}")

    return {
        'code': code,
        'market': market,
        'technical': tech_score,
        'fundamental': fund_score,
        'supply_chain': chain_score,
        'macro': macro_score,
        'composite': composite,
        'details': {
            'technical': '; '.join(tech_details),
            'fundamental': '; '.join(fund_details),
            'supply_chain': '; '.join(chain_details),
            'macro': '; '.join(macro_details),
        }
    }
