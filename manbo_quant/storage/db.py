"""
storage/db.py — SQLite database for manbo-quant
Extends stock-monitor schema with fundamentals, SEC filings, analysis scores.
"""
import sqlite3
import json
import logging
from pathlib import Path
from datetime import datetime

log = logging.getLogger("manbo-quant")

# Default DB path (can be overridden via config)
DB_PATH = Path.home() / ".manbo-quant" / "manbo.db"


def set_db_path(path: str):
    global DB_PATH
    DB_PATH = Path(path).expanduser()


def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    -- Stock pool
    CREATE TABLE IF NOT EXISTS stock_pool (
        code TEXT PRIMARY KEY,
        market TEXT NOT NULL,       -- A / HK / US
        name TEXT DEFAULT '',
        sector TEXT DEFAULT '',
        industry TEXT DEFAULT '',
        added_at TEXT DEFAULT (datetime('now')),
        notes TEXT DEFAULT '',
        active INTEGER DEFAULT 1
    );

    -- Alert rules
    CREATE TABLE IF NOT EXISTS alert_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        rule_type TEXT NOT NULL,
        params TEXT DEFAULT '{}',
        enabled INTEGER DEFAULT 1,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (code) REFERENCES stock_pool(code)
    );

    -- Daily OHLCV + technical indicators
    CREATE TABLE IF NOT EXISTS daily_snapshots (
        code TEXT NOT NULL,
        date TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL,
        volume REAL, turnover REAL,
        ma5 REAL, ma10 REAL, ma20 REAL, ma60 REAL,
        macd_dif REAL, macd_dea REAL, macd_hist REAL,
        kdj_k REAL, kdj_d REAL, kdj_j REAL,
        rsi6 REAL, rsi12 REAL, rsi24 REAL,
        boll_upper REAL, boll_mid REAL, boll_lower REAL,
        atr14 REAL,
        volume_ratio REAL,
        pct_change REAL,
        PRIMARY KEY (code, date)
    );

    -- Alert history
    CREATE TABLE IF NOT EXISTS alert_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        alert_type TEXT NOT NULL,
        message TEXT,
        triggered_at TEXT DEFAULT (datetime('now'))
    );

    -- Fundamentals (quarterly)
    CREATE TABLE IF NOT EXISTS fundamentals (
        code TEXT NOT NULL,
        date TEXT NOT NULL,           -- fiscal quarter end date
        pe REAL,
        pb REAL,
        ps REAL,
        roe REAL,
        revenue REAL,
        net_income REAL,
        debt_ratio REAL,
        gross_margin REAL,
        revenue_growth REAL,          -- YoY %
        earnings_growth REAL,         -- YoY %
        free_cash_flow REAL,
        market_cap REAL,
        PRIMARY KEY (code, date)
    );

    -- SEC filings / 13F / insider trading
    CREATE TABLE IF NOT EXISTS sec_filings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        filing_type TEXT,             -- 13F, 3, 4, 5, 10-K, 10-Q
        filed_at TEXT,
        data TEXT,                    -- JSON blob
        fetched_at TEXT DEFAULT (datetime('now'))
    );

    -- Multi-perspective analysis scores
    CREATE TABLE IF NOT EXISTS analysis_scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        date TEXT NOT NULL,
        technical_score REAL,         -- 0-100
        fundamental_score REAL,       -- 0-100
        supply_chain_score REAL,      -- 0-100
        macro_score REAL,             -- 0-100
        composite_score REAL,         -- 0-100
        details TEXT,                 -- JSON with breakdown
        created_at TEXT DEFAULT (datetime('now')),
        UNIQUE(code, date)
    );

    -- Supply chain nodes (Serenity/Doomberg perspective)
    CREATE TABLE IF NOT EXISTS supply_chain_nodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_code TEXT,
        company_name TEXT,
        node_type TEXT,               -- bottleneck, supplier, customer, complementor
        chain_name TEXT,              -- e.g. "AI/GPU", "Photonics", "Memory"
        chokepoint_score REAL,        -- 0-100
        notes TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
    );

    -- Portfolios / positions
    CREATE TABLE IF NOT EXISTS positions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        entry_date TEXT,
        entry_price REAL,
        shares REAL,
        cost_basis REAL,
        current_price REAL,
        stop_loss REAL,
        target_price REAL,
        status TEXT DEFAULT 'open',   -- open, closed
        notes TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    );
    """)
    conn.commit()
    conn.close()


# ── Stock Pool CRUD ──

def add_stock(code, market, name="", sector="", industry="", notes=""):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO stock_pool (code, market, name, sector, industry, notes, active) VALUES (?,?,?,?,?,?,1)",
        (code, market, name, sector, industry, notes)
    )
    conn.commit()
    conn.close()


def remove_stock(code):
    conn = get_conn()
    conn.execute("UPDATE stock_pool SET active=0 WHERE code=?", (code,))
    conn.commit()
    conn.close()


def get_pool(active_only=True):
    conn = get_conn()
    if active_only:
        rows = conn.execute("SELECT * FROM stock_pool WHERE active=1 ORDER BY market, code").fetchall()
    else:
        rows = conn.execute("SELECT * FROM stock_pool ORDER BY market, code").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pool_by_market(market):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM stock_pool WHERE active=1 AND market=? ORDER BY code", (market,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Alert Rules CRUD ──

def add_rule(code, rule_type, params=None):
    conn = get_conn()
    conn.execute(
        "INSERT INTO alert_rules (code, rule_type, params) VALUES (?,?,?)",
        (code, rule_type, json.dumps(params or {}))
    )
    conn.commit()
    conn.close()


def remove_rule(rule_id):
    conn = get_conn()
    conn.execute("DELETE FROM alert_rules WHERE id=?", (rule_id,))
    conn.commit()
    conn.close()


def get_rules(code=None, enabled_only=True):
    conn = get_conn()
    if code:
        q = "SELECT * FROM alert_rules WHERE code=?"
        args = [code]
    else:
        q = "SELECT * FROM alert_rules"
        args = []
    if enabled_only:
        q += " AND enabled=1" if code else " WHERE enabled=1"
    rows = conn.execute(q, args).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d['params'] = json.loads(d['params'])
        result.append(d)
    return result


# ── Daily Snapshots ──

def save_snapshot(code, date, data: dict):
    conn = get_conn()
    keys = ['code', 'date'] + [k for k in data if k in (
        'open', 'high', 'low', 'close', 'volume', 'turnover',
        'ma5', 'ma10', 'ma20', 'ma60',
        'macd_dif', 'macd_dea', 'macd_hist',
        'kdj_k', 'kdj_d', 'kdj_j',
        'rsi6', 'rsi12', 'rsi24',
        'boll_upper', 'boll_mid', 'boll_lower',
        'atr14', 'volume_ratio', 'pct_change'
    )]
    vals = [code, date] + [data.get(k) for k in keys[2:]]
    placeholders = ','.join(['?'] * len(keys))
    cols = ','.join(keys)
    conn.execute(f"INSERT OR REPLACE INTO daily_snapshots ({cols}) VALUES ({placeholders})", vals)
    conn.commit()
    conn.close()


def get_latest_snapshot(code):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM daily_snapshots WHERE code=? ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# ── Fundamentals ──

def save_fundamentals(code, date, data: dict):
    conn = get_conn()
    keys = ['code', 'date'] + [k for k in data if k in (
        'pe', 'pb', 'ps', 'roe', 'revenue', 'net_income',
        'debt_ratio', 'gross_margin', 'revenue_growth',
        'earnings_growth', 'free_cash_flow', 'market_cap'
    )]
    vals = [code, date] + [data.get(k) for k in keys[2:]]
    placeholders = ','.join(['?'] * len(keys))
    cols = ','.join(keys)
    conn.execute(f"INSERT OR REPLACE INTO fundamentals ({cols}) VALUES ({placeholders})", vals)
    conn.commit()
    conn.close()


def get_latest_fundamentals(code):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM fundamentals WHERE code=? ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# ── Analysis Scores ──

def save_score(code, date, scores: dict):
    conn = get_conn()
    conn.execute("""
        INSERT OR REPLACE INTO analysis_scores
        (code, date, technical_score, fundamental_score, supply_chain_score, macro_score, composite_score, details)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        code, date,
        scores.get('technical'),
        scores.get('fundamental'),
        scores.get('supply_chain'),
        scores.get('macro'),
        scores.get('composite'),
        json.dumps(scores.get('details', {}))
    ))
    conn.commit()
    conn.close()


