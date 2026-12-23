#!/usr/bin/env python3
"""US Stock Hot Quant Paper — $5,000 forward paper simulation. Pure simulation.

Design references (architecture ideas only, no code copied; checked 2026-12-23):
- Recent hot: HKUDS/Vibe-Trading (agent toolkit, ~42.9k stars, fastest gainer
  that week), ZhuLinsen/daily_stock_analysis (~78.5k stars, daily AI report),
  TauricResearch/TradingAgents (~127k stars, multi-agent bull/bear debate +
  risk manager). This repo borrows the *shape*: analyst votes -> bull/bear
  debate score -> risk manager caps -> daily report. Deterministic rules
  instead of an LLM, so it runs free on GitHub Actions with no API key.
- Classic engines: mementum/backtrader (~24.0k stars), QuantConnect/Lean
  (~23.1k), quantopian/zipline (~20.3k): event-driven feed/strategy/broker/
  analyzer separation, mirrored here in miniature.

One account, $5,000 start. Long/short US stocks+ETFs, gross cap 95%,
single-name cap 25%, shorts only for the weakest names in a bearish regime,
1%/yr borrow proxy, 7bps costs, 3% rebalance band, signals from completed
daily closes (no lookahead). No broker, no real orders, no API key.
Live shorting gate remains IBKR margin equity >= $2,000 + explicit user
authorization; this repo never trades live.
State: state.json | Ledger: ledger.csv | Trades: trades.csv | Report: reports/latest.md
"""
from __future__ import annotations
import csv, json, math, os, sys, urllib.parse, urllib.request
from datetime import datetime, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
INITIAL = 5000.0
SYMBOLS = ["SPY", "QQQ", "NVDA", "MSFT", "AAPL", "AMZN", "META", "GOOGL", "AVGO", "COST"]
FEE_BPS = 7.0
REBALANCE_BAND = 0.03
MAX_WEIGHT = 0.25
BORROW_RATE = 0.01

# ---------- indicators (completed closes only) ----------
def sma(xs, n):
    xs = xs[-n:]; return sum(xs) / len(xs) if xs else 0.0
def ret(xs, n):
    return xs[-1] / xs[-n - 1] - 1 if len(xs) > n and xs[-n - 1] else 0.0
def stdev(xs):
    if len(xs) < 2: return 0.0
    m = sum(xs) / len(xs); return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))
def daily_rets(xs, n=20):
    xs = xs[-(n + 1):]; return [xs[i] / xs[i - 1] - 1 for i in range(1, len(xs)) if xs[i - 1]]
def rsi(xs, n=14):
    if len(xs) <= n: return 50.0
    gains = losses = 0.0
    for i in range(len(xs) - n, len(xs)):
        d = xs[i] - xs[i - 1]; gains += max(d, 0); losses += max(-d, 0)
    if losses == 0: return 100.0
    rs = (gains / n) / (losses / n); return 100 - 100 / (1 + rs)
def clamp(x, lo=-1.0, hi=1.0): return max(lo, min(hi, x))

# ---------- analysts: each votes -1 (bear) .. +1 (bull) ----------
def analyst_votes(closes, spy_closes):
    trend = clamp((closes[-1] / sma(closes, 50) - 1) * 8)
    momentum = clamp(ret(closes, 20) * 6)
    # value/mean-reversion proxy: oversold scores bullish, overbought bearish
    value = clamp((50 - rsi(closes)) / 35)
    vol = stdev(daily_rets(closes, 20)) * math.sqrt(252)
    risk = clamp(0.6 - vol)  # calmer names preferred
    regime = clamp((spy_closes[-1] / sma(spy_closes, 50) - 1) * 8)
    return {"trend": trend, "momentum": momentum, "value": value,
            "risk": risk, "regime": regime, "vol": vol}

WEIGHTS = {"trend": 0.30, "momentum": 0.25, "value": 0.15, "risk": 0.10, "regime": 0.20}
def debate_score(votes):
    """Bull/bear debate: weighted vote; disagreement shrinks conviction."""
    raw = sum(WEIGHTS[k] * votes[k] for k in WEIGHTS)
    spread = stdev([votes[k] for k in WEIGHTS])
    return raw * max(0.4, 1 - spread * 0.5)

# ---------- risk manager ----------
def target_weights(hist):
    spy = hist["SPY"]
    regime = spy[-1] / sma(spy, 50) - 1
    scores = {s: debate_score(analyst_votes(hist[s], spy)) for s in SYMBOLS}
    # gross cap scales down when market vol is high
    mkt_vol = stdev(daily_rets(spy, 20)) * math.sqrt(252)
    gross = 0.95 if mkt_vol < 0.20 else (0.70 if mkt_vol < 0.30 else 0.45)
    w = {s: 0.0 for s in SYMBOLS}
    longs = sorted([s for s in SYMBOLS if scores[s] > 0.05],
                   key=lambda s: scores[s], reverse=True)[:6]
    if longs:
        tot = sum(scores[s] for s in longs)
        for s in longs:
            w[s] = min(MAX_WEIGHT, gross * 0.85 * scores[s] / tot)
    # shorts: weakest 2, only in a bearish regime, capped at 15% gross total
    if regime < 0:
        shorts = sorted([s for s in SYMBOLS if scores[s] < -0.05],
                        key=lambda s: scores[s])[:2]
        for s in shorts:
            w[s] = -min(0.10, gross * 0.15 / max(len(shorts), 1))
    return w, scores

