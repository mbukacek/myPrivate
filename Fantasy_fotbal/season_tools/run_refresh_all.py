"""Entry point — the standard "refresh data, then recompute scoring, then analyze" routine.

Runs, in order, everything that has a genuinely live source worth re-pulling on a normal cadence:
  1. soft intel (injuries) — review file by default; --auto-approve loads it straight in
  2. current rosters
  3. recent transactions (adds/drops/trades)
  4. kicker model (live league scoring settings + the existing historical baseline)
  5. offense/D-ST CTP recompute — offense (QB/RB/WR/TE) now recomputes every run from ESPN's live
     per-player raw-stat projection (2026-09-08 change, see run_update_ctp.py's own docstring);
     only D/ST and a few long-TD/return priors with no live per-player source stay pinned to the
     2026-08-30 engine snapshot. Writes 4_scoring_calc_league_y.xlsx.
  6. this week's raw stat projection (run_fetch_week_proj.py) — writes/updates
     2_proj_espn_global_w_NN.xlsx for whatever NFL week is currently live; the INPUT the next step
     needs.
  7. this week's own CTP (run_build_week_ctp.py) — our simplified weekly recompute (core scoring
     only, no threshold/long-TD bonus — see support_week_ctp_model.py) into
     4_scoring_calc_league_w_NN.xlsx, from step 6's raw stats.
  8. this week's league-scored check (run_fetch_week_score.py) — writes/updates
     4_scoring_external_league_w_NN.xlsx, our only source scored under this league's REAL rules
     rather than ESPN's generic default (see that script's docstring). Run repeatedly through the
     week: its week_score_log tab is the audit trail this was added for (2026-09-09) — a growing
     gap there against step 7's week_ctp is exactly the "is our methodology drifting" signal this
     whole pair of steps exists to catch.

Deliberately NOT included, because there is no live source to refresh them from right now:
  - run_fetch_official_models.py --source engine_json: reads a static local JSON snapshot
    (fantasy_2026_v2.1_sources/fantasy_2026_inputs_v031.json, source_data_as_of=2026-08-30);
    re-running it against the same file just adds duplicate-content rows with a new pulled_at.
    Only worth running by hand when a fresher raw-stat export (--source manual) shows up.
  - run_fetch_hard_stats.py: pulls one COMPLETED historical NFL season (nflverse) — a one-time
    per-season load, not something that changes week to week.

Analysis scripts (run_analyze_team_projections.py) should be run AFTER this, not before, so they
see today's data.

Usage:
    python run_refresh_all.py
    python run_refresh_all.py --auto-approve-soft-intel
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

STEPS = [
    ('soft intel (injuries)', 'run_fetch_soft_intel.py'),
    ('current rosters', 'run_update_rosters.py'),
    ('recent transactions', 'run_fetch_transactions.py'),
    ('kicker model', 'run_build_kicker_model.py'),
    ('offense/D-ST CTP recompute', 'run_update_ctp.py'),
    ('this week\'s raw stat projection', 'run_fetch_week_proj.py'),
    ('this week\'s own CTP', 'run_build_week_ctp.py'),
    ('this week\'s league-scored check', 'run_fetch_week_score.py'),
]


def run(auto_approve_soft_intel: bool) -> None:
    season_tools_dir = Path(__file__).resolve().parent
    for label, script in STEPS:
        args = [sys.executable, str(season_tools_dir / script)]
        if script == 'run_fetch_soft_intel.py' and auto_approve_soft_intel:
            args.append('--auto-approve')
        print(f'--- {label} ({script}) ---')
        result = subprocess.run(args, cwd=season_tools_dir)
        if result.returncode != 0:
            print(f'{script} exited with code {result.returncode} — stopping the routine here.')
            return
    print('--- refresh routine done ---')


def main() -> None:
    parser = argparse.ArgumentParser(description='Refresh all live-sourced data, then recompute scoring models.')
    parser.add_argument('--auto-approve-soft-intel', action='store_true', help='skip the injury_log review step and load it straight in')
    args = parser.parse_args()
    run(args.auto_approve_soft_intel)


if __name__ == '__main__':
    main()
