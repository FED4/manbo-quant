"""
manbo_quant.cli — Command-line interface for manbo-quant
"""
import argparse
import sys
import json
import logging
import yaml
from pathlib import Path
from datetime import datetime

log = logging.getLogger("manbo-quant")

CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"


def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            return yaml.safe_load(f)
    return {}


def cmd_quote(args):
    """Get real-time quote for a stock."""
    from manbo_quant.data.market import get_quote, normalize_code
    code, market = normalize_code(args.code)
    q = get_quote(code, market)
    if q:
        if args.json:
            print(json.dumps(q, indent=2, ensure_ascii=False))
        else:
            pct = q.get('pct_change', 0)
            arrow = '+' if pct > 0 else ''
            print(f"{q['name']}({q['code']}) {q['market']}")
            print(f"  现价: {q['close']}  {arrow}{pct:.2f}%")
            if q.get('pe'): print(f"  PE: {q['pe']:.1f}")
            if q.get('pb'): print(f"  PB: {q['pb']:.2f}")
            if q.get('total_mv'): print(f"  市值: {q['total_mv']/1e9:.1f}B" if q['total_mv'] > 1e9 else f"  市值: {q['total_mv']/1e6:.0f}M")
    else:
        print(f"无法获取 {args.code} 行情", file=sys.stderr)
        sys.exit(1)


def cmd_analyze(args):
    """Technical analysis for a stock."""
    from manbo_quant.data.market import get_history, normalize_code
    from manbo_quant.analysis.technical import compute_all, get_latest_indicators, detect_signals

    code, market = normalize_code(args.code)
    df = get_history(code, market, days=120)
    if df is None or df.empty:
        print(f"无法获取 {args.code} 历史数据", file=sys.stderr)
        sys.exit(1)

    df = compute_all(df)
    ind = get_latest_indicators(df)
    signals = detect_signals(df)

    if args.json:
        result = {"indicators": ind, "signals": signals}
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    else:
        print(f"=== {args.code} 技术分析 ({ind.get('date', '?')}) ===")
        print(f"价格: {ind.get('close','?')}")
        print(f"MA5={ind.get('ma5','?')}  MA20={ind.get('ma20','?')}  MA60={ind.get('ma60','?')}")
        print(f"MACD: DIF={ind.get('macd_dif','?')}  DEA={ind.get('macd_dea','?')}  HIST={ind.get('macd_hist','?')}")
        print(f"KDJ: K={ind.get('kdj_k','?')}  D={ind.get('kdj_d','?')}  J={ind.get('kdj_j','?')}")
        print(f"RSI: RSI6={ind.get('rsi6','?')}  RSI12={ind.get('rsi12','?')}")
        print(f"布林: 上={ind.get('boll_upper','?')}  中={ind.get('boll_mid','?')}  下={ind.get('boll_lower','?')}")
        print(f"量比: {ind.get('volume_ratio','?')}")
        if signals:
            print(f"信号: {', '.join(signals)}")
        else:
            print("信号: 无")


def cmd_screen(args):
    """Screen all stocks against alert rules."""
    from manbo_quant.analysis.screening import screen_all
    alerts = screen_all(market=args.market)
    if alerts:
        if args.json:
            print(json.dumps(alerts, indent=2, ensure_ascii=False))
        else:
            print(f"触发 {len(alerts)} 条预警:")
            for msg in alerts:
                print(msg)
                print("---")
    else:
        print("无预警触发")


def cmd_pool(args):
    """Manage stock pool."""
    from manbo_quant.storage.db import get_pool, add_stock, remove_stock
    from manbo_quant.data.market import get_quote, normalize_code

    if args.action == 'list':
        pool = get_pool(active_only=not args.all)
        if args.json:
            print(json.dumps(pool, indent=2, ensure_ascii=False, default=str))
        else:
            for s in pool:
                print(f"{s['market']:2s} | {s['code']} {s['name']}")
    elif args.action == 'add':
        for code in args.codes:
            normalized, market = normalize_code(code)
            q = get_quote(normalized, market)
            name = q['name'] if q else code
            add_stock(normalized, market, name)
            print(f"已添加: {name}({normalized}) [{market}]")
    elif args.action == 'remove':
        for code in args.codes:
            remove_stock(code)
            print(f"已移除: {code}")


