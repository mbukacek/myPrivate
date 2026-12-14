"""Entry point — level 3 (news/soft data): pull the current ESPN injury report into
3_news_espn_global_y.xlsx.

By default writes a review file (injury_log_pending_review.csv) instead of the workbook directly
— soft data needs a human glance before it becomes the record. Pass --auto-approve to skip the
review step and load straight into injury_log.

An unchanged re-confirmation is not written — only a genuine change gets a new row
(support_workbook_io.append_rows_if_changed). Compared: status, injury_type (body part),
expected_return and report_date (ESPN's own timestamp of the news item). 'note' is deliberately
NOT compared — its wording can change run to run without new facts.

Fixed 2026-12-08 (Puka Nacua): until then only status + injury_type were compared and
injury_type held the status word, so a NEW report with an unchanged status ("IR" -> "IR, MCL
surgery, out 4-5 months", 2026-11-22) was silently skipped and the log kept saying "back
mid-December". A new ESPN item now always gets its row (its report_date differs), and players
who drop out of the league feed while their last logged status is not ACTIVE are fetched one by
one from the athlete endpoint (only those on a fantasy roster of our league).

Usage:
    python run_fetch_soft_intel.py
    python run_fetch_soft_intel.py --auto-approve
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from support_ids import build_player_index
from support_schema import get_league_config
from support_sources import fetch_espn_athlete_injury, fetch_espn_injuries, fetch_espn_player_pool, get_espn_credentials
from support_transform import select_injured_missing_from_feed, transform_espn_injuries_to_injury_log
from support_validate import (
    check_allowed_values, check_referential_player_id, get_injury_status_values,
    has_blocking_errors, validate_dataframe,
)
from support_workbook_io import append_rows_if_changed, next_log_id, read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '3_news_espn_global_y'
SOURCE_NAME = 'ESPN site API injuries'
REVIEW_PATH = BASE_DIR / 'season_tools' / 'injury_log_pending_review.csv'


def _injured_missing_from_feed(raw_injuries: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Rows from the athlete endpoint for rostered players with a non-ACTIVE last log entry who are
    missing from today's feed (see module docstring). Network errors per player are reported, not
    fatal."""
    if not path.exists():
        return pd.DataFrame()
    injury_log = read_tab(path, 'injury_log')
    rosters_path = workbook_path(BASE_DIR, '5_roster_espn_league_y')
    rostered = read_tab(rosters_path, 'current_rosters')['player_id'] if rosters_path.exists() else []
    missing = select_injured_missing_from_feed(raw_injuries.get('espn_athlete_id', pd.Series(dtype=str)), injury_log, rostered)
    rows = []
    for player_id in missing:
        try:
            row = fetch_espn_athlete_injury(player_id)
        except Exception as error:  # one player's endpoint failing must not stop the injury refresh
            print(f'[warning] athlete endpoint failed for {player_id}: {error}')
            continue
        if row:
            rows.append(row)
    print(f'{len(missing)} rostered injured player(s) missing from the league feed, {len(rows)} found via the athlete endpoint')
    return pd.DataFrame(rows)


def run(auto_approve: bool) -> None:
    # The injuries feed carries its own ESPN athlete id per row (see support_transform), so this
    # script doesn't strictly need auth — the crosswalk here is only a fallback for the rare row
    # without a direct id. Use it opportunistically when credentials are available, an empty
    # (harmless) index otherwise, rather than hard-requiring ESPN auth for a feed that doesn't.
    swid, espn_s2 = get_espn_credentials()
    if swid and espn_s2:
        league_config = get_league_config()
        player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))
    else:
        player_index = build_player_index(pd.DataFrame(columns=['espn_id', 'full_name', 'team', 'position']))

    raw_injuries = fetch_espn_injuries()

    path = workbook_path(BASE_DIR, WORKBOOK)
    raw_injuries = pd.concat([raw_injuries, _injured_missing_from_feed(raw_injuries, path)], ignore_index=True)
    start_id = next_log_id(path, 'injury_log')
    normalized = transform_espn_injuries_to_injury_log(raw_injuries, player_index, start_id, SOURCE_NAME)

    findings = validate_dataframe(normalized, WORKBOOK, 'injury_log')
    findings += check_referential_player_id(normalized)
    findings += check_allowed_values(normalized, 'status', get_injury_status_values())
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    if not auto_approve:
        normalized.to_csv(REVIEW_PATH, index=False, encoding='utf-8')
        print(f'wrote {len(normalized)} row(s) to {REVIEW_PATH.name} for review — re-run with --auto-approve to load them')
        return

    written = append_rows_if_changed(
        path, WORKBOOK, 'injury_log', normalized,
        key_cols=['player_id'], compare_cols=['status', 'injury_type', 'expected_return', 'report_date'], order_col='report_date',
    )
    print(f'logged {written} genuinely changed row(s) to {path.name}/injury_log (of {len(normalized)} fetched — unchanged re-confirmations skipped)')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch the current ESPN injury report.')
    parser.add_argument('--auto-approve', action='store_true', help='skip the review file and append directly')
    args = parser.parse_args()
    run(args.auto_approve)


if __name__ == '__main__':
    main()
