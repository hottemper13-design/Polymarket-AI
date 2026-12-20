# Polymarket-AI · BTC 15m Caller

Windows desktop app that watches Polymarket US 15-minute Bitcoin "Up or Down" markets
(`btc-updown-15m`) and calls **UP**, **DOWN** or **SKIP** each round. It shows a live chart
against the strike, the five entry gates, the order book, and its own track record.
It **updates itself** from this repo's GitHub Releases.

## Install
1. Download **BTC15mCaller.exe** from the latest
   [release](https://github.com/hottemper13-design/Polymarket-AI/releases/latest).
2. Put it in a permanent folder, e.g. `Documents\Trading\Kalshi Bots`, and double-click it.
   Windows may say "Windows protected your PC" because the exe isn't code-signed:
   click **More info → Run anyway**.

`settings.json` and `btc_15m_calls_log.csv` are created next to the exe. Updates never touch them.

## Updates
The app checks for a new release every 30 minutes. It downloads it, checks the SHA-256,
runs the new version's self-test, then swaps itself only when nothing is at stake
(no call this round and the call window hasn't opened yet). A build that fails its self-test is skipped.

**Publishing a release:** bump `APP_VERSION` in `caller_app.py` and push to `main`.
GitHub Actions builds the exe on Windows, self-tests it, and publishes release `vX.Y.Z`.

## How a call is made
| Gate | Rule (defaults, all editable in Settings) |
|---|---|
| Timing | Only 240 s → 65 s before close |
| Volatility | Skip if 1-min σ > 12 bps, > 4 strike crosses in 5 min, or a spike |
| Distance | P(win) = Φ(\|Z\|) ≥ 78% and ≥ $35 from strike ($55 if strike is estimated) |
| Signals | ≥ 3 of 4: distance, 60 s momentum, EMA 9/21 on 15 s bars, order-book imbalance |
| Edge | P(win) − ask − 0.11·ask·(1−ask) ≥ 0.04 → **STRONG BUY**, else **HIGH-PROB (priced in)** |

Settlement: CF Benchmarks BRTI, 60-second average before open vs. before close; ties go UP.
The app uses the median of Coinbase/Kraken/Bitstamp as a free stand-in for BRTI, so the
model probability is an estimate. Judge it by the win rate and paper P&L it records.

## Phone alerts
Settings → Alerts: install the free **ntfy** app, subscribe to the topic shown, tick the box, send a test.

## Live trading (off by default)
Set Windows environment variables `PM_US_KEY` and `PM_US_SECRET` (from polymarket.us/developer),
restart the app, then in Settings → Trading untick **Dry run** and tick **Live execution**.
Limits: $1 per trade, 1 trade per round, stop after −$10 in a day (all adjustable).

## Files
| File | What it is |
|---|---|
| `caller_app.py` | Desktop app (window, chart, settings, alerts, updates) |
| `btc_engine.py` | Engine; also runs alone in a terminal: `python btc_engine.py` |
| `updater.py` | Self-update from GitHub Releases |
| `run_app.bat` | Run from Python without building |
| `build_exe.bat` | Build the exe locally |
