# Ceiling-Ride — btc-race-24h-20261201-0200

[![make.fun · btc-race-24h-20261201-0200](https://make.fun/badge/btc-race-24h-20261201-0200.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261201-0200/naufyy/makefun-btc-race-24h-2/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261201-0200/naufyy/makefun-btc-race-24h-2/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)

Entry for [btc-race-24h-20261201-0200 on make.fun](https://make.fun/bounty/btc-race-24h-20261201-0200).

A ceiling-targeted rebuild of the previous race's Bank-and-Ride entry.
The grind exists only to clear the dev gate and bank a small floor; the
ride is the whole point.

- Grind: a dip ladder (first tier 100 bps below the rolling high) that
  banks at LOCK_L = +8.0 USDC and then switches off. On this dev window
  it finishes at +7.79 (28 trades); the shipped 60 bps tier loses -7.73 here and
  fails the gate outright.
- Ride: a staged trend sleeve. It enters only on a breakout (150 bps of
  thrust over 60 bars, clearing the 120-bar high), half size first with
  the rest added at +1%, and trails the position (60 bps early, 200 bps
  after a +2.5% peak) with an -80 bps hard stop and no profit cap.
- Target: the predicted winner line of +30..+38 (the previous race was
  won at +38.27 by a two-trade ride of a +3.71% move; 50th place was
  +21.25 out of 5,976). The 50th line is a lower reference only.

Measured in the local integer-exact replay: dev +7.79 net (28 trades,
0.4% max drawdown), previous race window +1.75, 30 robust 24h windows
mean -3.56 / max +14.92. (Final tuning pass 2026-12-02: tier step 5->10 bps,
take profit 120->150 bps, LOCK_L 3.0->8.0, picked from a 432-variant grid
as the best dev score that also improved the robust mean and max.) No trigger variant in this family reached +20
on any test window, so the ride is a bounded lottery ticket and that
limitation is stated here rather than tuned away on the dev window.

Run it as `main.py` (Python 3.13, standard library only, plus the
vendored kit SDK under `vendor/makefun_bars.py`).
