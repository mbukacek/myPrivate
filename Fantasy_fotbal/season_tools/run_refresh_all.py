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
  9. actual week stats (run_fetch_week_stats.py, added 2026-09-14) — the whole pool's real stat
     lines and ESPN's actual totals, current + previous week (1_stats_espn_global_w_NN.xlsx,
     4_scoring_external_league_w_NN.xlsx).
 10. our score of the actual week (run_build_week_actual_score.py) — exact league scoring of
     step 9, reconciled against ESPN (4_scoring_calc_league_w_NN.xlsx/week_actual_calc).
 11. lineups + matchup schedule (run_fetch_week_lineups.py) — starters/bench per team per week.
 12. nflverse stats + usage for the CURRENT season (run_fetch_hard_stats.py --season <league
     season>) — snap shares/target share for the week review.
 6b. ESPN projections of EVERY remaining week (run_fetch_future_proj.py, added 2026-10-06) — pool_proj_future in
     the current week's 2_proj file; the schedule-aware base of the rest-of-season fantasy projection (A_player_card).
 13. nflverse play-by-play for the CURRENT season (run_fetch_pbp.py, added 2026-10-06) — every play,
     full CSV snapshot replaced on each run (1_stats_nflverse_pbp_y_<season>.csv); the base for
     per-carry / air-yards / return / kick analyses (A_player_card).
Step 6 now also logs the whole pool's projection history for the current and next week — the
"last estimate before kickoff" run_analyze_week_review.py compares reality against is only as
good as how often this routine ran before the games.

Deliberately NOT included, because there is no live source to refresh them from right now:
  - run_fetch_official_models.py --source engine_json: reads a static local JSON snapshot
    (fantasy_2026_v2.1_sources/fantasy_2026_inputs_v031.json, source_data_as_of=2026-08-30);
    re-running it against the same file just adds duplicate-content rows with a new pulled_at.
    Only worth running by hand when a fresher raw-stat export (--source manual) shows up.
  - run_fetch_hard_stats.py for PAST seasons: a completed season is a one-time load.

Analysis scripts (run_analyze_team_projections.py, run_analyze_week_review.py) should be run
AFTER this, not before, so they see today's data.

Usage:
    python run_refresh_all.py
    python run_refresh_all.py --auto-approve-soft-intel
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from support_schema import get_league_config


def get_steps() -> list:
    """(label, script, extra args) in run order."""
    return [
        ('soft intel (injuries)', 'run_fetch_soft_intel.py', []),
        ('current rosters', 'run_update_rosters.py', []),
        ('recent transactions', 'run_fetch_transactions.py', []),
        ('kicker model', 'run_build_kicker_model.py', []),
        ('offense/D-ST CTP recompute', 'run_update_ctp.py', []),
        ('weekly raw stat projections + estimate history', 'run_fetch_week_proj.py', []),
        ('ESPN projections of every remaining week', 'run_fetch_future_proj.py', []),
        ('team betting lines (market cross-check)', 'run_fetch_market_lines.py', []),
        ('this week\'s own CTP', 'run_build_week_ctp.py', []),
        ('this week\'s league-scored check', 'run_fetch_week_score.py', []),
        ('actual week stats', 'run_fetch_week_stats.py', []),
        ('our score of the actual week', 'run_build_week_actual_score.py', []),
        ('lineups + matchup schedule', 'run_fetch_week_lineups.py', []),
        ('nflverse stats + usage, current season', 'run_fetch_hard_stats.py', ['--season', str(get_league_config()['season'])]),
        ('nflverse play-by-play, current season', 'run_fetch_pbp.py', ['--season', str(get_league_config()['season'])]),
    ]


def run(auto_approve_soft_intel: bool) -> None:
    season_tools_dir = Path(__file__).resolve().parent
    for label, script, extra_args in get_steps():
        args = [sys.executable, str(season_tools_dir / script)] + extra_args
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
