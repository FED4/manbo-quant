"""
data/market.py — Unified stock quote fetcher (Tencent/Sina/yfinance)
A-shares: Tencent Finance API (curl_cffi) + Sina Finance fallback
HK/US: yfinance (curl_cffi)
"""
import re
import time
import logging
from datetime import datetime, timedelta

log = logging.getLogger("stock-monitor")

# ── yfinance rate limiter ──
_last_yf_request = 0.0
_YF_MIN_INTERVAL = 1.5  # seconds between yfinance calls

def _yf_rate_limit():
    global _last_yf_request
    now = time.time()
    elapsed = now - _last_yf_request
    if elapsed < _YF_MIN_INTERVAL:
        time.sleep(_YF_MIN_INTERVAL - elapsed)
    _last_yf_request = time.time()

def _session():
    """Get a curl_cffi session with browser impersonation."""
    from curl_cffi import requests as cffi_requests
    return cffi_requests.Session(impersonate="chrome")

def detect_market(code: str) -> str:
    """Auto-detect market from stock code format."""
    code = code.strip().upper()
    if re.match(r'^[A-Z]+$', code):
        return 'US'
    if code.endswith('.HK') or code.endswith('.SI'):
        return 'HK'
    if re.match(r'^\d{5}$', code):
        return 'HK'
    if re.match(r'^6\d{5}$', code):
        return 'A'
    if re.match(r'^[03]\d{5}$', code):
        return 'A'
    if re.match(r'^8\d{5}$', code) or re.match(r'^4\d{5}$', code):
        return 'A'
    return 'A'

def normalize_code(code: str, market: str = None) -> tuple:
    """Normalize stock code and return (normalized_code, market)."""
    code = code.strip().upper()
    if market is None:
        market = detect_market(code)
    if market == 'US':
        return code, 'US'
    elif market == 'HK':
        if not code.endswith('.HK'):
            code = code + '.HK'
        return code, 'HK'
    else:
        return code.zfill(6), 'A'

def get_quote(code: str, market: str = None):
    code, market = normalize_code(code, market)
    if market == 'A':
        return _get_a_quote_tencent(code)
    else:
        return _get_global_quote(code, market)

def get_history(code: str, market: str = None, days: int = 120):
    code, market = normalize_code(code, market)
    if market == 'A':
        return _get_a_history_tencent(code, days)
    else:
        return _get_global_history(code, market, days)

def get_batch_quotes(codes: list):
    results = {}
    for c in codes:
        try:
            results[c] = get_quote(c)
        except Exception as e:
            log.warning(f"Failed to fetch {c}: {e}")
    return results

# ── A-share: Tencent Finance ──

def _a_prefix(code: str) -> str:
    """Return Tencent prefix: sh/sz."""
    code = code.zfill(6)
    if code.startswith(('6',)):
        return 'sh'
    else:
        return 'sz'

def _get_a_quote_tencent(code: str):
    """A-share real-time quote via Tencent Finance."""
    code = code.zfill(6)
    prefix = _a_prefix(code)
    try:
        s = _session()
        r = s.get(f'https://qt.gtimg.cn/q={prefix}{code}', timeout=10)
        text = r.text
        # Parse: v_sh600519="1~name~code~close~pre_close~..."
        m = re.search(r'"([^"]*)"', text)
        if not m:
            return None
        parts = m.group(1).split('~')
        if len(parts) < 48:
            return None
        close = float(parts[3]) if parts[3] else 0
        pre_close = float(parts[4]) if parts[4] else 0
        pct = ((close - pre_close) / pre_close * 100) if pre_close else 0
        return {
            'code': code, 'market': 'A',
            'name': parts[1],
            'open': float(parts[5]) if parts[5] else 0,
            'high': float(parts[33]) if parts[33] else 0,
            'low': float(parts[34]) if parts[34] else 0,
            'close': close,
            'volume': float(parts[6]) if parts[6] else 0,
            'turnover': float(parts[37]) if parts[37] else 0,
            'pct_change': round(pct, 2),
            'change': round(close - pre_close, 2),
            'turnover_rate': float(parts[38]) if parts[38] else 0,
            'volume_ratio': None,
            'pe': float(parts[39]) if parts[39] else None,
            'pb': float(parts[46]) if len(parts) > 46 and parts[46] else None,
            'total_mv': float(parts[45]) if len(parts) > 45 and parts[45] else None,
            'circ_mv': None,
        }
    except Exception as e:
        log.error(f"Tencent quote error for {code}: {e}")
        return _get_a_quote_sina(code)

