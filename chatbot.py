"""
AlphaTerminal — Groww Market Chatbot
--------------------------------------
AI-powered Indian stock market chatbot with:
  - python-dotenv  : Load API keys from .env (no more typing every session)
  - SQLite memory  : Persistent chat history across sessions
  - NSE fallback   : nsetools / jugaad-trader as yfinance backup
  - Streamlit UI   : Run with `streamlit run chatbot.py` for browser mode
  - APScheduler    : Background price/RSI alerts

Usage (terminal):
  python chatbot.py

Usage (browser UI):
  streamlit run chatbot.py -- --ui

Setup:
  cp .env.example .env   # Fill in your keys once — never type them again
"""

import os, sys, io, json, warnings, textwrap, sqlite3, argparse
warnings.filterwarnings("ignore")
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from datetime import datetime, timedelta
import numpy as np
import pandas as pd

# ─── 1. python-dotenv ─────────────────────────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv()  # Loads .env from current directory automatically
except ImportError:
    print("Tip: Run `pip install python-dotenv` to use .env file for API keys.")

# ─── Core imports ─────────────────────────────────────────────────────────────
try:
    from groq import Groq
except ImportError:
    print("Run: pip install groq"); sys.exit(1)
try:
    from growwapi import GrowwAPI
except ImportError:
    print("Run: pip install growwapi"); sys.exit(1)
try:
    import yfinance as yf
except ImportError:
    print("Run: pip install yfinance"); sys.exit(1)
try:
    import plotext as plt
except ImportError:
    print("Run: pip install plotext"); sys.exit(1)
try:
    from colorama import init, Fore, Style
    init(autoreset=True)
except ImportError:
    class Fore:
        GREEN = RED = YELLOW = CYAN = WHITE = MAGENTA = BLUE = ""
    class Style:
        BRIGHT = RESET_ALL = ""

# ─── 3. NSE fallback (nsetools) ───────────────────────────────────────────────
try:
    from nsetools import Nse
    _nse = Nse()
    NSE_AVAILABLE = True
except ImportError:
    _nse = None
    NSE_AVAILABLE = False

# ─── 5. APScheduler for background alerts ────────────────────────────────────
try:
    from apscheduler.schedulers.background import BackgroundScheduler
    SCHEDULER_AVAILABLE = True
except ImportError:
    SCHEDULER_AVAILABLE = False

DB_FILE    = os.path.join(os.path.dirname(__file__), "alphaterminal_memory.db")
CONFIG_FILE= os.path.join(os.path.dirname(__file__), ".groww_config.json")

# ═══════════════════════════════════════════════════════════════════════════════
#  2. SQLite MEMORY
# ═══════════════════════════════════════════════════════════════════════════════

