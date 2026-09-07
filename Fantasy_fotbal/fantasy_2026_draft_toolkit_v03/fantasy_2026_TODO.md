# Fantasy Football 2026 — TODO

## DONE — v0.3 calibrated draft foundation (2026-08-30)
- [x] Enrich all 165 projected QB/RB/WR/TE records with league-specific scoring metadata.
- [x] Calibrate yardage-threshold distributions against 2025 observed threshold-game benchmarks (QB pass 300+, RB rush 100+, WR receive 100+), with regularization for sparse roles.
- [x] Integrate expected 300–399 / 400+ passing-game bonuses.
- [x] Integrate expected 100–199 / 200+ rushing-game bonuses.
- [x] Integrate expected 100–199 / 200+ receiving-game bonuses.
- [x] Integrate conservative 40+/50+ passing/rushing/receiving TD priors with explicit caps and low-confidence flag.
- [x] Integrate modeled fumbles-lost expectation.
- [x] Integrate 2025 individual return history for draft-relevant observed returners with conservative 2026 retention.
- [x] Build all-32-team D/ST model including return yards/TD, sacks, INT, FR, defensive TD/safety, blocks, points-allowed and yards-allowed bands.
- [x] Regress volatile D/ST components toward league mean rather than carrying 2025 production forward 1:1.
- [x] Build local Python draft tracker with snake-pick inference, persistent state, fuzzy player lookup, queue recommendations, roster view, undo, D/ST view and next-pick survival heuristic.
- [x] Expand automated test suite: 18/18 PASS.
- [x] Prepare v0.3 workbook payload and updated draft workbook.

## TODO — before final live draft
- [ ] Refresh 2026 injury/depth-chart news immediately before Sep 3 draft.
- [ ] Confirm final 2026 kick/punt return roles; return assignment is the highest-volatility component of custom scoring.
- [ ] Blend one or more independent 2026 projection sets into an ensemble and measure rank stability.
- [ ] Use practice-draft behavior to recalibrate market/ADP assumptions and replacement levels/VOR if this league drafts unusually.
- [ ] Decide final D/ST draft timing after observing practice-draft price; custom D/ST scoring is unusually high but exact seasonal point totals remain uncertain.
- [ ] Add explicit player/team two-point conversion expectation (low-priority, low-frequency scoring item).

## TODO — in-season management
- [ ] `team_state.json`: roster, bench, IR and transaction state.
- [ ] Weekly lineup optimizer for QB/RB/WR/WR-TE/FLEX/DST/K.
- [ ] Waiver evaluator: add/drop pairs, ROS value, weekly value, injury/role changes.
- [ ] Trade evaluator: before/after starting-lineup VOR and ROS distribution.
- [ ] Weekly snapshot archive for reproducibility.

## TODO — personalized player valuation (LOGGED, NOT IMPLEMENTED)
- [ ] **Team-change adjustment:** estimate whether a player's move from his previous NFL team to his current/new team should increase or decrease expected fantasy production.

Proposed future inputs:
- old vs new offensive scheme, pace and pass/run tendency;
- expected depth-chart role, snap share, carries/targets and red-zone share;
- QB quality and style for receivers/RBs;
- offensive-line quality and run/pass blocking;
- target/touch competition from teammates;
- coaching changes and historical usage patterns;
- team scoring expectation and game-script environment;
- return/special-teams role changes;
- uncertainty multiplier for role changes.

Proposed output: a transparent `team_change_adjustment_pts` (and uncertainty interval) applied after the neutral/base projection, with retrospective validation on historical trades/free-agent moves.