def _get_a_quote_sina(code: str):
    """Fallback: A-share quote via Sina Finance."""
    code = code.zfill(6)
    prefix = _a_prefix(code)
    try:
        s = _session()
        r = s.get(f'https://hq.sinajs.cn/list={prefix}{code}',
                   headers={'Referer': 'https://finance.sina.com.cn/'}, timeout=10)
        m = re.search(r'"([^"]*)"', r.text)
        if not m:
            return None
        parts = m.group(1).split(',')
        if len(parts) < 32:
            return None
        name = parts[0]
        open_p = float(parts[1]) if parts[1] else 0
        pre_close = float(parts[2]) if parts[2] else 0
        close = float(parts[3]) if parts[3] else 0
        high = float(parts[4]) if parts[4] else 0
        low = float(parts[5]) if parts[5] else 0
        vol = float(parts[8]) if parts[8] else 0
        turnover = float(parts[9]) if parts[9] else 0
        pct = ((close - pre_close) / pre_close * 100) if pre_close else 0
        return {
            'code': code, 'market': 'A', 'name': name,
            'open': open_p, 'high': high, 'low': low, 'close': close,
            'volume': vol, 'turnover': turnover,
            'pct_change': round(pct, 2), 'change': round(close - pre_close, 2),
            'turnover_rate': 0, 'volume_ratio': None,
            'pe': None, 'pb': None, 'total_mv': None, 'circ_mv': None,
        }
    except Exception as e:
        log.error(f"Sina quote error for {code}: {e}")
        return None

def _get_a_history_tencent(code: str, days: int):
    """A-share historical daily K via Tencent Finance."""
    import pandas as pd
    code = code.zfill(6)
    prefix = _a_prefix(code)
    try:
        s = _session()
        end_date = datetime.now().strftime('%Y-%m-%d')
        start_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
        url = f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},day,{start_date},{end_date},2000,qfq'
        r = s.get(url, timeout=15)
        data = r.json()
        # Navigate: data -> {prefix}{code} -> qfqday or day
        stock_data = data.get('data', {}).get(f'{prefix}{code}', {})
        klines = stock_data.get('qfqday') or stock_data.get('day') or []
        if not klines:
            return None
        rows = []
        for k in klines:
            # k = [date, open, close, high, low, volume]
            if len(k) >= 6:
                rows.append({
                    'date': str(k[0]),
                    'open': float(k[1]) if k[1] else 0,
                    'close': float(k[2]) if k[2] else 0,
                    'high': float(k[3]) if k[3] else 0,
                    'low': float(k[4]) if k[4] else 0,
                    'volume': float(k[5]) if k[5] else 0,
                    'turnover': 0,
                })
        if not rows:
            return None
        df = pd.DataFrame(rows)
        df['pct_change'] = df['close'].pct_change() * 100
        return df
    except Exception as e:
        log.error(f"Tencent history error for {code}: {e}")
        return _get_a_history_sina(code, days)

def _get_a_history_sina(code: str, days: int):
    """Fallback: A-share history via Sina Finance K-line API."""
    import pandas as pd
    code = code.zfill(6)
    prefix = _a_prefix(code)
    try:
        s = _session()
        url = f'https://quotes.sina.cn/cn/api/jsonp_v2.php/var=/CN_MarketDataService.getKLineData?symbol={prefix}{code}&scale=240&ma=no&datalen={days}'
        r = s.get(url, timeout=15, headers={'Referer': 'https://finance.sina.com.cn/'})
        # Parse JSONP
        text = r.text
        m = re.search(r'\((.*)\)', text, re.DOTALL)
        if not m:
            return None
        import json
        items = json.loads(m.group(1))
        rows = []
        for item in items:
            rows.append({
                'date': item.get('day', ''),
                'open': float(item.get('open', 0)),
                'close': float(item.get('close', 0)),
                'high': float(item.get('high', 0)),
                'low': float(item.get('low', 0)),
                'volume': float(item.get('volume', 0)),
                'turnover': 0,
            })
        if not rows:
            return None
        df = pd.DataFrame(rows)
        df['pct_change'] = df['close'].pct_change() * 100
        return df
    except Exception as e:
        log.error(f"Sina history error for {code}: {e}")
        return None

# ── HK / US via Finviz (primary) / yfinance (fallback) ──

def _is_finviz_supported(code: str) -> bool:
    """Check if stock is supported by Finviz (pure US tickers only)."""
    # Finviz only supports plain US tickers (no .TW, .L, .DE, .PA, .HK etc.)
    return bool(re.match(r'^[A-Z]+$', code))

def _get_finviz_data(code: str) -> dict:
    """Fetch embedded chart JSON from Finviz quote page."""
    import json as _json
    s = _session()
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    url = f'https://finviz.com/quote.ashx?t={code}'
    r = s.get(url, timeout=15, headers=headers)
    if r.status_code != 200:
        return None
    m = re.search(r'var data = ({.*?});', r.text, re.DOTALL)
    if not m:
        return None
    return _json.loads(m.group(1))