# ---------- broker (paper) ----------
def equity(acct, prices):
    return acct["cash"] + sum(acct["positions"].get(s, 0) * prices[s] for s in prices)
def accrue_borrow(acct, prices, now):
    last = acct.get("last_borrow_ts")
    acct["last_borrow_ts"] = now.isoformat(timespec="seconds")
    if not last: return 0.0
    days = max(0.0, (now - datetime.fromisoformat(last)).total_seconds() / 86400)
    short_notional = sum(-q * prices[s] for s, q in acct["positions"].items() if q < 0)
    cost = short_notional * BORROW_RATE * days / 365
    acct["cash"] -= cost; return cost
def rebalance(acct, prices, targets, when):
    eq = equity(acct, prices); trades = []
    for s, price in prices.items():
        cur = acct["positions"].get(s, 0) * price / eq if eq else 0
        if abs(targets.get(s, 0) - cur) < REBALANCE_BAND: continue
        delta = targets.get(s, 0) * eq - acct["positions"].get(s, 0) * price
        fee = abs(delta) * FEE_BPS / 10000
        acct["cash"] -= delta + fee
        acct["positions"][s] = acct["positions"].get(s, 0) + delta / price
        if abs(acct["positions"][s]) < 1e-10: acct["positions"].pop(s, None)
        trades.append([when, "hot-quant-5000", s, round(delta / price, 8), price,
                       round(delta, 2), round(fee, 4)])
    return trades

# ---------- data feed ----------
def fetch(symbol):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range=2y&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    d = json.load(urllib.request.urlopen(req, timeout=25))["chart"]["result"][0]
    closes = [float(c) for c in d["indicators"]["quote"][0]["close"] if c]
    price = float(d["meta"].get("regularMarketPrice") or closes[-1])
    if len(closes) < 60: raise RuntimeError(f"{symbol}: only {len(closes)} bars")
    return closes, price

def main():
    state_path = os.path.join(HERE, "state.json")
    if os.path.exists(state_path):
        state = json.load(open(state_path, encoding="utf-8"))
    else:
        state = {"inception": datetime.now(timezone.utc).isoformat(), "runs": 0,
                 "account": {"cash": INITIAL, "positions": {}}}
    acct = state["account"]
    hist, prices = {}, {}
    for s in SYMBOLS: hist[s], prices[s] = fetch(s)
    now = datetime.now(timezone.utc)
    when = now.isoformat(timespec="seconds")
    state["runs"] = state.get("runs", 0) + 1; state["last_run"] = when
    accrue_borrow(acct, prices, now)
    targets, scores = target_weights(hist)
    trades = rebalance(acct, prices, targets, when)
    eq = equity(acct, prices)
    if trades or abs(eq - acct.get("last_equity", -1)) >= 0.01:
        with open(os.path.join(HERE, "ledger.csv"), "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([when, "hot-quant-5000", round(eq, 2),
                                    round(eq / INITIAL - 1, 6), state["runs"]])
    acct["last_equity"] = round(eq, 2)
    json.dump(state, open(state_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    if trades:
        with open(os.path.join(HERE, "trades.csv"), "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(trades)
    pos = ", ".join(f"{s} {targets[s]:+.0%}" for s in SYMBOLS if abs(targets[s]) >= 0.01) or "cash"
    lines = ["# US Stock Hot Quant Paper 美股热门量化模拟盘 $5,000", "",
             f"- Updated (UTC): {when} | Runs: {state['runs']} | Inception: {state['inception']}",
             f"- Equity **${eq:,.2f}** | P&L ${eq - INITIAL:+,.2f} ({eq / INITIAL - 1:+.2%}) | "
             f"Cash ${acct['cash']:,.2f} | Trades this run {len(trades)}",
             f"- Targets: {pos}", "",
             "| Symbol | Price | Debate score | Trend | Momentum | Value | Risk | Regime | Target |",
             "|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(SYMBOLS, key=lambda s: -scores[s]):
        v = analyst_votes(hist[s], hist["SPY"])
        lines.append(f"| {s} | {prices[s]:,.2f} | {scores[s]:+.3f} | {v['trend']:+.2f} | "
                     f"{v['momentum']:+.2f} | {v['value']:+.2f} | {v['risk']:+.2f} | "
                     f"{v['regime']:+.2f} | {targets[s]:+.0%} |")
    lines += ["", "Multi-analyst bull/bear debate (deterministic rules, no LLM, no API key) + "
              "risk-manager caps. Pure paper simulation: no real orders. Shorts capped, "
              "1%/yr borrow proxy, costs deducted. Live shorting gate: IBKR margin equity "
              ">= $2,000 + explicit authorization. Not investment advice."]
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    open(os.path.join(HERE, "reports/latest.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))

def check_config():
    assert len(SYMBOLS) == 10 and INITIAL == 5000.0
    print(f"OK us-stock-hot-quant-paper: 1 account x $5,000, {len(SYMBOLS)} symbols, "
          f"fee {FEE_BPS}bps, long/short capped. Simulation only.")

if __name__ == "__main__":
    if "--check" in sys.argv: check_config()
    else: main()