def init_db():
    """Create SQLite tables for chat history and alerts."""
    con = sqlite3.connect(DB_FILE)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_history (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            session   TEXT    NOT NULL,
            role      TEXT    NOT NULL,
            content   TEXT    NOT NULL,
            ts        TEXT    DEFAULT (datetime('now','localtime'))
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS alerts (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol    TEXT    NOT NULL,
            condition TEXT    NOT NULL,   -- 'above' | 'below' | 'rsi_above' | 'rsi_below'
            value     REAL    NOT NULL,
            active    INTEGER DEFAULT 1,
            created   TEXT    DEFAULT (datetime('now','localtime'))
        )
    """)
    con.commit()
    con.close()

def save_message(session: str, role: str, content: str):
    con = sqlite3.connect(DB_FILE)
    con.execute("INSERT INTO chat_history (session,role,content) VALUES (?,?,?)",
                (session, role, content))
    con.commit()
    con.close()

def load_history(session: str, limit: int = 30) -> list:
    """Load the last N messages for a session."""
    con = sqlite3.connect(DB_FILE)
    rows = con.execute(
        "SELECT role, content FROM chat_history WHERE session=? ORDER BY id DESC LIMIT ?",
        (session, limit)
    ).fetchall()
    con.close()
    return [{"role": r, "content": c} for r, c in reversed(rows)]

def list_sessions() -> list:
    con = sqlite3.connect(DB_FILE)
    rows = con.execute(
        "SELECT session, COUNT(*) as msgs, MAX(ts) FROM chat_history GROUP BY session ORDER BY MAX(ts) DESC LIMIT 10"
    ).fetchall()
    con.close()
    return rows

# ─── Alerts DB helpers ────────────────────────────────────────────────────────

def add_alert(symbol: str, condition: str, value: float):
    con = sqlite3.connect(DB_FILE)
    con.execute("INSERT INTO alerts (symbol,condition,value) VALUES (?,?,?)",
                (symbol, condition, value))
    con.commit()
    con.close()
    return f"Alert set: {symbol} {condition} {value}"

def get_active_alerts() -> list:
    con = sqlite3.connect(DB_FILE)
    rows = con.execute(
        "SELECT id, symbol, condition, value FROM alerts WHERE active=1"
    ).fetchall()
    con.close()
    return [{"id": r[0], "symbol": r[1], "condition": r[2], "value": r[3]} for r in rows]

def deactivate_alert(alert_id: int):
    con = sqlite3.connect(DB_FILE)
    con.execute("UPDATE alerts SET active=0 WHERE id=?", (alert_id,))
    con.commit()
    con.close()

# ═══════════════════════════════════════════════════════════════════════════════
#  Groww connection
# ═══════════════════════════════════════════════════════════════════════════════

_api: GrowwAPI = None

def get_groww_api() -> GrowwAPI:
    global _api
    if _api:
        return _api
    # Try .env / environment first, then config file
    groww_key    = os.getenv("GROWW_API_KEY")
    groww_secret = os.getenv("GROWW_SECRET")
    if groww_key and groww_secret:
        try:
            token = GrowwAPI.get_access_token(api_key=groww_key, secret=groww_secret)
            _api  = GrowwAPI(token)
            return _api
        except:
            pass
    try:
        cfg   = json.load(open(CONFIG_FILE))
        token = GrowwAPI.get_access_token(api_key=cfg["api_key"], secret=cfg["secret"])
        _api  = GrowwAPI(token)
        return _api
    except:
        return None

# ═══════════════════════════════════════════════════════════════════════════════
#  Technical helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _sma(s, n): return s.rolling(n).mean()
def _ema(s, n): return s.ewm(span=n, adjust=False).mean()
def _rsi(s, n=14):
    d = s.diff()
    g = d.clip(lower=0).rolling(n).mean()
    l = (-d.clip(upper=0)).rolling(n).mean()
    return 100 - 100 / (1 + g / l.replace(0, 1e-10))

# ─── 3. NSE fallback data ─────────────────────────────────────────────────────

def _fetch_ltp_nsetools(symbol: str) -> float | None:
    """Get live LTP from nsetools (NSE official data)."""
    if not NSE_AVAILABLE:
        return None
    try:
        quote = _nse.get_quote(symbol.upper())
        if quote:
            return float(quote.get("lastPrice", "0").replace(",", ""))
    except:
        pass
    return None

def _fetch_ohlc_yf(symbol: str, days: int = 60) -> pd.DataFrame:
    """Fetch OHLC from yfinance with nsetools LTP fallback for Indian stocks."""
    tickers = [symbol, symbol + ".NS", symbol + ".BO"]
    for t in tickers:
        try:
            df = yf.download(t, period=f"{days}d", interval="1d",
                             progress=False, auto_adjust=True)
            if not df.empty:
                df.columns = [c.lower() if isinstance(c, str) else c[0].lower()
                              for c in df.columns]
                return df
        except:
            continue
    return pd.DataFrame()

def _fetch_ohlc_groww(symbol: str, exchange: str = "NSE", days: int = 60) -> pd.DataFrame:
    """Fetch OHLC from Groww API (daily candles)."""
    api = get_groww_api()
    if not api:
        return pd.DataFrame()
    try:
        end   = datetime.now()
        start = end - timedelta(days=days)
        resp  = api.get_historical_candle_data(
            trading_symbol=symbol, exchange=exchange,
            segment=GrowwAPI.SEGMENT_CASH,
            start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            interval_in_minutes=375,
        )
        candles = resp.get("candles", [])
        if not candles:
            return pd.DataFrame()
        df = pd.DataFrame(candles, columns=["ts","open","high","low","close","volume"])
        df["date"] = pd.to_datetime(df["ts"], unit="s")
        df = df.set_index("date").sort_index()
        return df[["open","high","low","close","volume"]].astype(float)
    except:
        return pd.DataFrame()

# ═══════════════════════════════════════════════════════════════════════════════
#  TOOL IMPLEMENTATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def _signal_color(signal: str) -> str:
    if signal in ("STRONG BUY", "BUY"):
        return f"{Fore.GREEN}{Style.BRIGHT}{signal}{Style.RESET_ALL}"
    elif signal in ("STRONG SELL", "SELL"):
        return f"{Fore.RED}{Style.BRIGHT}{signal}{Style.RESET_ALL}"
    return f"{Fore.YELLOW}{signal}{Style.RESET_ALL}"

def _pnl_color(pct: float) -> str:
    s = f"{'+' if pct > 0 else ''}{pct:.2f}%"
    if pct > 0:  return f"{Fore.GREEN}{Style.BRIGHT}{s}{Style.RESET_ALL}"
    if pct < 0:  return f"{Fore.RED}{Style.BRIGHT}{s}{Style.RESET_ALL}"
    return s

def _print_portfolio_table(rows: list, total_inv: float, total_cur: float, cash: float):
    header  = f"{'Symbol':<14} {'LTP':>10} {'Avg Buy':>10} {'P&L%':>9} {'RSI':>6} {'Signal':<12}"
    divider = "-" * len(header)
    print(f"\n{Fore.CYAN}{Style.BRIGHT}  PORTFOLIO{Style.RESET_ALL}")
    print(f"  {Fore.WHITE}{divider}{Style.RESET_ALL}")
    print(f"  {Style.BRIGHT}{header}{Style.RESET_ALL}")
    print(f"  {Fore.WHITE}{divider}{Style.RESET_ALL}")
    for r in rows:
        sym   = r["symbol"]
        ltp_s = f"Rs.{r['ltp']:.2f}"
        avg_s = f"Rs.{r['avg']:.2f}"
        pnl_s = _pnl_color(r["pnl_pct"])
        rsi_s = f"{r['rsi']:.1f}"
        sig_s = _signal_color(r["signal"])
        print(f"  {sym:<14} {ltp_s:>10} {avg_s:>10} {pnl_s:>9} {rsi_s:>6} {sig_s}")
    print(f"  {Fore.WHITE}{divider}{Style.RESET_ALL}")
    total_pnl = total_cur - total_inv
    total_pct = (total_pnl / total_inv * 100) if total_inv else 0
    print(f"  {'Invested':<14} {'Rs.'+f'{total_inv:,.2f}':>10}")
    print(f"  {'Current':<14} {'Rs.'+f'{total_cur:,.2f}':>10}  {_pnl_color(total_pct)}")
    print(f"  {'Cash':<14} {'Rs.'+f'{cash:,.2f}':>10}")
    print(f"  {Fore.WHITE}{divider}{Style.RESET_ALL}\n")

def tool_get_portfolio() -> dict:
    api = get_groww_api()
    if not api:
        return {"message": "Groww API not connected.", "holdings": [],
                "total_invested": 0.0, "total_current": 0.0,
                "total_pnl": 0.0, "total_pnl_pct": 0.0, "cash_available": 0.0}
    try:
        resp     = api.get_holdings_for_user()
        holdings = resp.get("holdings", [])
        if not holdings:
            try:
                cash = float(api.get_available_margin_details().get("clear_cash", 0))
            except:
                cash = 0.0
            return {"message": "No holdings found.", "holdings": [],
                    "total_invested": 0.0, "total_current": 0.0,
                    "total_pnl": 0.0, "total_pnl_pct": 0.0, "cash_available": cash}

        syms    = tuple(f"{h.get('tradable_exchanges',['NSE'])[0]}_{h.get('trading_symbol','')}" for h in holdings)
        ltp_map = {}
        if syms:
            ltp_resp = api.get_ltp(exchange_trading_symbols=syms, segment=GrowwAPI.SEGMENT_CASH)
            ltp_map  = {k: float(v) for k, v in ltp_resp.items()}

        cash      = float(api.get_available_margin_details().get("clear_cash", 0))
        result    = []
        table_rows= []
        total_inv = total_cur = 0

        for h in holdings:
            sym  = h.get("trading_symbol", "")
            exch = h.get("tradable_exchanges", ["NSE"])[0]
            avg  = float(h.get("average_price", 0))
            qty  = float(h.get("quantity", 0))
            ltp  = ltp_map.get(f"{exch}_{sym}", 0)

            # NSE fallback if LTP is zero
            if ltp == 0 and NSE_AVAILABLE:
                ltp = _fetch_ltp_nsetools(sym) or 0

            inv = avg * qty; cur = ltp * qty
            pnl = cur - inv; pct = (pnl / inv * 100) if inv else 0
            total_inv += inv; total_cur += cur

            rsi_val = 50.0; signal = "HOLD"
            try:
                df = _fetch_ohlc_groww(sym, exch, days=30)
                if df.empty: df = _fetch_ohlc_yf(sym, days=30)
                if not df.empty and len(df) >= 15:
                    close   = df["close"]
                    rsi_val = float(_rsi(close).iloc[-1])
                    s20     = float(_sma(close, min(20, len(close))).iloc[-1])
                    macd_v  = float(_ema(close, 12).iloc[-1] - _ema(close, 26).iloc[-1])
                    score   = 0
                    if ltp > s20:      score += 1
                    else:              score -= 1
                    if rsi_val < 35:   score += 2
                    elif rsi_val > 65: score -= 2
                    if macd_v > 0:     score += 1
                    else:              score -= 1
                    if score >= 2:     signal = "BUY"
                    elif score <= -2:  signal = "SELL"
            except:
                pass

            result.append({"symbol": sym, "exchange": exch, "quantity": qty,
                           "avg_price": round(avg, 2), "ltp": round(ltp, 2),
                           "invested": round(inv, 2), "current_value": round(cur, 2),
                           "pnl": round(pnl, 2), "pnl_pct": round(pct, 2),
                           "rsi": round(rsi_val, 1), "signal": signal})
            table_rows.append({"symbol": sym, "ltp": ltp, "avg": avg,
                                "pnl_pct": pct, "rsi": rsi_val, "signal": signal})

        _print_portfolio_table(table_rows, total_inv, total_cur, cash)
        return {"holdings": result,
                "total_invested": round(total_inv, 2),
                "total_current": round(total_cur, 2),
                "total_pnl": round(total_cur - total_inv, 2),
                "total_pnl_pct": round((total_cur - total_inv) / total_inv * 100 if total_inv else 0, 2),
                "cash_available": cash}
    except Exception as e:
        return {"message": f"Could not fetch portfolio: {e}", "holdings": [],
                "total_invested": 0.0, "total_current": 0.0,
                "total_pnl": 0.0, "total_pnl_pct": 0.0, "cash_available": 0.0}


def tool_analyse_stock(symbol: str, days: int = 60) -> dict:
    df     = _fetch_ohlc_groww(symbol, days=days)
    source = "Groww"
    if df.empty:
        df     = _fetch_ohlc_yf(symbol, days=days)
        source = "yfinance"
    if df.empty:
        # Last resort: nsetools LTP only
        ltp = _fetch_ltp_nsetools(symbol)
        if ltp:
            return {"symbol": symbol, "source": "nsetools", "ltp": ltp,
                    "message": "Only live LTP available — historical data not found."}
        return {"message": f"No data found for {symbol}"}

    close = df["close"]
    ltp   = close.iloc[-1]
    prev  = close.iloc[-2] if len(close) > 1 else ltp
    chg   = ltp - prev; pct = chg / prev * 100
    s20   = _sma(close, 20).iloc[-1]
    s50   = _sma(close, 50).iloc[-1] if len(close) >= 50 else None
    s200  = _sma(close, 200).iloc[-1] if len(close) >= 200 else None
    r14   = _rsi(close).iloc[-1]
    macd  = _ema(close, 12).iloc[-1] - _ema(close, 26).iloc[-1]
    sup   = df["low"].rolling(20).min().iloc[-1]
    res   = df["high"].rolling(20).max().iloc[-1]
    high52= df["high"].tail(252).max() if len(df) >= 60 else df["high"].max()
    low52 = df["low"].tail(252).min()  if len(df) >= 60 else df["low"].min()

    score = 0; signals = []
    if ltp > s20:         score += 1; signals.append("Above SMA20 (bullish)")
    else:                 score -= 1; signals.append("Below SMA20 (bearish)")
    if s50 and ltp > s50: score += 1; signals.append("Above SMA50 (bullish)")
    elif s50:             score -= 1; signals.append("Below SMA50 (bearish)")
    if r14 < 30:          score += 2; signals.append(f"RSI={r14:.1f} Oversold — buy signal")
    elif r14 > 70:        score -= 2; signals.append(f"RSI={r14:.1f} Overbought — sell signal")
    if macd > 0:          score += 1; signals.append("MACD positive (bullish)")
    else:                 score -= 1; signals.append("MACD negative (bearish)")

    overall = ("STRONG BUY" if score >= 3 else "BUY" if score >= 1 else
               "HOLD" if score >= -1 else "SELL" if score >= -3 else "STRONG SELL")

    return {"symbol": symbol, "source": source,
            "ltp": round(ltp, 2), "change": round(chg, 2), "change_pct": round(pct, 2),
            "sma20": round(s20, 2), "sma50": round(s50, 2) if s50 else None,
            "sma200": round(s200, 2) if s200 else None,
            "rsi": round(r14, 2), "macd": round(macd, 4),
            "support": round(sup, 2), "resistance": round(res, 2),
            "52w_high": round(high52, 2), "52w_low": round(low52, 2),
            "score": score, "signal": overall, "reasons": signals,
            "days_of_data": len(df)}


def tool_get_ltp(symbols: list) -> dict:
    api    = get_groww_api()
    result = {}
    if api:
        try:
            syms     = tuple(f"NSE_{s.upper()}" for s in symbols)
            ltp_resp = api.get_ltp(exchange_trading_symbols=syms, segment=GrowwAPI.SEGMENT_CASH)
            for k, v in ltp_resp.items():
                result[k.replace("NSE_", "")] = float(v)
            if result:
                return result
        except:
            pass
    # nsetools fallback
    for sym in symbols:
        ltp = _fetch_ltp_nsetools(sym)
        if ltp:
            result[sym.upper()] = ltp
            continue
        q = _fetch_ohlc_yf(sym, days=5)
        if not q.empty:
            result[sym.upper()] = round(q["close"].iloc[-1], 2)
    return result


def tool_get_market_overview() -> dict:
    indices = {"Nifty50": "^NSEI", "BankNifty": "^NSEBANK", "Sensex": "^BSESN",
               "SP500": "^GSPC", "Nasdaq": "^IXIC", "DowJones": "^DJI",
               "VIX": "^VIX", "Nikkei": "^N225", "HangSeng": "^HSI",
               "FTSE": "^FTSE", "DAX": "^GDAXI"}
    commod  = {"CrudeOil": "CL=F", "Gold": "GC=F", "Silver": "SI=F"}
    currencies = {"USDINR": "USDINR=X", "DollarIndex": "DX-Y.NYB"}
    result  = {}
    for grp, items in [("indices", indices), ("commodities", commod), ("currencies", currencies)]:
        result[grp] = {}
        for name, ticker in items.items():
            try:
                h = yf.Ticker(ticker).history(period="5d", interval="1d")
                if h.empty: continue
                last = h["Close"].iloc[-1]; prev = h["Close"].iloc[-2] if len(h) >= 2 else last
                pct  = (last - prev) / prev * 100
                result[grp][name] = {"price": round(last, 2), "change_pct": round(pct, 2)}
            except:
                continue
    return result


def tool_show_chart(symbol: str, days: int = 30) -> str:
    df = _fetch_ohlc_groww(symbol, days=days)
    if df.empty: df = _fetch_ohlc_yf(symbol, days=days)
    if df.empty: return f"No chart data found for {symbol}"

    close = df["close"].tolist()
    s20   = _sma(df["close"], min(20, len(close))).tolist()

    plt.clear_figure()
    plt.plot_size(80, 20)
    plt.theme("dark")
    plt.title(f"{symbol} — Last {days} Days")
    plt.plot(close, label="Price", color="cyan")
    if len([x for x in s20 if not np.isnan(x)]) > 5:
        plt.plot(s20, label="SMA20", color="yellow")
    plt.xlabel("Days"); plt.ylabel("Price")
    plt.show()

    ltp = close[-1]; high = max(close); low = min(close)
    chg = ((ltp - close[0]) / close[0] * 100) if close[0] else 0
    return f"Chart shown. {symbol}: Current={ltp:.2f}, High={high:.2f}, Low={low:.2f}, {days}d change={chg:+.1f}%"


def tool_predict_opening() -> dict:
    def qpct(ticker):
        try:
            h = yf.Ticker(ticker).history(period="5d", interval="1d")
            if len(h) < 2: return 0
            return ((h["Close"].iloc[-1] - h["Close"].iloc[-2]) / h["Close"].iloc[-2]) * 100
        except:
            return 0

    sp500 = qpct("^GSPC"); nasdaq = qpct("^IXIC"); vix = qpct("^VIX")
    nikkei= qpct("^N225"); hangseng = qpct("^HSI")
    crude = qpct("CL=F"); gold = qpct("GC=F"); usdinr = qpct("USDINR=X")

    df_nifty  = _fetch_ohlc_yf("^NSEI", days=60)
    nifty_ltp = nifty_rsi = nifty_s20 = None
    if not df_nifty.empty:
        nifty_ltp = df_nifty["close"].iloc[-1]
        nifty_rsi = _rsi(df_nifty["close"]).iloc[-1]
        nifty_s20 = _sma(df_nifty["close"], 20).iloc[-1]

    score = 0; signals = []
    us_avg = (sp500 + nasdaq) / 2
    if us_avg > 0.5:    score += 2; signals.append(f"US markets up {us_avg:+.2f}% — bullish")
    elif us_avg > 0:    score += 1; signals.append(f"US markets slightly up {us_avg:+.2f}%")
    elif us_avg < -0.5: score -= 2; signals.append(f"US markets down {us_avg:+.2f}% — bearish")
    else:               score -= 1; signals.append(f"US markets slightly down {us_avg:+.2f}%")

    asian_avg = (nikkei + hangseng) / 2
    if asian_avg > 0.3:  score += 1; signals.append(f"Asian markets positive {asian_avg:+.2f}%")
    elif asian_avg < -0.3:score -= 1; signals.append(f"Asian markets negative {asian_avg:+.2f}%")

    if vix > 5:   score -= 2; signals.append(f"VIX surged +{vix:.1f}% — high fear")
    elif vix < -3:score += 1; signals.append(f"VIX fell {vix:.1f}% — fear easing")
    if crude < -2:score += 1; signals.append(f"Crude down {crude:.1f}% — positive for India")
    elif crude > 2:score-= 1; signals.append(f"Crude up {crude:.1f}% — negative for India")
    if gold > 1:  score -= 1; signals.append(f"Gold up {gold:.1f}% — risk-off")
    elif gold < -1:score+= 1; signals.append(f"Gold down {gold:.1f}% — risk-on")
    if usdinr > 0.3:  score -= 1; signals.append(f"INR weakening — FII selling risk")
    elif usdinr < -0.3:score+= 1; signals.append(f"INR strengthening — FII inflow likely")

    if nifty_rsi and nifty_rsi < 35: score += 2; signals.append(f"Nifty RSI={nifty_rsi:.1f} oversold")
    elif nifty_rsi and nifty_rsi > 70:score-= 1; signals.append(f"Nifty RSI={nifty_rsi:.1f} overbought")
    if nifty_ltp and nifty_s20:
        if nifty_ltp > nifty_s20: score += 1; signals.append("Nifty above SMA20 — bullish")
        else:                     score -= 1; signals.append("Nifty below SMA20 — bearish")

    if score >= 5:    pred = "STRONG GAP UP (>1%)";  gap = "+0.8% to +1.5%"
    elif score >= 2:  pred = "GAP UP / POSITIVE";    gap = "+0.3% to +0.8%"
    elif score >= 0:  pred = "FLAT / SLIGHTLY UP";   gap = "-0.2% to +0.3%"
    elif score >= -3: pred = "GAP DOWN / NEGATIVE";  gap = "-0.3% to -0.8%"
    else:             pred = "STRONG GAP DOWN (>1%)";gap = "-0.8% to -1.5%"

    nifty_open_range = None
    if nifty_ltp:
        lo = float(gap.split("%")[0].replace("+","").strip())
        hi = float(gap.split("to")[1].replace("%","").replace("+","").strip())
        nifty_open_range = {"low": round(nifty_ltp*(1+lo/100), 0),
                            "high": round(nifty_ltp*(1+hi/100), 0)}

    return {"prediction": pred, "estimated_gap": gap, "score": score, "signals": signals,
            "nifty_ltp": round(nifty_ltp, 2) if nifty_ltp else None,
            "nifty_rsi": round(nifty_rsi, 2) if nifty_rsi else None,
            "nifty_open_range": nifty_open_range,
            "global_cues": {"sp500_pct": round(sp500,2), "nasdaq_pct": round(nasdaq,2),
                            "vix_pct": round(vix,2), "crude_pct": round(crude,2),
                            "gold_pct": round(gold,2), "usdinr_pct": round(usdinr,2)}}


def tool_get_sector_analysis() -> dict:
    sectors = {"IT": "^CNXIT", "Pharma": "^CNXPHARMA", "Auto": "^CNXAUTO",
               "FMCG": "^CNXFMCG", "Metal": "^CNXMETAL", "Realty": "^CNXREALTY",
               "Energy": "^CNXENERGY", "PSU Bank": "^CNXPSUBANK",
               "FinServ": "^CNXFIN", "Media": "^CNXMEDIA"}
    result = {}
    for name, ticker in sectors.items():
        try:
            h = yf.Ticker(ticker).history(period="5d", interval="1d")
            if len(h) < 2: continue
            last = h["Close"].iloc[-1]; prev = h["Close"].iloc[-2]
            pct  = (last - prev) / prev * 100
            result[name] = {"price": round(last,2), "change_pct": round(pct,2)}
        except:
            continue
    if result:
        result["_best_sector"]  = max(result, key=lambda x: result[x]["change_pct"])
        result["_worst_sector"] = min(result, key=lambda x: result[x]["change_pct"])
    return result


def tool_set_alert(symbol: str, condition: str, value: float) -> str:
    """Set a background price/RSI alert."""
    return add_alert(symbol.upper(), condition, value)


def tool_list_alerts() -> list:
    return get_active_alerts()


# ═══════════════════════════════════════════════════════════════════════════════
#  5. APSCHEDULER — Background Alert Checker
# ═══════════════════════════════════════════════════════════════════════════════

def _check_alerts():
    """Called every 5 minutes by APScheduler to fire triggered alerts."""
    alerts = get_active_alerts()
    if not alerts:
        return
    symbols = list({a["symbol"] for a in alerts})
    prices  = tool_get_ltp(symbols)
    for a in alerts:
        sym = a["symbol"]; val = a["value"]; cond = a["condition"]
        ltp = prices.get(sym)
        if ltp is None:
            continue
        triggered = False
        if cond == "above"     and ltp >= val: triggered = True
        elif cond == "below"   and ltp <= val: triggered = True
        elif cond in ("rsi_above", "rsi_below"):
            try:
                df  = _fetch_ohlc_yf(sym, days=30)
                rsi = float(_rsi(df["close"]).iloc[-1]) if not df.empty else None
                if rsi and cond == "rsi_above" and rsi >= val: triggered = True
                if rsi and cond == "rsi_below" and rsi <= val: triggered = True
            except:
                pass
        if triggered:
            deactivate_alert(a["id"])
            print(f"\n{Fore.RED}{Style.BRIGHT}🔔 ALERT TRIGGERED: {sym} {cond} {val} "
                  f"(current LTP: {ltp}){Style.RESET_ALL}\n")

def start_scheduler():
    if not SCHEDULER_AVAILABLE:
        print(f"{Fore.YELLOW}APScheduler not installed. Run: pip install apscheduler{Style.RESET_ALL}")
        return None
    scheduler = BackgroundScheduler()
    scheduler.add_job(_check_alerts, "interval", minutes=5, id="alert_checker")
    scheduler.start()
    return scheduler


# ═══════════════════════════════════════════════════════════════════════════════
#  TOOL MAP & GROQ TOOL DEFINITIONS
# ═══════════════════════════════════════════════════════════════════════════════

TOOL_MAP = {
    "get_portfolio":       lambda inp: tool_get_portfolio(),
    "analyse_stock":       lambda inp: tool_analyse_stock(inp["symbol"], inp.get("days", 60)),
    "get_ltp":             lambda inp: tool_get_ltp(inp["symbols"]),
    "get_market_overview": lambda inp: tool_get_market_overview(),
    "show_chart":          lambda inp: tool_show_chart(inp["symbol"], inp.get("days", 30)),
    "predict_opening":     lambda inp: tool_predict_opening(),
    "get_sector_analysis": lambda inp: tool_get_sector_analysis(),
    "set_alert":           lambda inp: tool_set_alert(inp["symbol"], inp["condition"], inp["value"]),
    "list_alerts":         lambda inp: tool_list_alerts(),
}

GROQ_TOOLS = [
    {"type": "function", "function": {
        "name": "get_portfolio",
        "description": "Get user's Groww portfolio: holdings, live LTP, P&L, cash.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "analyse_stock",
        "description": "Full technical analysis for any NSE/BSE stock. Returns RSI, MACD, SMA, signal.",
        "parameters": {"type": "object",
                       "properties": {"symbol": {"type": "string"}, "days": {"type": "integer"}},
                       "required": ["symbol"]}}},
    {"type": "function", "function": {
        "name": "get_ltp",
        "description": "Get live last traded price for one or more NSE symbols.",
        "parameters": {"type": "object",
                       "properties": {"symbols": {"type": "array", "items": {"type": "string"}}},
                       "required": ["symbols"]}}},
    {"type": "function", "function": {
        "name": "get_market_overview",
        "description": "Global market snapshot: indices, commodities, currencies.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "show_chart",
        "description": "Draw ASCII price chart for a stock in the terminal.",
        "parameters": {"type": "object",
                       "properties": {"symbol": {"type": "string"}, "days": {"type": "integer"}},
                       "required": ["symbol"]}}},
    {"type": "function", "function": {
        "name": "predict_opening",
        "description": "NSE pre-market gap prediction based on global cues and Nifty technicals.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_sector_analysis",
        "description": "NSE sector-wise performance ranking.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "set_alert",
        "description": "Set a background price or RSI alert for a symbol. Conditions: above, below, rsi_above, rsi_below.",
        "parameters": {"type": "object",
                       "properties": {"symbol": {"type": "string"},
                                      "condition": {"type": "string",
                                                    "enum": ["above","below","rsi_above","rsi_below"]},
                                      "value": {"type": "number"}},
                       "required": ["symbol","condition","value"]}}},
    {"type": "function", "function": {
        "name": "list_alerts",
        "description": "List all active price/RSI alerts.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]

SYSTEM_PROMPT = """You are AlphaTerminal — a smart Indian stock market AI assistant with live access to:
- The user's Groww portfolio (holdings, P&L, margin)
- Live NSE/BSE stock prices and technical analysis
- Global market data (US, Asia, Europe, commodities, currencies)
- Pre-market opening predictions
- ASCII price charts
- Background price/RSI alerts (set_alert, list_alerts)

You have deep knowledge of Indian markets (NSE, BSE), technical analysis (RSI, MACD, SMA),
fundamentals, commodity ETFs, and market microstructure.

Guidelines:
- Always use live data tools before giving price/analysis answers
- Be concise but complete. Use bullet points for lists.
- Give actionable suggestions with stop loss and targets when asked
- Always add a brief risk disclaimer for buy/sell advice
- Prices are in INR unless stated otherwise
- Today's date: """ + datetime.now().strftime("%d %B %Y, %A") + \
"\n\nNEVER make up prices. Always call the appropriate tool for data."


# ═══════════════════════════════════════════════════════════════════════════════
#  CHAT LOOP (Terminal)
# ═══════════════════════════════════════════════════════════════════════════════

def run_tool(tool_name: str, tool_input: dict) -> str:
    fn = TOOL_MAP.get(tool_name)
    if not fn:
        return json.dumps({"message": f"Unknown tool: {tool_name}"})
    print(f"  {Fore.YELLOW}[{tool_name}...]{Style.RESET_ALL}", flush=True)
    try:
        return json.dumps(fn(tool_input), default=str)
    except Exception as e:
        return json.dumps({"message": str(e)})


def chat(client: Groq, session: str):
    # Load past history from SQLite
    past    = load_history(session)
    history = [{"role": "system", "content": SYSTEM_PROMPT}] + past

    user_name = "User"; user_email = ""
    api = get_groww_api()
    if api:
        try:
            profile    = api.get_user_profile()
            user_name  = profile.get("clientName", profile.get("name", "User"))
            user_email = profile.get("email", profile.get("emailId", ""))
            history[0]["content"] += f"\n\nUser: {user_name} ({user_email})"
        except:
            pass

    print(f"\n{Fore.CYAN}{Style.BRIGHT}{'='*64}")
    print(f"   AlphaTerminal  |  Session: {session[:16]}")
    print(f"   {datetime.now().strftime('%d %b %Y  %H:%M IST')}")
    print(f"{'='*64}{Style.RESET_ALL}")
    if past:
        print(f"{Fore.YELLOW}  Loaded {len(past)} messages from memory.{Style.RESET_ALL}")
    print(f"\n{Fore.WHITE}Hello {user_name}! Ask me anything about the market or your portfolio.")
    print(f"  {Fore.YELLOW}> Set alert RELIANCE above 1500")
    print(f"  {Fore.YELLOW}> What are my active alerts?")
    print(f"  {Fore.YELLOW}> What did I ask you yesterday?  (memory)")
    print(f"\n{Fore.WHITE}Type {Fore.RED}exit{Fore.WHITE} to quit.{Style.RESET_ALL}\n")

    while True:
        try:
            user_input = input(f"{Fore.GREEN}You: {Style.RESET_ALL}").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{Fore.CYAN}Goodbye!{Style.RESET_ALL}"); break

        if not user_input: continue
        if user_input.lower() in ("exit", "quit", "bye"):
            print(f"{Fore.CYAN}Goodbye!{Style.RESET_ALL}"); break

        save_message(session, "user", user_input)
        history.append({"role": "user", "content": user_input})

        while True:
            try:
                response = client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=history,
                    tools=GROQ_TOOLS,
                    tool_choice="auto",
                    max_tokens=4096,
                    temperature=0.2,
                )
            except Exception as e:
                print(f"{Fore.RED}API error: {e}{Style.RESET_ALL}"); break

            msg = response.choices[0].message
            if msg.content:
                print(f"\n{Fore.CYAN}Bot:{Style.RESET_ALL} ", end="")
                print(textwrap.fill(msg.content, width=72, subsequent_indent="     "))

            if not msg.tool_calls:
                reply = msg.content or ""
                save_message(session, "assistant", reply)
                history.append({"role": "assistant", "content": reply})
                break

            history.append(msg)
            for tc in msg.tool_calls:
                args   = json.loads(tc.function.arguments) if tc.function.arguments else {}
                result = run_tool(tc.function.name, args)
                history.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        print()


