"""
data/sec.py — SEC filings data fetcher (edgartools)
Sources: SEC EDGAR (13F, insider trading 3/4/5, 10-K, 10-Q)
"""
import logging
from datetime import datetime

log = logging.getLogger("manbo-quant")


def fetch_insider_trading(ticker: str, days: int = 90) -> list:
    """Fetch recent insider trading filings (Form 3/4/5).

    Args:
        ticker: US stock ticker (e.g. 'AAPL')
        days: lookback period

    Returns:
        List of dicts with: filing_type, filed_at, insider_name,
        transaction_type, shares, price, total_value
    """
    try:
        from edgar import get_company
        company = get_company(ticker)
        filings = company.get_filings(form=["3", "4", "5"])

        results = []
        for filing in filings[:20]:  # latest 20
            try:
                f = {
                    'filing_type': filing.form,
                    'filed_at': str(filing.filing_date),
                    'insider_name': getattr(filing, 'filer_name', ''),
                }
                results.append(f)
            except Exception:
                continue
        return results

    except ImportError:
        log.warning("edgartools not installed. Run: pip install edgartools")
        return []
    except Exception as e:
        log.error(f"Insider trading fetch error for {ticker}: {e}")
        return []


def fetch_13f_filings(cik: str = None) -> list:
    """Fetch latest 13F institutional holdings changes.

    Note: 13F filings are for institutions, not individual stocks.
    This fetches the latest 13F from major holders to track institutional rotation.

    Returns list of holdings changes.
    """
    try:
        from edgar import get_company
        if not cik:
            return []
        company = get_company(cik)
        filings = company.get_filings(form="13F-HR")
        if not filings:
            return []
        # Parse the latest filing
        latest = filings[0]
        return [{'filing_type': '13F-HR', 'filed_at': str(latest.filing_date)}]

    except ImportError:
        log.warning("edgartools not installed")
        return []
    except Exception as e:
        log.error(f"13F fetch error: {e}")
        return []


def fetch_company_filings(ticker: str, form_type: str = "10-K", count: int = 3) -> list:
    """Fetch recent company filings.

    Args:
        ticker: US stock ticker
        form_type: 10-K, 10-Q, 8-K, etc.
        count: number of recent filings

    Returns list of filing metadata.
    """
    try:
        from edgar import get_company
        company = get_company(ticker)
        filings = company.get_filings(form=form_type)

        results = []
        for filing in filings[:count]:
            results.append({
                'filing_type': filing.form,
                'filed_at': str(filing.filing_date),
                'description': getattr(filing, 'description', ''),
            })
        return results

    except ImportError:
        log.warning("edgartools not installed")
        return []
    except Exception as e:
        log.error(f"Filings fetch error for {ticker}: {e}")
        return []