# Finviz rate limiter (separate from yfinance)
_last_finviz_request = 0.0
_FINVIZ_MIN_INTERVAL = 1.0

def _finviz_rate_limit():
    global _last_finviz_request
    now = time.time()
    elapsed = now - _last_finviz_request
    if elapsed < _FINVIZ_MIN_INTERVAL:
        time.sleep(_FINVIZ_MIN_INTERVAL - elapsed)
    _last_finviz_request = time.time()

def _get_global_quote(code: str, market: str):
    """HK/US quote — try Finviz first, fallback to yfinance."""
    # Try Finviz for US-only tickers
    if _is_finviz_supported(code):
        try:
            _finviz_rate_limit()
            data = _get_finviz_data(code)
            if data and data.get('close'):
                closes = data['close']
                opens = data['open']
                highs = data['high']
                lows = data['low']
                volumes = data['volume']
                last_close = closes[-1]
                prev_close = data.get('prevClose') or (closes[-2] if len(closes) > 1 else last_close)
                pct_change = data.get('perfDayPct', ((last_close - prev_close) / prev_close * 100) if prev_close else 0)
                return {
                    'code': code, 'market': market,
                    'name': code,
                    'open': opens[-1],
                    'high': highs[-1],
                    'low': lows[-1],
                    'close': last_close,
                    'volume': volumes[-1],
                    'turnover': 0,
                    'pct_change': round(pct_change, 2),
                    'change': round(last_close - prev_close, 4),
                    'turnover_rate': 0, 'volume_ratio': None,
                    'pe': None, 'pb': None, 'total_mv': None, 'circ_mv': None,
                }
        except Exception as e:
            log.warning(f"Finviz quote failed for {code}: {e}")

    # Fallback to yfinance
    import yfinance as yf
    _yf_rate_limit()
    try:
        ticker = yf.Ticker(code)
        info = ticker.info
        hist = ticker.history(period="5d")
        if hist.empty:
            return None
        last = hist.iloc[-1]
        prev_close = hist['Close'].iloc[-2] if len(hist) > 1 else last['Close']
        close = float(last['Close'])
        pct_change = ((close - prev_close) / prev_close * 100) if prev_close else 0
        return {
            'code': code, 'market': market,
            'name': info.get('shortName', info.get('longName', code)),
            'open': float(last['Open']),
            'high': float(last['High']),
            'low': float(last['Low']),
            'close': close,
            'volume': float(last['Volume']),
            'turnover': 0,
            'pct_change': round(pct_change, 2),
            'change': round(close - prev_close, 4),
            'turnover_rate': 0, 'volume_ratio': None,
            'pe': info.get('trailingPE'),
            'pb': info.get('priceToBook'),
            'total_mv': info.get('marketCap'),
            'circ_mv': None,
        }
    except Exception as e:
        log.error(f"Global quote error for {code}: {e}")
        return None

def _get_global_history(code: str, market: str, days: int):
    """HK/US historical daily data — try Finviz first, fallback to yfinance."""
    # Try Finviz for US-only tickers
    if _is_finviz_supported(code):
        try:
            _finviz_rate_limit()
            import pandas as pd
            from datetime import datetime as _dt
            data = _get_finviz_data(code)
            if data and data.get('close'):
                dates_ts = data.get('date', [])
                closes = data['close']
                opens = data['open']
                highs = data['high']
                lows = data['low']
                volumes = data['volume']

                # Take only last N days
                n = min(days, len(closes))
                dates_str = [_dt.utcfromtimestamp(ts).strftime('%Y-%m-%d') for ts in dates_ts[-n:]]

                df = pd.DataFrame({
                    'date': dates_str,
                    'open': opens[-n:],
                    'high': highs[-n:],
                    'low': lows[-n:],
                    'close': closes[-n:],
                    'volume': volumes[-n:],
                    'turnover': [0] * n,
                })
                df['pct_change'] = df['close'].pct_change() * 100
                return df
        except Exception as e:
            log.warning(f"Finviz history failed for {code}: {e}")

    # Fallback to yfinance
    import pandas as pd
    import yfinance as yf
    _yf_rate_limit()
    try:
        ticker = yf.Ticker(code)
        df = ticker.history(period=f"{days}d")
        if df.empty:
            return None
        df = df.reset_index()
        df['date'] = df['Date'].dt.strftime('%Y-%m-%d')
        df['turnover'] = 0
        df['pct_change'] = df['Close'].pct_change() * 100
        df.columns = [c.lower() for c in df.columns]
        return df[['date','open','high','low','close','volume','turnover','pct_change']].copy()
    except Exception as e:
        log.error(f"Global history error for {code}: {e}")
        return None