def get_latest_score(code):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM analysis_scores WHERE code=? ORDER BY date DESC LIMIT 1", (code,)
    ).fetchone()
    conn.close()
    result = dict(row) if row else None
    if result and result.get('details'):
        result['details'] = json.loads(result['details'])
    return result


# ── Alert History ──

def log_alert(code, alert_type, message):
    conn = get_conn()
    conn.execute(
        "INSERT INTO alert_history (code, alert_type, message) VALUES (?,?,?)",
        (code, alert_type, message)
    )
    conn.commit()
    conn.close()


def get_alert_history(code=None, limit=50):
    conn = get_conn()
    if code:
        rows = conn.execute(
            "SELECT * FROM alert_history WHERE code=? ORDER BY triggered_at DESC LIMIT ?",
            (code, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM alert_history ORDER BY triggered_at DESC LIMIT ?",
            (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Positions ──

def open_position(code, entry_date, entry_price, shares, stop_loss=None, target_price=None, notes=""):
    conn = get_conn()
    conn.execute("""
        INSERT INTO positions (code, entry_date, entry_price, shares, cost_basis, stop_loss, target_price, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (code, entry_date, entry_price, shares, entry_price * shares, stop_loss, target_price, notes))
    conn.commit()
    conn.close()


def close_position(pos_id, current_price):
    conn = get_conn()
    conn.execute("UPDATE positions SET status='closed', current_price=? WHERE id=?", (current_price, pos_id))
    conn.commit()
    conn.close()


def get_open_positions():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM positions WHERE status='open'").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Pool file sync (local YAML, not in git) ──

POOL_FILE = Path.home() / ".manbo-quant" / "pool.yaml"
TDX_DIR = Path.home() / "LastSync"


def load_pool_from_file():
    """Load stock pool from local YAML file and sync to DB.
    Falls back to TDX .blk files if YAML doesn't exist.
    """
    try:
        import yaml
    except ImportError:
        log.warning("PyYAML not installed, skipping pool file sync")
        return 0

    added = 0
    if POOL_FILE.exists():
        with open(POOL_FILE) as f:
            pool_data = yaml.safe_load(f) or {}
        for market, stocks in pool_data.items():
            for s in stocks:
                active = s.get('active', True)
                conn = get_conn()
                existing = conn.execute("SELECT code FROM stock_pool WHERE code=?", (s['code'],)).fetchone()
                if not existing:
                    conn.execute(
                        "INSERT OR REPLACE INTO stock_pool (code, market, name, sector, industry, notes, active) VALUES (?,?,?,?,?,?,?)",
                        (s['code'], market, s.get('name', ''), s.get('sector', ''),
                         s.get('industry', ''), s.get('notes', ''), int(active))
                    )
                    conn.commit()
                    added += 1
                conn.close()
    log.info(f"Pool sync: added {added} new stocks from {POOL_FILE}")
    return added


def export_pool_to_file():
    """Export current DB pool to local YAML file."""
    try:
        import yaml
    except ImportError:
        log.warning("PyYAML not installed, skipping pool export")
        return

    pool = get_pool(active_only=False)
    pool_data = {}
    for s in pool:
        mkt = s['market']
        if mkt not in pool_data:
            pool_data[mkt] = []
        pool_data[mkt].append({
            'code': s['code'],
            'name': s.get('name', ''),
            'sector': s.get('sector', ''),
            'industry': s.get('industry', ''),
            'notes': s.get('notes', ''),
            'active': bool(s.get('active', 1))
        })

    POOL_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(POOL_FILE, 'w') as f:
        yaml.dump(pool_data, f, allow_unicode=True, default_flow_style=False)
    log.info(f"Pool exported to {POOL_FILE}")


# Init on import
init_db()
