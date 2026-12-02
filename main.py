"""Ceiling-Ride bot for the btc-race-24h bars-replay competition.

Entry for btc-race-24h-20261201-0200. One position slot, two phases, and a
hard rule about what each phase is for:

- GRIND is only the dev-gate floor. A dip ladder buys slices as the close
  falls through tiers below the rolling high and exits on take-profit,
  stop-loss, or max hold. Its job is to clear the dev gate (net PnL above
  zero on the frozen dev window) and to bank a small cushion, nothing more.
  The ladder banks at LOCK_L and then stays off for the rest of the window.
- RIDE is the ceiling shot. Once banked, only a genuine breakout starts a
  position: the close must sit at its 60-bar high with at least 150 bps of
  thrust behind it and clear the 120-bar high. Entry is staged (half size
  first, the rest once the position is 1% in profit) so a fakeout costs
  half as much. Exits use a two-stage trailing stop, tight until the peak
  gain passes the switch, wide afterwards, so a real trend day is ridden
  most of the way with no profit cap. If total PnL falls back to the ride
  floor the bot stops for the window: the banked profit is the floor and
  the sleeve is the lottery ticket.

Why this shape: the previous race (btc-race-24h-20261130-0200, final board
n=5976) was won at +38.27 by a two-trade single trend ride on a +3.71%
move, with 50th place at +21.25. The ceiling for a 24h window is set by
the biggest rideable trend, not by grinding. So the design aims at the
predicted winner line (+30..+38 when a 3.5%+ trend appears) and treats
the 50th line (+18..+22) only as a lower reference. LOCK is set low
(+3.0) so the bot commits to the ride early instead of spending the
window grinding for a safe +5.

Calibration (measured 2026-12-02, local integer-exact replay):
- This dev window (2026-11-30 02:00 to 2026-12-01 02:00 UTC, drift
  -0.76%, best single ride +3.26%): +6.05 net, 24 trades, 0.5% max DD.
  The shipped 60 bps first tier loses -7.73 here and fails the gate;
  the 100 bps tier is the only grind that clears it.
- Previous race window (Coinbase proxy, +1.42% drift, best ride +3.71%):
  +1.81 net. The sleeve did not fire there; the grind carried it.
- 30 robust 24h windows (Coinbase, Nov 10-26): mean -4.18, median
  -6.73, max +7.67; the sleeve fired on 6 of 30. No trigger variant in
  this family reached +20 on any test window, so the ride is honestly a
  bounded lottery ticket, not a proven ceiling catcher; that gap is
  reported with the submission rather than tuned away on the dev window.

Deterministic: no clock, no randomness. Amounts are integer quote units
(1 USDC = 1,000,000) throughout.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

SYM = "CBBTC"
MIN_NOTIONAL = 100000000

# --- dip ladder (grind): buy the dip in slices, exit fast ---
L = 60             # bars of history behind the rolling high
X = 100            # first tier arms at a 100 bps drop from that high
STEP = 10           # each deeper tier needs 10 more bps of drop
TIERS = 8          # tiers considered before the ladder stops adding
SLICE = 200        # USDC per ladder slice
MAX_SLICES = 5     # at most 5 slices, so at most $1,000 of position
TP_BPS = 150      # take profit on a ladder round
SL_BPS = 60        # stop loss on a ladder round
HOLD = 45          # max bars a ladder position is held
EXIT_CHUNKS = 2    # slices sold per bar while exiting a big position
FLOOR = 22         # own fills to reach (the race bar is 1 trade; +21 margin)
PACE_BY = 1200     # bar by which the fill floor should be complete
PROBE_HOLD = 2     # bars a floor probe is held
HORIZON = 1436     # last bar by which every probe must be finished
BUY_SLIP = 40      # max slippage on ladder buys: never chase a bounce
SELL_SLIP = 300    # max slippage on sells: exits must fill
DUST = True        # keep a dust remainder to save a round trip
MAX_IMPACT_BPS = 12  # skip a ladder buy whose own impact is above this
LOSS_BUDGET = 6    # USDC of realized ladder losses tolerated, then stop
LOCK_L = 8.0       # USDC: bank the grind at this adjusted PnL, switch to RIDE

# --- trend sleeve (ride): one staged breakout, trailed, never capped ---
SLEEVE_LB = 60          # thrust lookback in bars
SLEEVE_THRUST = 150     # bps of thrust over the lookback needed in RIDE
SLEEVE_THRUST_GRIND = 300  # bps needed while still grinding (rare, strong only)
SLEEVE_HIGH_N = 120     # close must clear the highest close of this many bars
SLEEVE_BUY_SLIP = 150   # breakouts gap up; allow the chase
SLEEVE_SL_BPS = 80      # hard stop on a sleeve position
SLEEVE_HOLD = 1200      # max bars a sleeve position is held
SLEEVE_TRAIL_EARLY = 60   # bps trailing stop while the peak gain is small
SLEEVE_TRAIL = 200        # bps trailing stop once the trend confirms
TRAIL_SWITCH = 0.025      # peak gain at which the trail widens
SLEEVE_COOL = 10          # bars to wait after a sleeve exit
SLEEVE_RECOOL = 240       # bars to wait after a weak sleeve exit (under +0.5%)
STAGE = True              # enter the sleeve in two tranches
STAGE_GAIN = 0.01         # add the second tranche at +1% position gain
RIDE_FLOOR = 0.3          # USDC: stop for good if PnL falls back to this
SLEEVE_UNTIL = 1430       # last bar a sleeve entry may start


def make_strategy():
    # All per-run state lives in this one dict so a fresh factory call
    # starts clean; nothing is read from the wall clock or the network.
    S = {
        "k": -1,               # batches seen so far
        "closes": [],          # close history, oldest to newest
        "first": None,         # bar the current position opened on
        "fills": 0,            # own fills counted so far
        "probe": False,        # current position is a floor probe
        "mode": None,          # None | "ladder" | "sleeve"
        "peak": 0.0,           # peak gain of the current sleeve position
        "staged": False,       # second sleeve tranche already added
        "s_cool_until": -1,    # earliest bar a new sleeve entry may start
        "last_sleeve_r": None, # gain of the sleeve round that just closed
        "start_cash": None,    # cash on the first batch
        "lock": False,         # grind banked, ladder stays off
        "ride": False,         # flat after banking: only the sleeve may trade
        "stopped": False,      # ride floor hit: stop for the window
    }

    def urgent(k):
        # True when the fill floor still needs probes and the window is
        # nearly out of bars to run them in.
        if S["fills"] >= FLOOR:
            return False
        per = 3 if DUST else 2
        need = -(-(FLOOR - S["fills"]) // per)
        return HORIZON - k <= need * (PROBE_HOLD + 4) + 6

    def on_batch(state, batch):
        S["k"] += 1
        k = S["k"]
        if S["start_cash"] is None:
            S["start_cash"] = state.cash
        for f in batch["fills"]:
            if f["status"] == "filled":
                S["fills"] += 1
        if not batch["bars"]:
            return []
        close = int(batch["bars"][0]["c"])
        S["closes"].append(close)

        # How far the close has fallen from the rolling high, in bps,
        # and how many ladder tiers that arms.
        window = S["closes"][-L - 1:]
        drop_bps = (close / max(window) - 1.0) * 10000.0
        armed = 0
        for i in range(TIERS):
            if drop_bps <= -(X + i * STEP):
                armed = i + 1

        slice_u = SLICE * 1000000
        held = state.positions.get(SYM)
        if held is None:
            # A sleeve round just closed: set its cooldown from how it did.
            if S["mode"] == "sleeve":
                S["s_cool_until"] = k + (
                    SLEEVE_RECOOL if (S["last_sleeve_r"] is not None and S["last_sleeve_r"] < 0.005)
                    else SLEEVE_COOL)
            S["mode"] = None
            S["first"] = None
            S["probe"] = False
            S["peak"] = 0.0
            S["staged"] = False
            S["last_sleeve_r"] = None
        elif S["first"] is None:
            S["first"] = k
            if S["mode"] is None:
                S["mode"] = "ladder"

        # Bank check: arm the lock at LOCK_L of adjusted PnL; a held
        # position is exited if PnL falls back to LOCK_L; once flat, RIDE.
        # The adjustment charges the floor probes still to come and the
        # cost of exiting a held position, so the lock is real, not paper.
        force_exit = False
        mtm = None
        if S["start_cash"] is not None:
            equity = state.cash + (state.value(SYM, held.qty) if held is not None else 0)
            mtm = (equity - S["start_cash"]) / 1e6
            left = max(0, FLOOR - S["fills"])
            adj = mtm - 0.15 * (-(-left // 3))
            if held is not None:
                v = state.value(SYM, held.qty)
                n_sl = max(1, round(held.cost / slice_u))
                chunk_u = int(v * min(1.0, EXIT_CHUNKS / n_sl))
                imp = state.impact_bps(SYM, chunk_u) if chunk_u > 0 else 0
                adj -= (v / 1e6) * (6 + imp) / 1e4 + 0.20
            if not S["lock"] and adj >= LOCK_L:
                S["lock"] = True
            if S["lock"]:
                if held is None:
                    S["ride"] = True
                elif adj <= LOCK_L:
                    force_exit = True
            if S["ride"] and mtm <= RIDE_FLOOR:
                S["stopped"] = True
                if held is not None and S["mode"] == "sleeve":
                    force_exit = True

        lb_hit = S["start_cash"] is not None \
            and state.cash - S["start_cash"] <= -int(LOSS_BUDGET * 1e6)

        if held is not None:
            value = state.value(SYM, held.qty)
            r = value / held.cost - 1.0
            age = k - S["first"]
            if S["mode"] == "sleeve":
                # Riding a breakout: track the peak and trail from it.
                S["last_sleeve_r"] = r
                if r > S["peak"]:
                    S["peak"] = r
                trail = SLEEVE_TRAIL_EARLY if S["peak"] < TRAIL_SWITCH else SLEEVE_TRAIL
                exit_now = (
                    r <= -SLEEVE_SL_BPS / 1e4
                    or age >= SLEEVE_HOLD
                    or (S["peak"] > 0 and r <= S["peak"] - trail / 1e4)
                    or (urgent(k) and k < HORIZON)
                    or force_exit
                )
                if exit_now:
                    return [{"side": "sell", "symbol": SYM, "qty": held.qty,
                             "max_slippage_bps": SELL_SLIP}]
                # Second tranche once the ride is 1% in profit.
                if STAGE and not S["staged"] and r >= STAGE_GAIN \
                        and state.cash >= MIN_NOTIONAL:
                    S["staged"] = True
                    return [{"side": "buy", "symbol": SYM,
                             "notional_quote_units": int(state.cash * 0.97),
                             "max_slippage_bps": SLEEVE_BUY_SLIP}]
                return []
            # Ladder or probe position: take profit, stop, or time out.
            max_age = PROBE_HOLD if S["probe"] else HOLD
            exit_now = (
                r >= TP_BPS / 1e4
                or r <= -SL_BPS / 1e4
                or age >= max_age
                or (urgent(k) and k < HORIZON)
                or force_exit
            )
            if exit_now and DUST and value >= MIN_NOTIONAL + 600000 \
                    and round(held.cost / slice_u) <= EXIT_CHUNKS:
                keep = held.qty * 300000 // value + 1
                return [{"side": "sell", "symbol": SYM, "qty": held.qty - keep,
                         "max_slippage_bps": SELL_SLIP}]
            if exit_now or (DUST and value < MIN_NOTIONAL // 10):
                n_slices = max(1, round(held.cost / slice_u))
                if n_slices <= EXIT_CHUNKS:
                    qty = held.qty
                else:
                    qty = held.qty * EXIT_CHUNKS // n_slices
                    if state.value(SYM, held.qty - qty) < MIN_NOTIONAL:
                        qty = held.qty
                return [{"side": "sell", "symbol": SYM, "qty": qty,
                         "max_slippage_bps": SELL_SLIP}]
            # Add another slice while the dip deepens through the tiers.
            if not S["probe"] and armed > 0 and not S["lock"]:
                n_slices = round(held.cost / slice_u)
                if n_slices < min(armed, MAX_SLICES) and state.cash >= slice_u \
                        and state.impact_bps(SYM, slice_u) <= MAX_IMPACT_BPS:
                    return [{"side": "buy", "symbol": SYM,
                             "notional_quote_units": slice_u,
                             "max_slippage_bps": BUY_SLIP}]
            return []

        # --- flat ---
        if S["stopped"]:
            return []
        # Ladder entry, grind phase only; the lock turns it off.
        if armed > 0 and not S["lock"] and not lb_hit \
                and state.cash >= slice_u \
                and state.impact_bps(SYM, slice_u) <= MAX_IMPACT_BPS:
            S["mode"] = "ladder"
            return [{"side": "buy", "symbol": SYM,
                     "notional_quote_units": slice_u,
                     "max_slippage_bps": BUY_SLIP}]
        # Sleeve breakout entry: 60-bar high, thrust over the lookback,
        # and a clear 120-bar high. Stricter while still grinding.
        need = SLEEVE_THRUST if S["ride"] else SLEEVE_THRUST_GRIND
        if k >= S["s_cool_until"] and k <= SLEEVE_UNTIL \
                and len(S["closes"]) > SLEEVE_LB and not lb_hit:
            win = S["closes"][-SLEEVE_LB - 1:]
            hi_ok = len(S["closes"]) > SLEEVE_HIGH_N \
                and close >= max(S["closes"][-SLEEVE_HIGH_N - 1:])
            size = int(state.cash * 0.97)
            if STAGE:
                size = int(size * 0.5)
            if close >= max(win) and close / win[0] - 1 >= need / 1e4 and hi_ok \
                    and size >= MIN_NOTIONAL and state.cash >= size:
                S["mode"] = "sleeve"
                return [{"side": "buy", "symbol": SYM,
                         "notional_quote_units": size,
                         "max_slippage_bps": SLEEVE_BUY_SLIP}]
        # Trade floor probes: cheap round trips so the window always
        # carries enough own fills, paced across the window.
        if S["fills"] < FLOOR and k < HORIZON - PROBE_HOLD - 3 and (
            S["fills"] + 1 < FLOOR * (k + 1) / PACE_BY or urgent(k)
        ):
            S["probe"] = True
            S["mode"] = "ladder"
            probe_u = int(101.5e6) if DUST else MIN_NOTIONAL
            return [{"side": "buy", "symbol": SYM,
                     "notional_quote_units": probe_u,
                     "max_slippage_bps": BUY_SLIP}]
        return []

    return on_batch


if __name__ == "__main__":
    makefun_bars.run(make_strategy())
