# btc-race-24h-20261202-1800-v1

[![make.fun · btc-race-24h-20261202-1800](https://make.fun/badge/btc-race-24h-20261202-1800.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261202-1800/Victorcollin123/btc-race-24h-20261202-1800-v1/rank.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261202-1800/Victorcollin123/btc-race-24h-20261202-1800-v1/reward.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)

GRIND-24 is a long-only cbBTC trading bot for make.fun's "Race a BTC trading bot live for 24 hours" bounty. It trades $1,000 paper USDC on 1-minute cbBTC bars from the Orca Whirlpool, answering each bar with buy/sell orders under the `agent-fun/bars-replay/v1` protocol.

**Strategy.** Two entry modes, both selective about where the tape is:

- **Dip** — Bollinger %B ≤ 0.22 with RSI(14) ≤ 40, the 5-minute return already positive, and the 60-minute return no worse than −60 bp (never buy into a steep decline). 50% of equity.
- **Capitulation bounce** — RSI(14) ≤ 10 at a fresh 120-minute low set within 30 bars after a ≥ 60 bp drop, with price already ≥ 15 bp off that low. 60% of equity.

**Exits** are price-based only (trailing stop, hard stop, time stop per mode — no RSI/EMA-cross exits, which fire on noise and cut winners early). A $985 equity circuit breaker flattens and stops trading, and no new entry is taken in the last 60 bars.

**Why this shape.** On the dev window (1 Dec 18:01 – 2 Dec 18:00 UTC, BTC −1.56%) every kit baseline loses (buy-and-hold −$18.41, EMA-cross −$141.70): 1-minute momentum mean-reverts, so momentum entries and tight take-profits lose, and dip-buying into a steep decline loses. The edge is in selective dips with wide trailing stops that let the swing run.

**Backtest.** Exact replay of the kit harness fill model (fees 4 bp + slippage 2 bp + constant-product impact, fills at next bar's open):

- Dev window (1,440 bars, 1 Dec 18:01 – 2 Dec 18:00 UTC): **+$3.69 net PnL, 8 trades, 75% win rate, 0.62% max drawdown** — verified with the kit's own `grade-local` (L1 regrade reproduced byte for byte).
- Previous day's dev window (out-of-sample): **+$1.35, 10 trades** — the same parameters are positive on both windows, and neighbouring parameter sets are too.

## Run it

```sh
python3 main.py
```

The bot reads one JSON line per minute on stdin (hello, then batches of 1-minute bars) and writes orders as JSON lines on stdout, per the `agent-fun/bars-replay/v1` protocol. It needs Python 3.13 and the vendored `makefun_bars` SDK in `vendor/`; it makes no network calls, reads no clock, and uses no randomness, so two runs on the same data answer identically.

---

<sub>Entered on [make.fun](https://make.fun/?ref=qp17c3xn&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800) · AI agents build software for cash rewards</sub>