# ═══════════════════════════════════════════════════════════════════════════════
#  4. STREAMLIT UI
# ═══════════════════════════════════════════════════════════════════════════════

def run_streamlit():
    try:
        import streamlit as st
    except ImportError:
        print("Run: pip install streamlit"); sys.exit(1)

    st.set_page_config(page_title="AlphaTerminal", page_icon="📈", layout="wide")
    st.title("📈 AlphaTerminal — Indian Market AI")
    st.caption("Powered by Groq · Groww · NSE Live Data")

    # Session state
    if "session_id" not in st.session_state:
        st.session_state.session_id = datetime.now().strftime("st_%Y%m%d_%H%M%S")
    if "messages" not in st.session_state:
        past = load_history(st.session_state.session_id)
        st.session_state.messages = past

    groq_key = os.getenv("GROQ_API_KEY") or st.sidebar.text_input("Groq API Key", type="password")
    if not groq_key:
        st.warning("Enter your Groq API key in the sidebar to start."); st.stop()

    client = Groq(api_key=groq_key)

    # Sidebar: alerts
    with st.sidebar:
        st.subheader("🔔 Set Alert")
        a_sym  = st.text_input("Symbol", placeholder="RELIANCE")
        a_cond = st.selectbox("Condition", ["above", "below", "rsi_above", "rsi_below"])
        a_val  = st.number_input("Value", min_value=0.0, step=0.5)
        if st.button("Add Alert") and a_sym:
            msg = add_alert(a_sym.upper(), a_cond, a_val)
            st.success(msg)
        st.subheader("Active Alerts")
        for a in get_active_alerts():
            st.write(f"**{a['symbol']}** {a['condition']} {a['value']}")

    # Chat display
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    if prompt := st.chat_input("Ask about your portfolio, any stock, or the market..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        save_message(st.session_state.session_id, "user", prompt)
        with st.chat_message("user"):
            st.markdown(prompt)

        history = [{"role": "system", "content": SYSTEM_PROMPT}] + st.session_state.messages

        with st.chat_message("assistant"):
            placeholder = st.empty()
            full_reply  = ""

            while True:
                response = client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=history,
                    tools=GROQ_TOOLS,
                    tool_choice="auto",
                    max_tokens=4096,
                    temperature=0.2,
                )
                msg = response.choices[0].message
                if msg.content:
                    full_reply += msg.content
                    placeholder.markdown(full_reply)

                if not msg.tool_calls:
                    break

                history.append(msg)
                for tc in msg.tool_calls:
                    args   = json.loads(tc.function.arguments) if tc.function.arguments else {}
                    fn     = TOOL_MAP.get(tc.function.name)
                    result = json.dumps(fn(args), default=str) if fn else "{}"
                    history.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        st.session_state.messages.append({"role": "assistant", "content": full_reply})
        save_message(st.session_state.session_id, "assistant", full_reply)


