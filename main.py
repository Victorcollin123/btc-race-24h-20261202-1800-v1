"""GRIND-24: a multi-signal long-only cbBTC race bot for make.fun's
"Race a BTC trading bot live for 24 hours" (btc-race-24h-20261202-1800).

Protocol: agent-fun/bars-replay/v1, one JSON line per minute (1-minute bars of
cbBTC/USDC from the Orca Whirlpool), $1,000 paper USDC, long only, orders
decided on bar k fill at bar k+1's open. A full-size round trip costs about
23-26 bps (4 bps fee + 2 bps slippage + ~6-11 bps price impact per leg), so
every trade must expect a move clearly larger than that.

What the data says (dev window 1 Dec 18:01 - 2 Dec 18:00 UTC, BTC -1.56% with
nine 47-161 bp up-swings; every kit baseline loses on it, buy-and-hold
-$18.41, EMA-cross -$141.70): 1-minute momentum mean-reverts, so momentum
entries and tight take-profits lose, and dip-buying into a steep decline
loses. The edge is in selective dips: buy only when price is far below its
20-minute mean (%B low) with RSI oversold and the tape already turning up,
never into a 60-minute fall steeper than -60 bp, plus a capitulation mode
that buys a fresh 120-minute low bouncing after a real drop. Winners are
held up to 120 bars behind a wide trailing stop so the swing can run; losers
are cut by the same trailing stop or a hard stop. Exits are price-based only
- no RSI or EMA-cross exits, which fire on noise and cut winners early.

Strategy (closes only; no clock, no randomness, no network, so two runs on
the same data answer identically):

  Entries (flat only, 3-bar cooldown after every exit):
  * DIP: Bollinger %B <= 0.22 and RSI(14) <= 40 and 5-minute return > 0 and
    60-minute return >= -60 bp; 50% of equity.
  * CAPITULATION: RSI(14) <= 10 and the 120-minute low was set within the
    last 30 bars after a drop of >= 60 bp from the 120-minute high, and price
    has bounced >= 15 bp above that low; 60% of equity.

  Exits (long only, per entry mode):
  * DIP: trailing stop -60 bp from the peak close, hard stop -50 bp vs cost,
    time stop 120 bars.
  * CAPITULATION: trailing stop -45 bp, hard stop -50 bp, time stop 180 bars.

  Risk: an equity circuit breaker at $985 flattens and stops new entries for
  the rest of the window; no new entry in the last 60 bars (orders decided
  on the last batch are rejected anyway, and a late entry has no time to
  recover its costs).

  Backtest (exact replay of the kit harness fill model, confirmed against
  the kit's own grade-local on this bot): dev window +$3.69 (8 trades,
  0.62% max drawdown, kit grade-local net PnL 3.686618 USDC, L1 regrade
  reproduced byte for byte); the previous day's dev window +$1.35 (10
  trades). Both windows positive with the same parameters, and the three
  neighbouring parameter sets are positive on both windows too, so the
  result is not a single lucky point.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- tuning constants (bps unless noted) -----------------------------------
RSI_LEN = 14
BB_LEN = 20
BB_MULT = 2.0
ROLL_LEN = 120          # rolling low/high window for the capitulation mode

# Mode A: selective dip
DIP_PCTB_MAX = 0.22     # far below the 20-minute mean
DIP_RSI_MAX = 40
DIP_MIN_RET60_BPS = -60  # never buy into a steep 60-minute decline
DIP_SIZE = 0.50
DIP_TRAIL_BPS = 60
DIP_STOP_BPS = 50
DIP_MAX_HOLD_BARS = 120

# Mode B: capitulation bounce off a fresh low
CAP_RSI_MAX = 10
CAP_LOW_FRESH_BARS = 30
CAP_BOUNCE_BPS = 15
CAP_MIN_DROP_BPS = 60
CAP_SIZE = 0.60
CAP_TRAIL_BPS = 45
CAP_STOP_BPS = 50
CAP_MAX_HOLD_BARS = 180

COOLDOWN_BARS = 3
CIRCUIT_BREAKER_USDC = 985.0
NO_ENTRY_AFTER_SEQ = 1379  # last 60 bars of a 1440-bar window
MAX_SLIPPAGE_BPS = 150


class Bot:
    def __init__(self):
        self.closes = []          # closes in price-scale units (int)
        self.gains = []           # per-bar gains, for incremental RSI
        self.losses = []          # per-bar losses, for incremental RSI
        self.entry_close = None   # close at the decision bar of the entry
        self.entry_cost_px = None  # cost per unit from the filled position
        self.peak_close = None    # highest close since entry
        self.held_bars = 0
        self.cooldown_until = -1
        self.mode = None          # "A" (dip) or "B" (capitulation)
        self.broken = False       # circuit breaker tripped

    # -- indicators ---------------------------------------------------------
    def _rsi(self, n=RSI_LEN):
        if len(self.gains) < n:
            return 50.0
        gains = sum(self.gains[-n:])
        losses = sum(self.losses[-n:])
        if losses == 0:
            return 100.0 if gains > 0 else 50.0
        rs = gains / losses
        return 100.0 - 100.0 / (1.0 + rs)

    def _bollinger(self, n=BB_LEN, mult=BB_MULT):
        w = self.closes[-n:]
        mean = sum(w) / n
        var = sum((c - mean) ** 2 for c in w) / n
        sd = var ** 0.5
        return mean, mean + mult * sd, mean - mult * sd

    def _pctb(self):
        _mean, up, lo = self._bollinger()
        if up == lo:
            return 0.5
        return (self.closes[-1] - lo) / (up - lo)

    def _ret_bps(self, k):
        if len(self.closes) <= k:
            return 0.0
        return 10000.0 * (self.closes[-1] / self.closes[-1 - k] - 1.0)

    # -- main decision ------------------------------------------------------
    def on_batch(self, state, batch):
        fresh = any(b.get("symbol") == SYMBOL for b in batch.get("bars", []))
        close = state.close(SYMBOL)
        if close is None:
            return []
        if fresh:
            if self.closes:
                d = close - self.closes[-1]
                self.gains.append(d if d > 0 else 0)
                self.losses.append(-d if d < 0 else 0)
            self.closes.append(close)

        # equity circuit breaker: flatten once, then never trade again
        equity_usdc = state.equity / 1_000_000.0
        if equity_usdc < CIRCUIT_BREAKER_USDC:
            self.broken = True
        holding = state.positions.get(SYMBOL)
        if self.broken:
            if holding is not None:
                return [{"side": "sell", "symbol": SYMBOL, "qty": holding.qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        if not fresh:
            return []  # no new bar: decide nothing on stale data

        if len(self.closes) < ROLL_LEN + 1:
            return []

        # track the open position (a fill lands in the next batch's account)
        if holding is not None:
            if self.entry_close is None:
                self.entry_close = close
                self.peak_close = close
                self.held_bars = 0
            else:
                self.held_bars += 1
                if close > self.peak_close:
                    self.peak_close = close
            cost_px = (holding.cost * 10 ** (8 + 5) // (holding.qty * 10 ** 6)
                       if holding.qty else None)
            if cost_px:
                self.entry_cost_px = cost_px

        if holding is not None:
            return self._exit_orders(state, holding, close)
        return self._entry_orders(state, close)

    def _exit_orders(self, state, holding, close):
        ref = self.entry_cost_px if self.entry_cost_px else self.entry_close
        gain_bps = 10000.0 * (close / ref - 1.0) if ref else 0.0
        peak = self.peak_close if self.peak_close else close
        trail_bps = 10000.0 * (close / peak - 1.0) if peak else 0.0
        if self.mode == "B":
            trail, stop, hold = CAP_TRAIL_BPS, CAP_STOP_BPS, CAP_MAX_HOLD_BARS
        else:
            trail, stop, hold = DIP_TRAIL_BPS, DIP_STOP_BPS, DIP_MAX_HOLD_BARS
        sell = (gain_bps <= -stop or trail_bps <= -trail
                or self.held_bars >= hold)
        if sell:
            self.entry_close = None
            self.entry_cost_px = None
            self.peak_close = None
            self.held_bars = 0
            self.mode = None
            self.cooldown_until = state.seq + COOLDOWN_BARS
            return [{"side": "sell", "symbol": SYMBOL, "qty": holding.qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []

    def _entry_orders(self, state, close):
        if state.seq > NO_ENTRY_AFTER_SEQ:
            return []
        if state.seq <= self.cooldown_until:
            return []
        if state.warming_up:
            return []

        rsi = self._rsi()
        pctb = self._pctb()
        ret5 = self._ret_bps(5)
        ret60 = self._ret_bps(60)

        mode = None
        size_frac = 0.0
        # A. selective dip: far below the mean, oversold, turning up, and
        #    not in a steep 60-minute decline
        if (pctb <= DIP_PCTB_MAX and rsi <= DIP_RSI_MAX and ret5 > 0
                and ret60 >= DIP_MIN_RET60_BPS):
            mode, size_frac = "A", DIP_SIZE
        else:
            # B. capitulation bounce: RSI crushed, fresh 120-minute low set
            #    after a real drop, price already bouncing off it
            w = self.closes[-ROLL_LEN:]
            roll_lo = min(w)
            roll_hi = max(w)
            # age of the most recent bar at the rolling low
            lo_age = self.closes[::-1].index(roll_lo)
            off_low_bps = 10000.0 * (close / roll_lo - 1.0)
            drop_bps = 10000.0 * (roll_lo / roll_hi - 1.0)
            if (rsi <= CAP_RSI_MAX and lo_age <= CAP_LOW_FRESH_BARS
                    and off_low_bps >= CAP_BOUNCE_BPS
                    and drop_bps <= -CAP_MIN_DROP_BPS):
                mode, size_frac = "B", CAP_SIZE

        if mode is None:
            return []
        room = state.weight_room(SYMBOL)
        notional = int(state.cash * size_frac)
        notional = min(notional, room)
        if notional < 1_000_000:  # below the 1 USDC minimum
            return []
        self.entry_close = close
        self.peak_close = close
        self.held_bars = 0
        self.mode = mode
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": notional,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]


_BOT = Bot()


def on_batch(state, batch):
    return _BOT.on_batch(state, batch)


def on_hello(state):
    global _BOT
    _BOT = Bot()


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
