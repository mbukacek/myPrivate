"""Entry point — level 2 (performance predictions): load external projections into
2_proj_all_global_y.xlsx, plus a derived extract of each source's already-published fantasy total
into 4_scoring_external_general_y.xlsx (see that schema's own docstring — 'general' because it's
confirmed (2026-09-08) to be ESPN's generic PPR default, not this league's real rules).

Three supported sources, picked explicitly via --source (no registry, matching the small fixed set):
  espn_live     live per-player raw-stat breakdown from ESPN's own authenticated API — no manual
                snapshot needed (support_sources.fetch_espn_player_projections). This is the
                default going-forward source; run it as often as you like.
  engine_json   the existing fantasy_2026_v2.1_sources/fantasy_2026_inputs_v031.json per-position
                projection lists (the ESPN Mike Clay snapshot already in the repo, frozen at
                source_data_as_of=2026-08-30 — kept as a fixed historical reference point, not a
                live source).
  manual        a manually exported CSV/XLSX plus a --column-map JSON file mapping its columns to
                this project's names. Must map to at least 'player' and 'team'; any of the 16
                canonical metrics (support_schema.get_stat_metric_columns) it provides should map
                directly to their 'proj_'-prefixed name (e.g. a 'FPTS' column -> 'proj_fantasy_pts_published').
                All three paths resolve player_id through the same ESPN crosswalk, so all three
                need ESPN_SWID/ESPN_S2 (see support_sources.get_espn_credentials).
                example_manual_import.csv / example_manual_import_column_map.json (both in this
                folder) show the expected shape end-to-end — verified to load cleanly.

Write pattern (current-snapshot + changelog, see support_schema.py):
  - projections_current (upsert_snapshot, keyed by player_id+source): always written, every run —
    "what we believe right now" for that source.
  - projections_long (append_rows_if_changed, same key): only gains a new row when the pull
    actually differs from that key's most recent logged entry — an unchanged re-confirmation
    isn't written twice.

Usage:
    python run_fetch_official_models.py --source espn_live
    python run_fetch_official_models.py --source engine_json
    python run_fetch_official_models.py --source manual --path export.csv --column-map map.json \\
        --scoring-format "half-PPR"
    python run_fetch_official_models.py --source manual --path example_manual_import.csv \\
        --column-map example_manual_import_column_map.json --source-name "example"
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from support_ids import build_player_index, resolve_player_ids
from support_schema import get_league_config, get_stat_metric_columns, get_workbook_schema
from support_sources import (
    fetch_espn_player_pool, fetch_espn_player_projections, get_espn_credentials,
    pulled_at_timestamp, read_manual_import,
)
from support_transform import (
    transform_engine_dst_payload_to_projections_long, transform_engine_payload_to_projections_long,
    transform_espn_projections_to_official_model, transform_projections_to_external_general,
)
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows_if_changed, create_workbook, upsert_snapshot, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '2_proj_all_global_y'
EXTERNAL_GENERAL_WORKBOOK = '4_scoring_external_general_y'
ENGINE_JSON_PATH = BASE_DIR / 'fantasy_2026_v2.1_sources' / 'fantasy_2026_inputs_v031.json'
# Exposed as constants (not just argparse defaults) so other scripts — run_analyze_team_projections.py
# picks two specific sources to compare — can reference the exact same source labels without
# duplicating the string.
ENGINE_JSON_SOURCE_NAME = 'ESPN Mike Clay (fantasy_2026_inputs_v031.json)'
ESPN_LIVE_SOURCE_NAME = 'ESPN live API (player.stats projected_breakdown)'
CURRENT_TAB = 'projections_current'
LOG_TAB = 'projections_long'
KEY_COLS = ['player_id', 'source']
COMPARE_COLS = [f'proj_{metric}' for metric in get_stat_metric_columns()] + ['proj_fantasy_pts_published']


def run_espn_live(source_name: str) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    pulled_at = pulled_at_timestamp()
    raw = fetch_espn_player_projections(league_config['league_id'], league_config['season'], swid, espn_s2)
    if len(raw) == 0:
        print('no projections returned — aborting')
        return
    normalized = transform_espn_projections_to_official_model(raw, source_name, pulled_at)
    _validate_and_write(normalized)


def run_engine_json(source_name: str) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    with open(ENGINE_JSON_PATH, encoding='utf-8') as f:
        payload = json.load(f)

    league_config = get_league_config()
    pulled_at = pulled_at_timestamp()
    player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))
    offense_rows = transform_engine_payload_to_projections_long(payload, player_index, source_name, pulled_at)
    dst_rows = transform_engine_dst_payload_to_projections_long(payload, player_index, source_name, pulled_at)
    # D/ST rows' 16 offense-metric proj_ columns are always None (they don't apply to a D/ST
    # unit) — cast them to float64 to match offense_rows' dtype for those same columns, so
    # concatenating an object-dtype all-None column with a numeric one doesn't warn/misinfer.
    metric_columns = [f'proj_{metric}' for metric in get_stat_metric_columns()]
    dst_rows = dst_rows.astype({col: 'float64' for col in metric_columns})
    normalized = pd.concat([offense_rows, dst_rows], ignore_index=True)
    _validate_and_write(normalized)


def run_manual(path: str, column_map_path: str, source_name: str, season: str, scoring_format: str, source_data_as_of: str) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    with open(column_map_path, encoding='utf-8') as f:
        column_map = json.load(f)
    raw = read_manual_import(path, column_map)
    if 'player' not in raw.columns or 'team' not in raw.columns:
        print("manual import's --column-map must map source columns to at least 'player' and 'team' — aborting.")
        return

    league_config = get_league_config()
    player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))
    resolved = resolve_player_ids(raw, player_index, name_col='player', team_col='team')

    # Positions aren't something a manual export can be relied on to carry consistently — fill
    # from the same crosswalk index we just used to resolve player_id.
    position_by_id = player_index.drop_duplicates('player_id').set_index('player_id')['position']

    normalized = resolved.rename(columns={'player': 'player_name'})
    normalized['pos'] = normalized['player_id'].map(position_by_id)
    normalized['source'] = source_name
    normalized['pulled_at'] = pulled_at_timestamp()
    normalized['source_data_as_of'] = source_data_as_of
    normalized['season'] = season
    normalized['scoring_format'] = scoring_format
    normalized = normalized.reindex(columns=get_workbook_schema(WORKBOOK)[CURRENT_TAB]['columns'])
    _validate_and_write(normalized)


def _validate_and_write(normalized: pd.DataFrame) -> None:
    findings = validate_dataframe(normalized, WORKBOOK, CURRENT_TAB)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    out_path = workbook_path(BASE_DIR, WORKBOOK)
    upsert_snapshot(out_path, WORKBOOK, CURRENT_TAB, normalized, key_cols=KEY_COLS)
    logged = append_rows_if_changed(out_path, WORKBOOK, LOG_TAB, normalized, key_cols=KEY_COLS, compare_cols=COMPARE_COLS, order_col='pulled_at')
    print(f'wrote {len(normalized)} row(s) to {out_path.name}/{CURRENT_TAB}, logged {logged} changed row(s) to {LOG_TAB}')

    external_general_rows = transform_projections_to_external_general(normalized)
    if len(external_general_rows) > 0:
        external_general_path = workbook_path(BASE_DIR, EXTERNAL_GENERAL_WORKBOOK)
        if not external_general_path.exists():
            create_workbook(external_general_path, EXTERNAL_GENERAL_WORKBOOK)
        external_written = upsert_snapshot(external_general_path, EXTERNAL_GENERAL_WORKBOOK, 'external_general_current', external_general_rows, key_cols=KEY_COLS)
        print(f'wrote {external_written} row(s) to {external_general_path.name}/external_general_current')


def main() -> None:
    parser = argparse.ArgumentParser(description='Load official projections into 2_proj_all_global_y.xlsx.')
    parser.add_argument('--source', choices=['espn_live', 'engine_json', 'manual'], required=True)
    parser.add_argument('--source-name', default=None, help='label stored in the source column')
    parser.add_argument('--path', default=None, help='manual source only: path to the exported CSV/XLSX')
    parser.add_argument('--column-map', default=None, help='manual source only: path to a JSON column-map file')
    parser.add_argument('--season', default=None, help='manual source only: defaults to the current league season')
    parser.add_argument('--scoring-format', default='unknown', help='manual source only: e.g. "PPR", "half-PPR"')
    parser.add_argument('--source-data-as-of', default=None, help="manual source only: the export's own vintage/date (e.g. '2026-09-05'); defaults to today if the source doesn't say")
    args = parser.parse_args()

    if args.source == 'espn_live':
        run_espn_live(args.source_name or ESPN_LIVE_SOURCE_NAME)
    elif args.source == 'engine_json':
        run_engine_json(args.source_name or ENGINE_JSON_SOURCE_NAME)
    elif args.source == 'manual':
        if not args.path or not args.column_map:
            raise SystemExit('--source manual requires --path and --column-map')
        season = args.season or str(get_league_config()['season'])
        source_data_as_of = args.source_data_as_of or pulled_at_timestamp()[:10]
        run_manual(args.path, args.column_map, args.source_name or 'manual import', season, args.scoring_format, source_data_as_of)
    else:
        raise SystemExit(f'unknown source: {args.source}')


if __name__ == '__main__':
    main()