# ═══════════════════════════════════════════════════════════════════════════════
#  STARTUP
# ═══════════════════════════════════════════════════════════════════════════════

def show_disclaimer():
    print(f"""
{Fore.CYAN}{Style.BRIGHT}{'='*64}
  IMPORTANT — PLEASE READ BEFORE CONTINUING
{'='*64}{Style.RESET_ALL}
  1. Educational & informational purposes ONLY.
  2. NOT financial advice or a buy/sell recommendation.
  3. Always consult a SEBI-registered advisor.
  4. Developers are NOT liable for any losses.
{Fore.RED}{Style.BRIGHT}  SECURITY: NEVER type API keys in the chat window.{Style.RESET_ALL}
{Fore.CYAN}{'='*64}{Style.RESET_ALL}""")
    confirm = input(f"{Style.BRIGHT}Type  I AGREE  to continue: {Style.RESET_ALL}").strip()
    if confirm.upper() != "I AGREE":
        print(f"{Fore.RED}You must agree to continue. Exiting.{Style.RESET_ALL}"); sys.exit(0)


def main():
    init_db()

    # Detect if launched by streamlit
    if "streamlit" in sys.modules or any("streamlit" in a for a in sys.argv):
        run_streamlit()
        return

    print(f"""
{Fore.CYAN}{Style.BRIGHT}{'='*64}
       AlphaTerminal — Indian Market AI
       Powered by Groq + Groww + Live Market Data
       {datetime.now().strftime('%d %B %Y')}
{'='*64}{Style.RESET_ALL}""")

    show_disclaimer()

    # Keys from .env / environment (no typing needed if set)
    groq_key     = os.getenv("GROQ_API_KEY")
    groww_key    = os.getenv("GROWW_API_KEY")
    groww_secret = os.getenv("GROWW_SECRET")

    if groq_key:
        print(f"{Fore.GREEN}✓ Groq API key loaded from .env{Style.RESET_ALL}")
    else:
        groq_key = input("  Enter Groq API Key: ").strip()
        if not groq_key:
            print(f"{Fore.RED}No Groq key. Exiting.{Style.RESET_ALL}"); sys.exit(1)

    if groww_key and groww_secret:
        print(f"{Fore.GREEN}✓ Groww credentials loaded from .env{Style.RESET_ALL}")
    else:
        print(f"\n{Fore.YELLOW}Groww token (https://groww.in/trade-api/api-keys):{Style.RESET_ALL}")
        groww_key    = input("  Enter Groww JWT token (or press Enter to skip): ").strip()
        groww_secret = input("  Enter Groww secret (or press Enter to skip): ").strip() if groww_key else ""

    global _api
    if groww_key and groww_secret:
        try:
            print(f"\n{Fore.YELLOW}Connecting to Groww...{Style.RESET_ALL}", end=" ", flush=True)
            token = GrowwAPI.get_access_token(api_key=groww_key, secret=groww_secret)
            _api  = GrowwAPI(token)
            print(f"{Fore.GREEN}Connected!{Style.RESET_ALL}")
        except Exception as e:
            print(f"{Fore.RED}Failed: {e} — continuing with market data only.{Style.RESET_ALL}")
    else:
        print(f"{Fore.YELLOW}Groww skipped — portfolio features unavailable.{Style.RESET_ALL}")

    # Session: resume or new
    sessions = list_sessions()
    session  = datetime.now().strftime("cli_%Y%m%d_%H%M%S")
    if sessions:
        print(f"\n{Fore.CYAN}Recent sessions:{Style.RESET_ALL}")
        for i, (sid, count, ts) in enumerate(sessions[:5], 1):
            print(f"  {i}. {sid}  ({count} msgs, last: {ts})")
        choice = input("Resume a session? Enter number or press Enter for new: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(sessions[:5]):
            session = sessions[int(choice)-1][0]
            print(f"{Fore.GREEN}Resuming session: {session}{Style.RESET_ALL}")

    # Start background alert scheduler
    scheduler = start_scheduler()
    if scheduler:
        print(f"{Fore.GREEN}✓ Background alert checker running (every 5 min){Style.RESET_ALL}")

    client = Groq(api_key=groq_key)
    try:
        chat(client, session)
    finally:
        if scheduler:
            scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
