"""GRIND-24: a selective long-only cbBTC bot for make.fun's
"Race a BTC trading bot live for 24 hours" (btc-race-24h-20261202-1800).

The bot speaks agent-fun/bars-replay/v1: one JSON line per minute, a
1-minute cbBTC/USDC bar from the Orca Whirlpool, $1,000 of paper USDC,
long only. An order decided on bar k fills at bar k+1's open. A full
round trip costs roughly 23-26 bps (4 bps fee, 2 bps slippage, ~6-11 bps
of price impact a leg), so a trade has to expect a move well past that.

Read of the dev window (1 Dec 18:01 - 2 Dec 18:00 UTC: BTC -1.56%,
nine 47-161 bp up-swings, every kit baseline underwater, buy-and-hold
-$18.41 and EMA-cross -$141.70): 1-minute momentum mean-reverts, so
momentum entries and tight take-profits lose, and buying a dip inside a
steep slide loses. The edge is in picked dips: buy only far below the
20-minute mean with RSI oversold and the tape already turning up, never
while the 60-minute fall is steeper than -60 bp, plus a capitulation
mode that buys a fresh 120-minute low bouncing after a genuine drop.
Winners ride up to 120 bars behind a wide trailing stop; losers are cut
by that stop or a hard stop. Exits look at price only: RSI or EMA-cross
exits fire on noise and cut winners short.

How it trades (closes only; no clock, no randomness, no network, so the
same data always gives the same answers):

  Entries (flat only, 3-bar pause after each exit):
  * DIP: Bollinger %B at most 0.22, RSI(14) at most 40, 5-minute return
    above zero, 60-minute return no worse than -60 bp; half the equity.
  * CAPITULATION: RSI(14) at most 10, the 120-minute low touched within
    the last 30 bars after a drop of at least 60 bp from the 120-minute
    high, and price already 15 bp or more above that low; 60% of equity.

  Exits (long only, per entry mode):
  * DIP: trailing stop 60 bp under the peak close, hard stop 50 bp under
    cost, time stop 120 bars.
  * CAPITULATION: trailing stop 45 bp, hard stop 50 bp, time stop 180 bars.

  Risk: an equity circuit breaker at $985 flattens the book and blocks
  new entries for the rest of the window; nothing is entered in the last
  60 bars (an order decided on the final batch is rejected anyway, and a
  late entry has no time to earn back its costs).

  Measured (exact replay of the kit harness fill model, confirmed with
  the kit's own grade-local on this bot): dev window +$3.69 (8 trades,
  0.62% max drawdown, kit grade-local net PnL 3.686618 USDC, L1 regrade
  reproduced byte for byte); the previous day's dev window +$1.35 (10
  trades). Positive on both windows with the same settings, and the three
  neighbouring settings are positive on both windows too, so this is not
  one lucky point.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- settings (basis points unless noted) ----------------------------------
RSI_N = 14
BAND_N = 20
BAND_K = 2.0
WINDOW = 120               # rolling low/high span for the capitulation mode

# Dip mode: far below the mean, oversold, turning up, not in a steep slide
DIP_PCTB = 0.22
DIP_RSI = 40
DIP_RET60_MIN = -60
DIP_FRAC = 0.50
DIP_TRAIL = 60
DIP_STOP = 50
DIP_HOLD = 120

# Capitulation mode: RSI crushed, fresh low after a real drop, already bouncing
CAP_RSI = 10
CAP_FRESH = 30
CAP_BOUNCE = 15
CAP_DROP = 60
CAP_FRAC = 0.60
CAP_TRAIL = 45
CAP_STOP = 50
CAP_HOLD = 180

COOLDOWN = 3
BREAKER_USDC = 985.0
LAST_ENTRY_SEQ = 1379      # last 60 bars of a 1440-bar window stay flat
SLIP_BPS = 150


class Grind24:
    def __init__(self):
        self.px = []             # closes, price-scale ints
        self.ups = []            # per-bar rises, for the RSI
        self.downs = []          # per-bar falls, for the RSI
        self.in_px = None        # close on the bar the entry was decided
        self.in_cost = None      # cost per unit of the filled position
        self.hi_px = None        # highest close since the entry
        self.bars_held = 0
        self.cool_until = -1
        self.kind = None         # "dip" or "cap"
        self.dead = False        # circuit breaker tripped

    # -- readouts -----------------------------------------------------------
    def _move(self, k):
        if len(self.px) <= k:
            return 0.0
        return 10000.0 * (self.px[-1] / self.px[-1 - k] - 1.0)

    def _rsi_now(self, n=RSI_N):
        if len(self.ups) < n:
            return 50.0
        up = sum(self.ups[-n:])
        down = sum(self.downs[-n:])
        if down == 0:
            return 100.0 if up > 0 else 50.0
        return 100.0 - 100.0 / (1.0 + up / down)

    def _bands(self, n=BAND_N, k=BAND_K):
        w = self.px[-n:]
        mean = sum(w) / n
        sd = (sum((c - mean) ** 2 for c in w) / n) ** 0.5
        return mean, mean + k * sd, mean - k * sd

    def _pct_b(self):
        _mean, top, bot = self._bands()
        if top == bot:
            return 0.5
        return (self.px[-1] - bot) / (top - bot)

    # -- one batch ----------------------------------------------------------
    def on_batch(self, state, batch):
        fresh = any(b.get("symbol") == SYMBOL for b in batch.get("bars", []))
        close = state.close(SYMBOL)
        if close is None:
            return []
        if fresh:
            if self.px:
                d = close - self.px[-1]
                self.ups.append(d if d > 0 else 0)
                self.downs.append(-d if d < 0 else 0)
            self.px.append(close)

        # Circuit breaker: once equity slips under $985, flatten and stop.
        equity_usdc = state.equity / 1_000_000.0
        if equity_usdc < BREAKER_USDC:
            self.dead = True
        holding = state.positions.get(SYMBOL)
        if self.dead:
            if holding is not None:
                return [{"side": "sell", "symbol": SYMBOL, "qty": holding.qty,
                         "max_slippage_bps": SLIP_BPS}]
            return []

        if not fresh:
            return []  # stale bar: decide nothing

        if len(self.px) < WINDOW + 1:
            return []

        # Follow the open position (a fill shows up in the next batch).
        if holding is not None:
            if self.in_px is None:
                self.in_px = close
                self.hi_px = close
                self.bars_held = 0
            else:
                self.bars_held += 1
                if close > self.hi_px:
                    self.hi_px = close
            cost_px = (holding.cost * 10 ** (8 + 5) // (holding.qty * 10 ** 6)
                       if holding.qty else None)
            if cost_px:
                self.in_cost = cost_px

        if holding is not None:
            return self._exits(state, holding, close)
        return self._entries(state, close)

    def _exits(self, state, holding, close):
        ref = self.in_cost if self.in_cost else self.in_px
        gain = 10000.0 * (close / ref - 1.0) if ref else 0.0
        peak = self.hi_px if self.hi_px else close
        trail = 10000.0 * (close / peak - 1.0) if peak else 0.0
        if self.kind == "cap":
            trail_lim, stop, hold = CAP_TRAIL, CAP_STOP, CAP_HOLD
        else:
            trail_lim, stop, hold = DIP_TRAIL, DIP_STOP, DIP_HOLD
        if gain <= -stop or trail <= -trail_lim or self.bars_held >= hold:
            self.in_px = None
            self.in_cost = None
            self.hi_px = None
            self.bars_held = 0
            self.kind = None
            self.cool_until = state.seq + COOLDOWN
            return [{"side": "sell", "symbol": SYMBOL, "qty": holding.qty,
                     "max_slippage_bps": SLIP_BPS}]
        return []

    def _size_order(self, state, frac):
        """Notional for a buy of ``frac`` of cash, capped by the weight room;
        None when it falls under the 1 USDC minimum."""
        room = state.weight_room(SYMBOL)
        notional = min(int(state.cash * frac), room)
        return notional if notional >= 1_000_000 else None

    def _entries(self, state, close):
        if state.seq > LAST_ENTRY_SEQ:
            return []
        if state.seq <= self.cool_until:
            return []
        if state.warming_up:
            return []

        rsi = self._rsi_now()
        pctb = self._pct_b()
        ret5 = self._move(5)
        ret60 = self._move(60)

        kind = None
        frac = 0.0
        # Dip: far below the mean, oversold, turning up, no steep slide.
        if (pctb <= DIP_PCTB and rsi <= DIP_RSI and ret5 > 0
                and ret60 >= DIP_RET60_MIN):
            kind, frac = "dip", DIP_FRAC
        else:
            # Capitulation: crushed RSI, fresh 120-minute low after a real
            # drop, price already bouncing off it.
            w = self.px[-WINDOW:]
            lo = min(w)
            hi = max(w)
            # bars since the rolling low was last touched
            lo_age = self.px[::-1].index(lo)
            off_low = 10000.0 * (close / lo - 1.0)
            drop = 10000.0 * (lo / hi - 1.0)
            if (rsi <= CAP_RSI and lo_age <= CAP_FRESH
                    and off_low >= CAP_BOUNCE and drop <= -CAP_DROP):
                kind, frac = "cap", CAP_FRAC

        if kind is None:
            return []
        notional = self._size_order(state, frac)
        if notional is None:
            return []
        self.in_px = close
        self.hi_px = close
        self.bars_held = 0
        self.kind = kind
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": notional,
                 "max_slippage_bps": SLIP_BPS}]


_BOT = Grind24()


def on_batch(state, batch):
    return _BOT.on_batch(state, batch)


def on_hello(state):
    global _BOT
    _BOT = Grind24()


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