def cmd_score(args):
    """Score a stock across all dimensions."""
    from manbo_quant.data.market import get_history, get_quote, normalize_code
    from manbo_quant.analysis.technical import compute_all, get_latest_indicators
    from manbo_quant.analysis.scoring import score_stock

    code, market = normalize_code(args.code)
    q = get_quote(code, market)
    df = get_history(code, market, days=120)

    if df is None or df.empty:
        print(f"无法获取 {args.code} 数据", file=sys.stderr)
        sys.exit(1)

    df = compute_all(df)
    ind = get_latest_indicators(df)

    result = score_stock(code, market, ind, q)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    else:
        print(f"=== {args.code} 综合评分 ===")
        print(f"技术面:   {result['technical']:.0f}/100")
        print(f"基本面:   {result['fundamental']:.0f}/100")
        print(f"供应链:   {result['supply_chain']:.0f}/100")
        print(f"宏观:     {result['macro']:.0f}/100")
        print(f"综合:     {result['composite']:.0f}/100")
        if result.get('details'):
            for k, v in result['details'].items():
                if isinstance(v, str):
                    print(f"  {k}: {v}")


def cmd_fundamentals(args):
    """Fetch and display fundamental data."""
    from manbo_quant.data.fundamentals import fetch_fundamentals
    from manbo_quant.data.market import normalize_code
    from manbo_quant.storage.db import save_fundamentals

    code, market = normalize_code(args.code)
    data = fetch_fundamentals(code, market)

    if args.save and data:
        save_fundamentals(code, data.get('date', ''), data)
        print(f"已保存基本面数据: {code}")

    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(f"=== {code} 基本面 ===")
        for k, v in data.items():
            if v is not None and not k.startswith('_'):
                if isinstance(v, float):
                    if k in ('pe', 'pb', 'ps'):
                        print(f"  {k}: {v:.2f}")
                    elif k in ('roe', 'revenue_growth', 'earnings_growth'):
                        print(f"  {k}: {v:.1f}%")
                    elif k in ('market_cap', 'revenue', 'net_income', 'free_cash_flow'):
                        if abs(v) > 1e9:
                            print(f"  {k}: {v/1e9:.1f}B")
                        elif abs(v) > 1e6:
                            print(f"  {k}: {v/1e6:.0f}M")
                        else:
                            print(f"  {k}: {v:.0f}")
                    else:
                        print(f"  {k}: {v}")
                else:
                    print(f"  {k}: {v}")


def cmd_report(args):
    """Generate daily report."""
    from manbo_quant.reports.daily import generate_daily_report
    report = generate_daily_report(market=args.market)
    print(report)


def main():
    parser = argparse.ArgumentParser(
        prog='manbo-quant',
        description='AI-powered multi-perspective investment analysis'
    )
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('--json', action='store_true', help='Output as JSON')
    sub = parser.add_subparsers(dest='command')

    # quote
    p = sub.add_parser('quote', help='Get real-time quote')
    p.add_argument('code', help='Stock code (e.g. AAPL, 600519)')

    # analyze
    p = sub.add_parser('analyze', help='Technical analysis')
    p.add_argument('code', help='Stock code')

    # screen
    p = sub.add_parser('screen', help='Screen alerts')
    p.add_argument('--market', '-m', help='Filter by market (A/HK/US)')
    p.add_argument('--all', action='store_true', help='Include inactive stocks')

    # pool
    p = sub.add_parser('pool', help='Manage stock pool')
    p.add_argument('action', choices=['list', 'add', 'remove'])
    p.add_argument('codes', nargs='*', help='Stock codes')
    p.add_argument('--all', action='store_true')

    # score
    p = sub.add_parser('score', help='Multi-dimensional scoring')
    p.add_argument('code', help='Stock code')

    # fundamentals
    p = sub.add_parser('fund', help='Fetch fundamental data')
    p.add_argument('code', help='Stock code')
    p.add_argument('--save', action='store_true', help='Save to database')

    # report
    p = sub.add_parser('report', help='Generate daily report')
    p.add_argument('--market', '-m', help='Filter by market')

    args = parser.parse_args()

    # Setup logging
    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(level=level, format='%(asctime)s %(name)s %(message)s')

    if args.command == 'quote':
        cmd_quote(args)
    elif args.command == 'analyze':
        cmd_analyze(args)
    elif args.command == 'screen':
        cmd_screen(args)
    elif args.command == 'pool':
        cmd_pool(args)
    elif args.command == 'score':
        cmd_score(args)
    elif args.command == 'fund':
        cmd_fundamentals(args)
    elif args.command == 'report':
        cmd_report(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
