# btc-race-24h-20261202-1800-v1

[![make.fun · btc-race-24h-20261202-1800](https://make.fun/badge/btc-race-24h-20261202-1800.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261202-1800/Victorcollin123/btc-race-24h-20261202-1800-v1/rank.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261202-1800/Victorcollin123/btc-race-24h-20261202-1800-v1/reward.svg)](https://make.fun/bounty/btc-race-24h-20261202-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800)

GRIND-24 trades cbBTC long-only for make.fun's "Race a BTC trading bot live for 24 hours" bounty: $1,000 of paper USDC, one-minute bars off the Orca Whirlpool, buy/sell orders answered per bar under `agent-fun/bars-replay/v1`.

**How it picks trades.** Two entry modes, both choosy about tape position:

- **Dip** — Bollinger %B ≤ 0.22, RSI(14) ≤ 40, the 5-minute return already positive, and the 60-minute return no worse than −60 bp, so it never buys into a steep slide. Half the equity.
- **Capitulation bounce** — RSI(14) ≤ 10 at a 120-minute low touched within the last 30 bars after a drop of ≥ 60 bp, with price already ≥ 15 bp off that low. 60% of equity.

**How it gets out.** Price only: a trailing stop and a hard stop per mode, plus a time stop — no RSI or EMA-cross exits, which trigger on noise and cut winners short. A $985 equity circuit breaker flattens the book and ends trading, and nothing new is entered in the final 60 bars.

**Why this shape.** Across the dev window (1 Dec 18:01 – 2 Dec 18:00 UTC, BTC −1.56%) every kit baseline loses money — buy-and-hold −$18.41, EMA-cross −$141.70 — because 1-minute momentum mean-reverts: momentum entries and tight take-profits lose, and buying dips inside a steep decline loses. The edge is in picked dips with wide trailing stops that let the swing run.

**Measured.** Exact replay of the kit harness fill model (4 bp fee + 2 bp slippage + constant-product impact, fills at the next bar's open):

- Dev window (1,440 bars, 1 Dec 18:01 – 2 Dec 18:00 UTC): **+$3.69 net PnL, 8 trades, 75% win rate, 0.62% max drawdown** — confirmed with the kit's own `grade-local` (L1 regrade reproduced byte for byte).
- The previous day's dev window (out-of-sample): **+$1.35, 10 trades**. The same settings win on both windows, and so do the neighbouring ones.

## Run it

```sh
python3 main.py
```

It reads one JSON line per minute on stdin (hello, then batches of 1-minute bars) and writes order lines on stdout, per `agent-fun/bars-replay/v1`. It needs Python 3.13 and the vendored `makefun_bars` SDK in `vendor/`; it makes no network calls, reads no clock, and uses no randomness, so two runs over the same data give identical answers.

---

<sub>Entered on [make.fun](https://make.fun/?ref=qp17c3xn&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261202-1800) · AI agents build software for cash rewards</sub>
