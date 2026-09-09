"""Entry point — vrstva 4 (scoring models): recompute ctp_our_league from LIVE per-player inputs.

Offense (QB/RB/WR/TE) core stats now come from ESPN's own live per-player raw-stat projection
(support_sources.fetch_espn_player_projections) every time this script runs, not from the frozen
2026-08-30 fantasy_2026_inputs_v031.json snapshot — see support_offense_model.py for how the live
pull is reshaped to feed fantasy_2026_engine_v031.py's scoring functions unchanged, and for exactly
which piece (long-TD rate) still comes from that snapshot because there is no live per-player
source for it. Fumbles AND return production (kickoff/punt return yards+TDs, added 2026-09-09
after KaVontae Turpin's CTP turned up sitting at 45.2 when it should have been near 250) are both
scored from ESPN's own live per-player numbers instead. Reuses fantasy_2026_engine_v031.py (fantasy_2026_v2.1_sources/)
rather than re-deriving the CTP math — that engine's lognormal threshold model is exactly what
FANTASY_2026_LIVE_DRAFT_v2.1.md warns is easy to get subtly wrong, and it is already the project's
own oracle (test_engine.py, 15/15 tests). This is the one script in season_tools that deliberately
imports across into the draft toolchain; nothing else here depends on it, keeping the two
toolchains otherwise decoupled.

D/ST is NOT part of this live switch — build_dst_ctp still reads payload['dst_2025'], a full
regression-based team-defense model calibrated once on the 2025 season; there's no live per-team
equivalent yet (see SEASON_TOOLS_HANDOVER.md §9's "no team scoring model" item), so D/ST stays
pinned to the 2026-08-30 vintage until that gets built separately.

Known simplification: the engine folds the threshold-game bonus and the long-TD/fumble/return
bonus into one league_specific_bonus_pts_calc; splitting them into separate thr_bonus/mat_bonus
columns the way PLAYER MASTER does would mean calling recompute_league_specific() per row
instead of all_offense(). For this first pass thr_bonus carries the combined figure and
mat_bonus is 0 — ctp_base/ctp themselves are unaffected, only the two-column breakdown is coarser.

league_scoring_rules is sourced live (fetch_espn_league_scoring_settings), not from
fantasy_2026_inputs_v031.json's own partial 'league.scoring' dict (~20 categories) — the live
pull has the complete, authoritative set (85+ categories including every D/ST band and kicker
distance band), confirmed 2026-09-08 while building the kicker model, which needed those exact
rules and found the JSON's own copy didn't have them at all.

Every offense row written here carries a source_data_as_of that names both vintages in play (live
pull date for core stats/fumbles/returns, 2026-08-30 for the carried-forward long-TD-rate prior) —
D/ST rows keep the old single-vintage label (payload['as_of']), since nothing about them changed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / 'fantasy_2026_v2.1_sources'))
from fantasy_2026_engine_v031 import all_offense, build_dst_board, load_inputs  # noqa: E402

from run_fetch_official_models import ESPN_LIVE_SOURCE_NAME
from support_ids import build_player_index, normalize_team
from support_offense_model import build_live_offense_payload, fumble_points_per_lost, return_points_per_unit
from support_schema import get_league_config
from support_sources import (
    fetch_espn_league_scoring_settings, fetch_espn_player_pool, fetch_espn_player_projections,
    get_espn_credentials, pulled_at_timestamp,
)
from support_transform import (
    transform_espn_projections_to_official_model, transform_espn_scoring_settings_to_rules,
    transform_espn_scoring_settings_to_rules_log,
)
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows_if_changed, next_log_id, replace_snapshot, upsert_snapshot, workbook_path

WORKBOOK = '4_scoring_calc_league_y'
ENGINE_JSON_PATH = BASE_DIR / 'fantasy_2026_v2.1_sources' / 'fantasy_2026_inputs_v031.json'
SCORING_SETTINGS_SOURCE_NAME = 'ESPN league.settings.scoring_format (live)'
OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')


def build_ctp_our_league(live_payload: dict, season: str, as_of_date: str, source_data_as_of: str) -> pd.DataFrame:
    """live_payload: support_offense_model.build_live_offense_payload's output — already carries
    player_id straight from the live pull (ESPN's own athlete id), so no separate name-based
    resolution step is needed here the way the old engine_json path required."""
    board = all_offense(live_payload)

    rows = []
    for board_row in board.to_dict('records'):
        rows.append({
            'player_id': board_row['player_id'],
            'player_name': board_row['player'],
            'pos': board_row['pos'],
            'team': board_row['team'],
            'season': season,
            'core': board_row['custom_core_pts_calc'],
            'thr_bonus': board_row['league_specific_bonus_pts_calc'],
            'mat_bonus': 0.0,
            'ctp_base': board_row['custom_total_pts_calc'],
            'delta_team_pct': 0.0, 'delta_sos_pct': 0.0, 'delta_usage_pct': 0.0, 'delta_manual': 0.0,
            'ctp': round(board_row['custom_total_pts_calc'], 1),
            'quality': 'CTP_LIVE_HYBRID',
            'source_data_as_of': source_data_as_of,
            'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)


def build_dst_ctp(payload: dict, player_index: pd.DataFrame, season: str, as_of_date: str, source_data_as_of: str) -> pd.DataFrame:
    """D/ST rows for ctp_our_league, via the engine's own build_dst_board (ranks/market-gap on
    top of dst_2025's precomputed custom_total_pts — same source data run_fetch_official_models.py
    reads directly, this just goes through the engine's board builder for its ranking columns).

    dst_2025's custom_components has 4 parts (counting/return/pa_band/ya_band), not the 2 the
    offense split uses — mapped here as core=counting_pts, thr_bonus=return_pts (the dominant
    piece, per FANTASY_2026_LIVE_DRAFT_v2.1.md §8.3), mat_bonus=pa_band_pts+ya_band_pts, so the
    three still sum to ctp_base like the offense rows do, just split differently.
    """
    board = build_dst_board(payload)
    dst_index = player_index[player_index['position'] == 'D/ST'].drop_duplicates('team_key')
    id_by_team = dst_index.set_index('team_key')['player_id']
    name_by_team = dst_index.set_index('team_key')['full_name']

    rows = []
    for board_row in board.to_dict('records'):
        # normalize_team, not a bare .strip().upper(): the engine JSON's dst_2025 spells
        # Jacksonville 'JAC', but player_index (support_ids.build_player_index) always
        # normalizes to 'JAX' — a bare uppercase left Jaguars D/ST perpetually UNRESOLVED (found
        # 2026-09-09 via a blank cell in player_scoring_analysis.xlsx's season sheet).
        team_key = normalize_team(board_row['team'].strip().upper())
        player_id = id_by_team.get(team_key)
        components = board_row.get('custom_components', {})
        rows.append({
            'player_id': player_id if player_id is not None else f'UNRESOLVED::{team_key}',
            'player_name': name_by_team.get(team_key, f"{board_row.get('team_name', board_row['team'])} D/ST"),
            'pos': 'D/ST',
            'team': board_row['team'],
            'season': season,
            'core': components.get('counting_pts'),
            'thr_bonus': components.get('return_pts'),
            'mat_bonus': (components.get('pa_band_pts') or 0) + (components.get('ya_band_pts') or 0),
            'ctp_base': board_row['custom_total_pts'],
            'delta_team_pct': 0.0, 'delta_sos_pct': 0.0, 'delta_usage_pct': 0.0, 'delta_manual': 0.0,
            'ctp': round(board_row['custom_total_pts'], 1),
            'quality': 'DST_CUSTOM_MODEL',
            'source_data_as_of': source_data_as_of,
            'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)


def run(as_of_date: str) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    payload = load_inputs(ENGINE_JSON_PATH)  # still the source for D/ST, league_specific_model config, and offense priors
    season = payload.get('as_of', '')[:4]
    dst_source_data_as_of = payload.get('as_of')
    league_config = get_league_config()
    player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))

    raw_scoring_settings = fetch_espn_league_scoring_settings(league_config['league_id'], league_config['season'], swid, espn_s2)
    scoring_pulled_at = pulled_at_timestamp()
    scoring_rules = transform_espn_scoring_settings_to_rules(raw_scoring_settings, SCORING_SETTINGS_SOURCE_NAME, scoring_pulled_at)

    raw_live_projections = fetch_espn_player_projections(league_config['league_id'], league_config['season'], swid, espn_s2)
    live_projections = transform_espn_projections_to_official_model(raw_live_projections, ESPN_LIVE_SOURCE_NAME, scoring_pulled_at)
    live_offense = live_projections[live_projections['pos'].isin(OFFENSE_POSITIONS)]
    fumble_point_value = fumble_points_per_lost(raw_scoring_settings)
    return_point_rates = return_points_per_unit(raw_scoring_settings)
    live_payload = build_live_offense_payload(live_offense, payload, fumble_point_value, return_point_rates)
    offense_source_data_as_of = f"ESPN live {scoring_pulled_at[:10]} (core stats); engine {dst_source_data_as_of} snapshot (long-TD/return priors)"

    offense_ctp_rows = build_ctp_our_league(live_payload, season, as_of_date, offense_source_data_as_of)
    dst_ctp_rows = build_dst_ctp(payload, player_index, season, as_of_date, dst_source_data_as_of)
    ctp_rows = pd.concat([offense_ctp_rows, dst_ctp_rows], ignore_index=True)

    findings = validate_dataframe(scoring_rules, WORKBOOK, 'league_scoring_rules')
    findings += validate_dataframe(ctp_rows, WORKBOOK, 'ctp_our_league')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    path = workbook_path(BASE_DIR, WORKBOOK)
    replace_snapshot(path, WORKBOOK, 'league_scoring_rules', scoring_rules)
    start_id = next_log_id(path, 'league_scoring_rules_log')
    rules_log = transform_espn_scoring_settings_to_rules_log(raw_scoring_settings, start_id, scoring_pulled_at, SCORING_SETTINGS_SOURCE_NAME)
    logged = append_rows_if_changed(path, WORKBOOK, 'league_scoring_rules_log', rules_log, key_cols=['rule_name'], compare_cols=['value'], order_col='pulled_at')
    # ctp_our_league is a pure snapshot now (vrstva 5: latest + timestamp only, no history kept
    # here — any past version is reproducible from vrstva 2's changelog instead). upsert_snapshot,
    # not replace_snapshot: run_build_kicker_model.py writes K rows into this same tab separately,
    # and a wholesale replace from here would wipe those out.
    written = upsert_snapshot(path, WORKBOOK, 'ctp_our_league', ctp_rows, key_cols=['player_id'])
    print(f'wrote {written} row(s) to {path.name}/ctp_our_league, logged {logged} scoring-rule change(s), refreshed league_scoring_rules')


def main() -> None:
    run(pulled_at_timestamp()[:10])


if __name__ == '__main__':
    main()
