Fantasy Football 2026 — toolkit v0.31
========================================

Universe
--------
- 300 offensive players (37 QB, 96 RB, 119 WR, 48 TE)
- 32 D/ST
- 32 kicker candidates

Projection quality
------------------
FULL_ESPN_CLAY: 165 rows with full ESPN/Mike Clay statistical projections.
TAIL_ESTIMATE: 135 deep-player estimates derived from positional market rank and calibrated positional curves.
The latter are intended for late-draft / waiver depth, not false precision.

Practice draft
--------------
Windows:
  run_practice_draft_v031.bat

Direct:
  python fantasy_2026_draft_tracker_v031.py --data fantasy_2026_inputs_v031.json --slot 5 --state practice_01_v031.json

Useful commands:
  p gibbs
  p gibbs; bijan; jamarr; nacua
  rec
  board rb
  dst
  k
  roster
  undo
  find kirk

Files
-----
fantasy_2026_draft_board_v031.xlsx
fantasy_2026_inputs_v031.json
fantasy_2026_engine_v031.py
fantasy_2026_draft_tracker_v031.py
test_fantasy_2026_engine_v031.py
run_practice_draft_v031.bat
