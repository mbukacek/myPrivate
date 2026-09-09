"""Entry point — level 3 (news/soft data): pull the current ESPN injury report into
3_news_espn_global_y.xlsx.

By default writes a review file (injury_log_pending_review.csv) instead of the workbook directly
— soft data needs a human glance before it becomes the record. Pass --auto-approve to skip the
review step and load straight into injury_log.

An unchanged re-confirmation (same status + injury_type as that player's most recent logged
entry) is not written — only a genuine change gets a new row (support_workbook_io.
append_rows_if_changed). 'note' is deliberately NOT part of the comparison: ESPN's beat-reporter
blurb text often gets reworded run to run even when the material fact (status) hasn't changed,
and logging that as a "change" would defeat the point of the gate.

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
from support_sources import fetch_espn_injuries, fetch_espn_player_pool, get_espn_credentials
from support_transform import transform_espn_injuries_to_injury_log
from support_validate import (
    check_allowed_values, check_referential_player_id, get_injury_status_values,
    has_blocking_errors, validate_dataframe,
)
from support_workbook_io import append_rows_if_changed, next_log_id, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '3_news_espn_global_y'
SOURCE_NAME = 'ESPN site API injuries'
REVIEW_PATH = BASE_DIR / 'season_tools' / 'injury_log_pending_review.csv'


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
        key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
    )
    print(f'logged {written} genuinely changed row(s) to {path.name}/injury_log (of {len(normalized)} fetched — unchanged re-confirmations skipped)')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch the current ESPN injury report.')
    parser.add_argument('--auto-approve', action='store_true', help='skip the review file and append directly')
    args = parser.parse_args()
    run(args.auto_approve)


if __name__ == '__main__':
    main()
