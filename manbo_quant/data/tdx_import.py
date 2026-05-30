"""
tdx_import.py — 通达信股池导入
支持格式：
1. .blk 二进制文件（通达信自选股/板块文件）
2. .txt 文本文件（通达信导出的代码列表）
3. 直接粘贴的代码列表
"""
import struct
import re
import logging
from pathlib import Path
from modules.db import add_stock
from modules.fetcher import detect_market, normalize_code, get_quote

log = logging.getLogger("stock-monitor")


def parse_blk(filepath: str) -> list:
    """解析通达信 .blk 文件，返回 [(code, market)] 列表。
    实际格式为文本：每行一个代码，格式为 市场前缀(0=深圳,1=上海) + 6位代码。
    也可能包含特殊格式如 "74#BILI"(港股) 或 "31#XXXXX"(指数/ETF)。
    """
    stocks = []
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            line = line.strip().strip('\x00')
            if not line:
                continue
            # 格式1: 市场前缀 + 6位代码 (如 "1600500" = 上海600500, "0301089" = 深圳301089)
            m = re.match(r'^([01])(\d{6})$', line)
            if m:
                code = m.group(2)
                stocks.append((code, 'A'))
                continue
            # 格式2: 纯6位数字
            m = re.match(r'^(\d{6})$', line)
            if m:
                stocks.append((m.group(1), 'A'))
                continue
            # 格式3: "74#XXXXX" 港股
            m = re.match(r'^74#(.+)$', line)
            if m:
                stocks.append((m.group(1), 'HK'))
                continue
            # 格式4: "31#XXXXX" 其他
            m = re.match(r'^31#(\d+)$', line)
            if m:
                stocks.append((m.group(1).zfill(6), 'A'))
                continue
    return stocks


def parse_txt(filepath: str) -> list:
    """解析通达信导出的文本文件。
    格式通常是每行一个代码，可能有市场前缀(如 1600519)
    """
    stocks = []
    with open(filepath, 'r', encoding='gbk', errors='ignore') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            # 去掉市场前缀 (0=深圳, 1=上海)
            m = re.match(r'^[01]?(\d{6})$', line)
            if m:
                stocks.append((m.group(1), 'A'))
                continue
            # 纯6位数字
            m = re.match(r'^(\d{6})$', line)
            if m:
                stocks.append((m.group(1), 'A'))
                continue
            # 英文代码 (美股)
            m = re.match(r'^([A-Z]+)$', line.upper().strip())
            if m:
                stocks.append((m.group(1), 'US'))
                continue
            # 港股 .HK
            m = re.match(r'^(\d{5}\.HK)$', line.upper().strip())
            if m:
                stocks.append((m.group(1), 'HK'))
                continue
    return stocks


def parse_text_input(text: str) -> list:
    """解析用户粘贴的代码列表（每行一个代码或逗号分隔）"""
    stocks = []
    # Split by newlines, commas, spaces, or tabs
    tokens = re.split(r'[\n,\s\t]+', text.strip())
    for token in tokens:
        token = token.strip().strip("'\"").upper()
        if not token:
            continue
        market = detect_market(token)
        code, market = normalize_code(token, market)
        stocks.append((code, market))
    return stocks


def import_stocks(stocks: list, fetch_names: bool = True) -> dict:
    """批量导入股票到池子。返回统计信息。"""
    added = 0
    skipped = 0
    failed = 0

    for code, market in stocks:
        try:
            name = code
            if fetch_names:
                q = get_quote(code, market)
                if q and q.get('name'):
                    name = q['name']
            add_stock(code, market, name)
            added += 1
        except Exception as e:
            log.warning(f"Import failed for {code}: {e}")
            failed += 1

    return {'added': added, 'skipped': skipped, 'failed': failed}


def import_blk(filepath: str) -> dict:
    """导入 .blk 文件"""
    stocks = parse_blk(filepath)
    return import_stocks(stocks)


def import_txt(filepath: str) -> dict:
    """导入 .txt 文件"""
    stocks = parse_txt(filepath)
    return import_stocks(stocks)


def import_text(text: str) -> dict:
    """导入文本（粘贴的代码列表）"""
    stocks = parse_text_input(text)
    return import_stocks(stocks)


if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) < 2:
        print("Usage: tdx_import.py <file.blk|file.txt>")
        sys.exit(1)
    fp = sys.argv[1]
    if fp.endswith('.blk'):
        result = import_blk(fp)
    else:
        result = import_txt(fp)
    print(f"Imported: {result}")
