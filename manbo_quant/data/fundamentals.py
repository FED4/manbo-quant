"""
data/fundamentals.py — Fundamental financial data fetcher
Sources: yfinance (financials), FMP free tier (analyst estimates)
"""
import logging
from datetime import datetime

log = logging.getLogger("manbo-quant")


def fetch_yahoo_fundamentals(code: str, market: str) -> dict:
    """Fetch fundamental data from yfinance.

    Returns dict with: pe, pb, ps, roe, revenue, net_income,
    debt_ratio, gross_margin, revenue_growth, earnings_growth,
    free_cash_flow, market_cap
    """
    import yfinance as yf

    result = {
        'code': code, 'market': market,
        'date': datetime.now().strftime('%Y-%m-%d'),
    }

    try:
        ticker = yf.Ticker(code)

        # From .info (instant metrics)
        info = ticker.info
        result['pe'] = info.get('trailingPE')
        result['pb'] = info.get('priceToBook')
        result['ps'] = info.get('priceToSalesTrailing12Months')
        result['market_cap'] = info.get('marketCap')
        result['gross_margin'] = info.get('grossMargins')
        result['debt_ratio'] = None

        # Calculate debt_ratio from info
        total_debt = info.get('totalDebt', 0) or 0
        total_equity = info.get('totalStockholderEquity', 0) or 0
        if total_equity > 0:
            result['debt_ratio'] = round(total_debt / total_equity, 3)

        # From financial statements (quarterly/annual)
        try:
            inc = ticker.income_stmt
            if inc is not None and not inc.empty:
                # Get latest annual values
                latest = inc.iloc[:, 0] if inc.shape[1] > 0 else None
                prev = inc.iloc[:, 1] if inc.shape[1] > 1 else None

                if latest is not None:
                    result['revenue'] = float(latest.get('Total Revenue', 0) or 0)
                    result['net_income'] = float(latest.get('Net Income', 0) or 0)

                if latest is not None and prev is not None:
                    rev_latest = float(latest.get('Total Revenue', 0) or 0)
                    rev_prev = float(prev.get('Total Revenue', 0) or 0)
                    if rev_prev > 0:
                        result['revenue_growth'] = round((rev_latest - rev_prev) / rev_prev * 100, 1)

                    ni_latest = float(latest.get('Net Income', 0) or 0)
                    ni_prev = float(prev.get('Net Income', 0) or 0)
                    if ni_prev > 0:
                        result['earnings_growth'] = round((ni_latest - ni_prev) / ni_prev * 100, 1)
        except Exception as e:
            log.debug(f"Income stmt error for {code}: {e}")

        # Calculate ROE
        if result.get('net_income') and total_equity > 0:
            result['roe'] = round(result['net_income'] / total_equity * 100, 1)

        # Free cash flow
        try:
            cf = ticker.cashflow
            if cf is not None and not cf.empty:
                latest_cf = cf.iloc[:, 0]
                ocf = float(latest_cf.get('Operating Cash Flow', 0) or 0)
                capex = float(latest_cf.get('Capital Expenditure', 0) or 0)
                result['free_cash_flow'] = ocf + capex  # capex is negative
        except Exception as e:
            log.debug(f"Cashflow error for {code}: {e}")

    except Exception as e:
        log.error(f"Fundamentals fetch error for {code}: {e}")

    return result


def fetch_a_share_fundamentals(code: str) -> dict:
    """Fetch A-share fundamental data from akshare.

    Returns same structure as fetch_yahoo_fundamentals.
    """
    result = {
        'code': code, 'market': 'A',
        'date': datetime.now().strftime('%Y-%m-%d'),
    }

    try:
        import akshare as ak
        import time

        # Basic info
        try:
            df = ak.stock_individual_info_em(symbol=code)
            info_dict = dict(zip(df['item'], df['value']))
            result['pe'] = _safe_float(info_dict.get('市盈率(动态)'))
            result['pb'] = _safe_float(info_dict.get('市净率'))
            result['market_cap'] = _safe_float(info_dict.get('总市值'))
        except Exception as e:
            log.debug(f"A-share info error for {code}: {e}")

        time.sleep(0.3)

        # Financial indicators
        try:
            df = ak.stock_financial_abstract_ths(symbol=code, indicator="按年度")
            if df is not None and not df.empty:
                latest = df.iloc[0] if len(df) > 0 else None
                if latest is not None:
                    result['revenue'] = _safe_float(latest.get('营业总收入'))
                    result['net_income'] = _safe_float(latest.get('净利润'))
                    result['gross_margin'] = _safe_pct(latest.get('销售毛利率'))

                    if len(df) > 1:
                        prev = df.iloc[1]
                        rev_now = _safe_float(latest.get('营业总收入'))
                        rev_old = _safe_float(prev.get('营业总收入'))
                        if rev_old and rev_old > 0:
                            result['revenue_growth'] = round((rev_now - rev_old) / rev_old * 100, 1)
        except Exception as e:
            log.debug(f"A-share financial error for {code}: {e}")

    except Exception as e:
        log.error(f"A-share fundamentals error for {code}: {e}")

    return result


def fetch_fundamentals(code: str, market: str) -> dict:
    """Fetch fundamentals for any market."""
    if market == 'A':
        return fetch_a_share_fundamentals(code)
    else:
        return fetch_yahoo_fundamentals(code, market)


def refresh_fundamentals(code: str = None, market: str = None):
    """Refresh fundamentals for a single stock or entire pool.

    Saves results to the fundamentals table.
    """
    from manbo_quant.storage.db import get_pool, get_pool_by_market, save_fundamentals

    if code:
        from manbo_quant.data.market import normalize_code
        code, market = normalize_code(code, market)
        stocks = [{'code': code, 'market': market}]
    elif market:
        stocks = get_pool_by_market(market)
    else:
        stocks = get_pool()

    import time
    for stock in stocks:
        try:
            data = fetch_fundamentals(stock['code'], stock['market'])
            if data.get('date'):
                save_fundamentals(stock['code'], data['date'], data)
                log.info(f"Updated fundamentals: {stock['code']}")
            if market == 'A':
                time.sleep(0.5)  # akshare rate limit
        except Exception as e:
            log.error(f"Refresh error for {stock['code']}: {e}")


def _safe_float(val):
    """Convert string/None to float."""
    if val is None or val == '-' or val == '':
        return None
    try:
        s = str(val).replace(',', '').replace('%', '').strip()
        return float(s)
    except (ValueError, TypeError):
        return None


def _safe_pct(val):
    """Convert percentage string to decimal fraction."""
    v = _safe_float(val)
    if v is not None and abs(v) > 1:
        return v / 100
    return v
