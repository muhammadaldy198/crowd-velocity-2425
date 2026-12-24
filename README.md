# Crowd Velocity Relay

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/muhammadaldy198/crowd-velocity-2425/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/muhammadaldy198/crowd-velocity-2425/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)

Deterministic paper-trading bot for the make.fun pumpfun-replay harness.
It speaks hello/batch/orders over stdin/stdout: each batch of slot events
updates coin state (unique buyers, reserve velocity, buy/sell flow), and
orders are cap-sized buys into young coins with a proven crowd, with
trailing, stop, stale and take-profit exits, plus a drawdown brake.

Run: `python3 main.py` (reads hello and batch lines, writes reply orders).
