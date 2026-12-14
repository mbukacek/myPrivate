"""Normalize each source's raw shape into a target workbook tab's schema.

One function per (source -> tab) pair. Each takes the source's raw data plus the player_id
index (support_ids.build_player_index) and returns a DataFrame whose columns already match
support_schema.get_workbook_schema(workbook)[tab]['columns'] — ready for
support_workbook_io.append_rows/replace_snapshot.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
from espn_api.football.constant import PLAYER_STATS_MAP

from support_ids import resolve_player_ids
from support_schema import get_espn_week_identity_columns, get_stat_metric_columns, get_week_extra_stat_columns, get_workbook_schema
from support_workbook_io import is_missing_value


def crosswalk_espn_ids(raw_stats: pd.DataFrame, nflverse_players: pd.DataFrame, player_index: pd.DataFrame, team_col: str) -> pd.Series:
    """ESPN player_id for every row of nflverse stats (aligned to raw_stats' index): exact through nflverse's own
    players.csv (gsis_id -> espn_id) first, and only the rows that crosswalk cannot map through the name/team resolver.
    The name resolver alone misses spelling differences (nflverse 'Josh Palmer' vs ESPN 'Joshua Palmer' came out as
    UNRESOLVED::joshpalmer|BUF, 2026-10-06) — and every join on player_id downstream silently lost him."""
    espn_by_gsis = {row['gsis_id']: _normalize_espn_id(row['espn_id']) for _, row in nflverse_players.iterrows() if not is_missing_value(row['gsis_id'])}
    ids = raw_stats['player_id'].map(espn_by_gsis)
    unmatched = raw_stats[ids.isna()]
    if len(unmatched) > 0:
        ids = ids.copy()
        ids.loc[unmatched.index] = resolve_player_ids(unmatched, player_index, name_col='player_display_name', team_col=team_col)['player_id'].values
    return ids


def transform_nflverse_to_player_stats_weekly(
    raw_stats: pd.DataFrame, player_index: pd.DataFrame, source_name: str, pulled_at: str,
    nflverse_players: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """nflverse weekly player stats (support_sources.fetch_nflverse_player_stats) -> player_stats_weekly.

    Reads both nflverse column vintages: the stats_player release (2026-09 onward: team,
    passing_interceptions, sacks_suffered, kickoff/punt_return_yards) and the retired
    player_stats.csv (recent_team, interceptions, sacks) — see support_sources'
    NFLVERSE_PLAYER_STATS_URL_TEMPLATE for the move.

    player_id: with `nflverse_players` (players.csv) and the gsis player_id column present, the exact crosswalk
    first and the name resolver only as a fallback (crosswalk_espn_ids); without them the name resolver alone.
    """
    team_col = 'team' if 'team' in raw_stats.columns else 'recent_team'
    if nflverse_players is not None and 'player_id' in raw_stats.columns:
        resolved = raw_stats.reset_index(drop=True).copy()
        resolved['player_id'] = crosswalk_espn_ids(resolved, nflverse_players, player_index, team_col).values
    else:
        resolved = resolve_player_ids(raw_stats, player_index, name_col='player_display_name', team_col=team_col)
    has_return_columns = 'kickoff_return_yards' in raw_stats.columns or 'punt_return_yards' in raw_stats.columns

    rows = []
    for _, source_row in resolved.iterrows():
        fumbles_lost = (
            _number_or_zero(source_row.get('sack_fumbles_lost'))
            + _number_or_zero(source_row.get('rushing_fumbles_lost'))
            + _number_or_zero(source_row.get('receiving_fumbles_lost'))
        )
        return_yd = None
        if has_return_columns:
            return_yd = _number_or_zero(source_row.get('kickoff_return_yards')) + _number_or_zero(source_row.get('punt_return_yards'))
        rows.append({
            'player_id': source_row['player_id'],
            'player_name': source_row['player_display_name'],
            'pos': source_row['position'],
            'team': source_row[team_col],
            'season': int(source_row['season']),
            'week': int(source_row['week']),
            'pass_att': source_row.get('attempts'),
            'pass_cmp': source_row.get('completions'),
            'pass_yd': source_row.get('passing_yards'),
            'pass_td': source_row.get('passing_tds'),
            'interceptions': _first_present(source_row, ('passing_interceptions', 'interceptions')),
            'sacks': _first_present(source_row, ('sacks_suffered', 'sacks')),
            'rush_att': source_row.get('carries'),
            'rush_yd': source_row.get('rushing_yards'),
            'rush_td': source_row.get('rushing_tds'),
            'targets': source_row.get('targets'),
            'rec': source_row.get('receptions'),
            'rec_yd': source_row.get('receiving_yards'),
            'rec_td': source_row.get('receiving_tds'),
            'fumbles_lost': fumbles_lost,
            'return_yd': return_yd,
            # nflverse only has special_teams_tds, which also counts blocked-kick/fumble TDs on
            # special teams — not the same thing as a return TD, so left blank rather than guessed.
            'return_td': None,
            'source': source_name,
            'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def _number_or_zero(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def _first_present(source_row: pd.Series, candidate_cols: tuple):
    """The first of candidate_cols the row actually carries (the column-name vintage it came from)."""
    for col in candidate_cols:
        if col in source_row.index:
            return source_row[col]
    return None


def _clean_text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == '':
        return None
    return str(value).strip()


def _join_notes(short, long):
    """'short || long' — the long comment only when it adds something (ESPN often repeats the
    status word, e.g. short = long = 'out')."""
    short, long = _clean_text(short), _clean_text(long)
    if long and long != short:
        return f'{short} || {long}' if short else long
    return short


def select_injured_missing_from_feed(feed_ids, injury_log: pd.DataFrame, rostered_ids) -> list:
    """Rostered (fantasy league) players whose most recent injury_log status is NOT 'ACTIVE' but who
    are absent from today's ESPN league injury feed — the feed drops players silently (Puka Nacua
    after his 2026-11-22 MCL surgery), so for these the athlete endpoint must be asked directly.
    Returns their player_ids as strings, sorted."""
    if injury_log is None or len(injury_log) == 0:
        return []
    log = injury_log.dropna(subset=['player_id']).assign(player_id=lambda f: f['player_id'].astype(str).str.split('.').str[0])
    latest = log.sort_values('report_date').drop_duplicates('player_id', keep='last')
    not_active = set(latest.loc[latest['status'].astype(str).str.upper() != 'ACTIVE', 'player_id'])
    feed = {str(i) for i in feed_ids if i}
    rostered = {str(i) for i in rostered_ids}
    return sorted((not_active & rostered) - feed)


def transform_espn_injuries_to_injury_log(
    raw_injuries: pd.DataFrame, player_index: pd.DataFrame, start_log_id: int, source_name: str,
) -> pd.DataFrame:
    """ESPN injuries feed (support_sources.fetch_espn_injuries) -> injury_log rows to append.

    fetch_espn_injuries already extracts a real ESPN athlete id per row (parsed straight out of
    ESPN's own player-card link) — that is used directly as player_id, which is far more
    complete than resolving through the Sleeper crosswalk (Sleeper's own espn_id field only
    covers roughly half of active players, missing even clear starters like Trey McBride).
    The Sleeper-based resolver is only a fallback for the rare row without an extracted id.

    Since 2026-12-08 expected_return carries ESPN's own return date (details.returnDate) and note
    joins the short and the long comment (' || '), so the material news ("out for the season",
    "4-5 months after surgery") is not lost when only the long comment states it.
    """
    fallback_resolved = resolve_player_ids(raw_injuries, player_index, name_col='player_name', team_col='team')

    rows = []
    next_id = start_log_id
    for (_, source_row), (_, fallback_row) in zip(raw_injuries.iterrows(), fallback_resolved.iterrows()):
        direct_id = str(source_row.get('espn_athlete_id') or '')
        player_id = direct_id if direct_id else fallback_row['player_id']
        rows.append({
            'log_id': next_id,
            'player_id': player_id,
            'player_name': source_row['player_name'],
            'team': source_row['team'],
            'report_date': source_row.get('report_date'),
            'status': (source_row.get('status') or '').upper() or None,
            'injury_type': source_row.get('injury_type'),
            'expected_return': _clean_text(source_row.get('expected_return')),
            'source': source_name,
            'note': _join_notes(source_row.get('note'), source_row.get('long_note')),
        })
        next_id += 1
    return pd.DataFrame(rows)


def _projection_records_with_position(payload: dict) -> list:
    """Flatten payload's per-position projection lists into one list of (record, pos) pairs."""
    records = []
    for pos, key in (('QB', 'qb_projections'), ('RB', 'rb_projections'), ('WR', 'wr_projections'), ('TE', 'te_projections')):
        for record in payload.get(key, []):
            records.append((record, pos))
    return records


def transform_engine_payload_to_projections_long(
    payload: dict, player_index: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """fantasy_2026_inputs_v031.json's per-position projection lists -> projections_long rows."""
    records_with_pos = _projection_records_with_position(payload)
    raw = pd.DataFrame([{'player': record['player'], 'team': record['team']} for record, _ in records_with_pos])
    resolved = resolve_player_ids(raw, player_index, name_col='player', team_col='team')

    # Our canonical metric name -> the engine JSON's own field name, for the fields it actually
    # carries at this raw level. fumbles_lost/return_yd/return_td live deeper (league_specific
    # priors, not broken out per-metric there) so they stay blank here rather than guessed at.
    metric_to_engine_key = {
        'pass_att': 'pass_att', 'pass_cmp': 'comp', 'pass_yd': 'pass_yd', 'pass_td': 'pass_td',
        'interceptions': 'int', 'sacks': 'sacks',
        'rush_att': 'rush_att', 'rush_yd': 'rush_yd', 'rush_td': 'rush_td',
        'targets': 'targets', 'rec': 'rec', 'rec_yd': 'rec_yd', 'rec_td': 'rec_td',
    }

    rows = []
    for (record, pos), (_, resolved_row) in zip(records_with_pos, resolved.iterrows()):
        row = {
            'player_id': resolved_row['player_id'],
            'player_name': record['player'],
            'pos': pos,
            'team': record['team'],
            'source': source_name,
            'season': payload.get('as_of', '')[:4],
            'pulled_at': pulled_at,
            'source_data_as_of': payload.get('as_of'),
            # Confirmed 2026-09-09 across the full offense pool (0.7pt median error) that
            # espn_proj_ffpt is ESPN's PUBLIC DEFAULT PPR total — corrects an earlier label here
            # ('ESPN non-PPR') that had this backwards. Still NOT this league's own rules.
            'scoring_format': 'ESPN PPR (public default)',
        }
        for metric in get_stat_metric_columns():
            engine_key = metric_to_engine_key.get(metric)
            row[f'proj_{metric}'] = record.get(engine_key) if engine_key else None
        row['proj_fantasy_pts_published'] = record.get('espn_proj_ffpt')
        row['quality'] = record.get('projection_quality')
        rows.append(row)
    return pd.DataFrame(rows)


def transform_engine_dst_payload_to_projections_long(
    payload: dict, player_index: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """fantasy_2026_inputs_v031.json's dst_2025 list -> projections_long rows.

    dst_2025 already carries a precomputed custom_total_pts per team (see
    fantasy_2026_engine_v031.build_dst_board — that function adds ranks on top of the same
    number, but the point total itself is already sitting in the raw JSON, no engine call
    needed). The 16 offense metric columns don't apply to a defense/special-teams unit, so they
    stay blank here; only proj_fantasy_pts_published carries a real number for D/ST rows.
    D/ST has no per-play stat line in nflverse/Sleeper, so its player_id can only come from the
    ESPN crosswalk — resolved here by team abbreviation (player_index position=='D/ST'), not by
    the generic name/team resolver (an ESPN D/ST 'name' like '49ers D/ST' won't fuzzy-match the
    JSON's plain team_name).
    """
    dst_index = player_index[player_index['position'] == 'D/ST'].drop_duplicates('team_key')
    id_by_team = dst_index.set_index('team_key')['player_id']
    name_by_team = dst_index.set_index('team_key')['full_name']

    rows = []
    for record in payload.get('dst_2025', []):
        team_key = record['team'].strip().upper()
        player_id = id_by_team.get(team_key)
        row = {
            'player_id': player_id if player_id is not None else f'UNRESOLVED::{team_key}',
            'player_name': name_by_team.get(team_key, f"{record.get('team_name', record['team'])} D/ST"),
            'pos': 'D/ST',
            'team': record['team'],
            'source': source_name,
            'season': payload.get('as_of', '')[:4],
            'pulled_at': pulled_at,
            'source_data_as_of': payload.get('as_of'),
            # NOT an ESPN ruleset at all — custom_total_pts is OUR OWN D/ST model's output
            # (fantasy_2026_engine_v031.build_dst_board), already scored under this league's real
            # rules (quality='DST_CUSTOM_MODEL' below). Corrects an earlier 'ESPN non-PPR' label
            # here that was wrong on two counts: wrong ruleset AND wrong attribution.
            'scoring_format': 'our custom D/ST model (already league-scored)',
        }
        for metric in get_stat_metric_columns():
            row[f'proj_{metric}'] = None
        row['proj_fantasy_pts_published'] = record.get('custom_total_pts')
        row['quality'] = 'DST_CUSTOM_MODEL'
        rows.append(row)
    return pd.DataFrame(rows)


def transform_nflverse_kicking_to_hard_stats(
    raw_kicking: pd.DataFrame, player_index: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """nflverse season-aggregated kicking stats (support_sources.fetch_nflverse_kicking_stats) ->
    kicker_stats_season. Distance bands collapsed from nflverse's finer 0-19/20-29/30-39 split
    down to 0-39/40-49/50+ — the only breakpoints this league's actual scoring rules distinguish
    (see support_kicker_model.get_espn_kicker_scoring_map).
    """
    resolved = resolve_player_ids(raw_kicking, player_index, name_col='player_display_name', team_col='team')

    rows = []
    for _, source_row in resolved.iterrows():
        rows.append({
            'player_id': source_row['player_id'],
            'player_name': source_row['player_display_name'],
            'team': source_row['team'],
            'season': int(source_row['season']),
            'games': source_row.get('games'),
            'fg_att': source_row.get('fg_att'),
            'fg_made': source_row.get('fg_made'),
            'fg_made_0_39': (source_row.get('fg_made_0_19') or 0) + (source_row.get('fg_made_20_29') or 0) + (source_row.get('fg_made_30_39') or 0),
            'fg_made_40_49': source_row.get('fg_made_40_49') or 0,
            'fg_made_50_plus': (source_row.get('fg_made_50_59') or 0) + (source_row.get('fg_made_60_') or 0),
            'fg_missed_0_39': (source_row.get('fg_missed_0_19') or 0) + (source_row.get('fg_missed_20_29') or 0) + (source_row.get('fg_missed_30_39') or 0),
            'fg_missed_40_49': source_row.get('fg_missed_40_49') or 0,
            'fg_missed_50_plus': (source_row.get('fg_missed_50_59') or 0) + (source_row.get('fg_missed_60_') or 0),
            'pat_att': source_row.get('pat_att'),
            'pat_made': source_row.get('pat_made'),
            'pat_missed': source_row.get('pat_missed'),
            'source': source_name,
            'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def transform_week_box_score_to_proj(raw_week_scores: pd.DataFrame, week: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_league_scored_week_projection's raw per-player rows (identifying
    fields plus the flattened weekly projected_breakdown) -> 2_proj_espn_global_w_<week>.xlsx/
    week_proj_current or week_proj_log rows.

    Unlike transform_espn_projections_to_official_model's season version, NO games_target scaling
    here — this breakdown is already a single week's projection, not a per-game rate that needs
    multiplying out to a season. D/ST isn't handled specially here the way the season transform
    does: box_scores' lineups are offense-only for this project's purposes (D/ST doesn't feed
    4_scoring_calc_league_w_<week>.xlsx, see run_build_week_ctp.py), so any D/ST row present just
    gets all-None proj_ metrics like a skill player with an empty breakdown would.
    """
    metric_to_espn_key = _espn_stat_metric_key_map()
    rows = []
    for _, source_row in raw_week_scores.iterrows():
        row = {
            'player_id': source_row['player_id'], 'player_name': source_row['player_name'],
            'pos': source_row['pos'], 'nfl_team': source_row['nfl_team'], 'team': source_row['team'],
            'week': week, 'slot': source_row['slot'],
        }
        for metric in get_stat_metric_columns():
            espn_key = metric_to_espn_key.get(metric)
            row[f'proj_{metric}'] = source_row.get(espn_key) if espn_key else None
        # Same combined kickoff+punt return handling as the season transform above — see that
        # function's own comment for why this is scoring-correct for this league specifically.
        row['proj_return_yd'] = (source_row.get('kickoffReturnYards') or 0) + (source_row.get('puntReturnYards') or 0)
        row['proj_return_td'] = (source_row.get('kickoffReturnTouchdowns') or 0) + (source_row.get('puntReturnTouchdowns') or 0)
        row['proj_fantasy_pts_published'] = source_row.get('week_score_pts')
        row['source_data_as_of'] = pulled_at[:10]
        row['pulled_at'] = pulled_at
        row['source'] = source_name
        rows.append(row)
    return pd.DataFrame(rows)


def transform_week_box_score_to_proj_log(raw_week_scores: pd.DataFrame, week: int, start_log_id: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """Same source/shape as transform_week_box_score_to_proj, for week_proj_log instead (adds
    log_id) — the audit trail for the RAW STAT inputs, one level below week_score_log's audit of
    the final published total."""
    current_shape = transform_week_box_score_to_proj(raw_week_scores, week, source_name, pulled_at)
    if len(current_shape) == 0:
        return current_shape
    current_shape.insert(0, 'log_id', range(start_log_id, start_log_id + len(current_shape)))
    return current_shape


def transform_espn_week_market_lines_to_current(raw_lines: pd.DataFrame, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.parse_espn_week_market_lines's raw per-team rows -> 2_proj_espn_global_w_
    <week>.xlsx/market_lines_current or market_lines_log rows (the write primitive reindexes to
    the schema's column order, so this just adds the three provenance columns every source tab
    carries).

    This is a genuinely INDEPENDENT projection source from everything else in this file:
    implied_team_points comes from a sportsbook's market price (over/under + spread), not from
    ESPN's own player-level projection engine at all — useful as a cross-check on pool_proj_
    current's own implied team total (sum each team's proj_pass_td + proj_rush_td, times 6, plus
    kicker FG/PAT — NOT proj_rec_td too, that would double-count the same TD the passer's
    proj_pass_td already credits). Validated 2026-09-24 in a live CzechMate session: DAL's
    player-projections summed to 24.14, this source's market-implied number was 24.5 — a 0.36pt
    gap, i.e. ESPN's per-player projections and the market broadly agree at the team level.
    """
    if len(raw_lines) == 0:
        return raw_lines
    rows = raw_lines.copy()
    rows['source_data_as_of'] = pulled_at[:10]
    rows['pulled_at'] = pulled_at
    rows['source'] = source_name
    return rows.reindex(columns=get_workbook_schema('proj_espn_week')['market_lines_current']['columns'])


def transform_espn_player_card_news_to_current(raw_news: pd.DataFrame, week: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_player_card_news's raw per-player rows (already concatenated
    across every player the caller fetched) -> 3_news_espn_global_w_<week>.xlsx/
    player_news_current or player_news_log rows."""
    if len(raw_news) == 0:
        return raw_news
    rows = raw_news.copy()
    rows['week'] = week
    rows['source_data_as_of'] = pulled_at[:10]
    rows['pulled_at'] = pulled_at
    rows['source'] = source_name
    return rows.reindex(columns=get_workbook_schema('news_espn_week')['player_news_current']['columns'])


def transform_week_score_to_current(raw_week_scores: pd.DataFrame, week: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_league_scored_week_projection -> week_score_current rows.

    source_data_as_of is just pulled_at's own date here — unlike the season-long sources, a
    week's box score has no separate "vintage" to track: it's always read fresh off that week's
    actual matchup data, not a cached/materialized snapshot from elsewhere.
    """
    rows = []
    for _, source_row in raw_week_scores.iterrows():
        rows.append({
            'team': source_row['team'], 'week': week, 'player_id': source_row['player_id'],
            'player_name': source_row['player_name'], 'pos': source_row['pos'], 'nfl_team': source_row['nfl_team'],
            'slot': source_row['slot'], 'week_score_pts': source_row['week_score_pts'],
            'source_data_as_of': pulled_at[:10], 'pulled_at': pulled_at, 'source': source_name,
        })
    return pd.DataFrame(rows)


def transform_week_score_to_log(raw_week_scores: pd.DataFrame, week: int, start_log_id: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """Same source as transform_week_score_to_current, shaped for week_score_log instead (adds
    log_id) — this is the audit trail: append_rows_if_changed only logs a row here when a re-pull
    during the week actually moved week_score_pts for that (team, player_id), so a look back at
    this tab tells you whether the league-scored number itself is moving, or whether our own
    ctp_our_league is the one drifting away from a comparatively stable target.
    """
    rows = []
    next_id = start_log_id
    for _, source_row in raw_week_scores.iterrows():
        rows.append({
            'log_id': next_id, 'team': source_row['team'], 'week': week, 'player_id': source_row['player_id'],
            'player_name': source_row['player_name'], 'pos': source_row['pos'], 'nfl_team': source_row['nfl_team'],
            'slot': source_row['slot'], 'week_score_pts': source_row['week_score_pts'],
            'source_data_as_of': pulled_at[:10], 'pulled_at': pulled_at, 'source': source_name,
        })
        next_id += 1
    return pd.DataFrame(rows)


def transform_projections_to_external_general(projections_current: pd.DataFrame) -> pd.DataFrame:
    """2_proj_all_global_y.xlsx/projections_current rows -> 4_scoring_external_general_y.xlsx/
    external_general_current rows: just the already-scored total each source publishes
    (proj_fantasy_pts_published), pulled out into its own dedicated comparison table (see that
    schema's own docstring for why — this is the 'general' fantasy score, confirmed 2026-09-08 to
    be ESPN's generic PPR default rather than this league's real rules, as opposed to
    4_scoring_calc_league_y.xlsx's 'our'/'league' score).

    Rows whose source hasn't published a total at all (proj_fantasy_pts_published is null) are
    dropped rather than written as an empty comparison row.
    """
    if len(projections_current) == 0:
        return pd.DataFrame()
    with_total = projections_current.dropna(subset=['proj_fantasy_pts_published'])
    return with_total.rename(columns={'proj_fantasy_pts_published': 'external_general_pts'})[[
        'player_id', 'player_name', 'pos', 'team', 'source', 'season',
        'external_general_pts', 'source_data_as_of', 'pulled_at',
    ]]


def transform_espn_scoring_settings_to_rules(raw_settings: pd.DataFrame, source_name: str, pulled_at: str) -> pd.DataFrame:
    """espn_api league.settings.scoring_format (support_sources.fetch_espn_league_scoring_settings)
    -> league_scoring_rules. Replaces the earlier version of this tab (sourced from
    fantasy_2026_inputs_v031.json's own partial 'league.scoring' dict, ~20 categories) with the
    complete, authoritative rule set straight from ESPN (85+ categories: every bonus, D/ST band
    and kicker distance band the league actually scores).
    """
    rows = []
    for _, source_row in raw_settings.iterrows():
        rows.append({
            'rule_name': f"{source_row['abbr']} — {source_row['label']}",
            'value': source_row['points'],
            'unit': 'points',
            'note': f'ESPN league scoring settings (statId {source_row["id"]}), live pull {pulled_at}, source={source_name}',
        })
    return pd.DataFrame(rows)


def transform_espn_scoring_settings_to_rules_log(
    raw_settings: pd.DataFrame, start_log_id: int, pulled_at: str, source_name: str,
) -> pd.DataFrame:
    """Same source as transform_espn_scoring_settings_to_rules, shaped for
    league_scoring_rules_log instead (log_id, pulled_at, source as explicit columns rather than
    embedded in a free-text note — the changelog needs a real order_col to compare against)."""
    rows = []
    next_id = start_log_id
    for _, source_row in raw_settings.iterrows():
        rows.append({
            'log_id': next_id,
            'rule_name': f"{source_row['abbr']} — {source_row['label']}",
            'value': source_row['points'],
            'unit': 'points',
            'pulled_at': pulled_at,
            'source': source_name,
        })
        next_id += 1
    return pd.DataFrame(rows)


def _espn_stat_metric_key_map() -> dict:
    """Canonical metric name (support_schema.get_stat_metric_columns) -> ESPN's own
    projected_breakdown/breakdown key — shared by both the season (games_target-scaled) and
    weekly (already single-game, no scaling) ESPN raw-stat transforms below, so the mapping can't
    drift apart between the two.
    """
    return {
        'pass_att': 'passingAttempts', 'pass_cmp': 'passingCompletions', 'pass_yd': 'passingYards',
        'pass_td': 'passingTouchdowns', 'interceptions': 'passingInterceptions', 'sacks': 'passingTimesSacked',
        'rush_att': 'rushingAttempts', 'rush_yd': 'rushingYards', 'rush_td': 'rushingTouchdowns',
        'targets': 'receivingTargets', 'rec': 'receivingReceptions', 'rec_yd': 'receivingYards',
        'rec_td': 'receivingTouchdowns', 'fumbles_lost': 'lostFumbles',
    }


def transform_espn_projections_to_official_model(
    raw_projections: pd.DataFrame, source_name: str, pulled_at: str, games_target: int = 17,
) -> pd.DataFrame:
    """support_sources.fetch_espn_player_projections -> projections_current/projections_long rows.

    Offense and D/ST are handled in one pass, dispatched by position (explicit if/elif — a small
    fixed set, not a registry). No player_id crosswalk needed here: fetch_espn_player_projections
    already carries ESPN's own athlete id directly (same as the D/ST pseudo-ids elsewhere in this
    project, e.g. -16034 for Texans).

    source_data_as_of is the pull's own timestamp (pulled_at's date), unlike the engine_json path
    where it's a fixed historical snapshot date — this source has no such fixed vintage, it always
    reflects "whatever ESPN's live system currently projects".
    """
    metric_to_espn_key = _espn_stat_metric_key_map()
    # Confirmed live 2026-09-08: these three are a PER-GAME rate within a breakdown where
    # everything else is a season total — see fetch_espn_player_projections' docstring.
    yardage_metrics_needing_scale = ('pass_yd', 'rush_yd', 'rec_yd')

    rows = []
    for _, source_row in raw_projections.iterrows():
        base = {
            'player_id': source_row['espn_id'], 'player_name': source_row['full_name'],
            'pos': source_row['position'], 'team': source_row['team'],
            'source': source_name, 'season': pulled_at[:4], 'pulled_at': pulled_at,
            # Confirmed 2026-09-09 across the full offense pool (1.5pt median error) that
            # projected_points is ESPN's PUBLIC DEFAULT NON-PPR total — corrects an earlier label
            # here ("this league's own settings (live)") that was flatly wrong: this never applies
            # league.settings.scoring_format at all, live or otherwise (see support_sources.
            # fetch_espn_league_scored_week_projection's docstring for the one ESPN call that
            # actually does).
            'source_data_as_of': pulled_at[:10], 'scoring_format': 'ESPN non-PPR (public default)',
        }
        if source_row['position'] == 'D/ST':
            for metric in get_stat_metric_columns():
                base[f'proj_{metric}'] = None
            base['proj_fantasy_pts_published'] = source_row.get('projected_total_points')
            base['quality'] = 'DST_ESPN_LIVE'
        else:
            for metric in get_stat_metric_columns():
                espn_key = metric_to_espn_key.get(metric)
                value = source_row.get(espn_key) if espn_key else None
                if value is not None and metric in yardage_metrics_needing_scale:
                    value = value * games_target
                base[f'proj_{metric}'] = value
            # Confirmed live 2026-09-09 (KaVontae Turpin: kickoffReturnYards=1807.7,
            # puntReturnYards=238.0) that individual return specialists DO carry their own
            # kickoff/punt return breakdown here — corrects an earlier claim in
            # support_offense_model.py that no live per-player return source existed at all.
            # Combined into this project's single return_yd/return_td canonical metric (not kept
            # separate by kickoff/punt) rather than widening the schema — see
            # support_offense_model.py's build_return_bonus_pts for why that's scoring-correct
            # for THIS league specifically. Already season totals (1807.7 would be an absurd
            # 30,731-yard season if it were a *17 per-game rate), unlike passingYards/
            # rushingYards/receivingYards — not added to yardage_metrics_needing_scale.
            base['proj_return_yd'] = (source_row.get('kickoffReturnYards') or 0) + (source_row.get('puntReturnYards') or 0)
            base['proj_return_td'] = (source_row.get('kickoffReturnTouchdowns') or 0) + (source_row.get('puntReturnTouchdowns') or 0)
            base['proj_fantasy_pts_published'] = source_row.get('projected_total_points')
            base['quality'] = 'ESPN_LIVE_API'
        rows.append(base)
    return pd.DataFrame(rows)


def _espn_week_extra_stat_key_map() -> dict:
    """get_week_extra_stat_columns() name -> the ESPN stat name(s) summed into it."""
    return {
        'kick_return_yd': ('kickoffReturnYards',), 'kick_return_td': ('kickoffReturnTouchdowns',),
        'punt_return_yd': ('puntReturnYards',), 'punt_return_td': ('puntReturnTouchdowns',),
        'two_pt_conv': ('passing2PtConversions', 'rushing2PtConversions', 'receiving2PtConversions'),
        'fg_made_0_39': ('madeFieldGoalsFromUnder40',), 'fg_made_40_49': ('madeFieldGoalsFrom40To49',),
        'fg_made_50_plus': ('madeFieldGoalsFrom50Plus',), 'fg_missed': ('missedFieldGoals',),
        'pat_made': ('madeExtraPoints',), 'pat_missed': ('missedExtraPoints',),
        'dst_points_allowed': ('defensivePointsAllowed',), 'dst_yards_allowed': ('defensiveYardsAllowed',),
        'dst_sacks': ('defensiveSacks',), 'dst_int': ('defensiveInterceptions',), 'dst_fumble_rec': ('defensiveFumbles',),
        'dst_td': ('interceptionReturnTouchdowns', 'fumbleReturnTouchdowns', 'defensiveBlockedKickForTouchdowns'),
        'dst_safety': ('defensiveSafeties',), 'dst_blocked_kicks': ('defensiveBlockedKicks',),
    }


def _sum_present(named_stats: dict, keys: tuple):
    """Sum of whichever keys the stat line carries; None when it carries none of them (ESPN omits
    a zero stat entirely, so absent means 'nothing recorded', not an error)."""
    values = [float(named_stats[key]) for key in keys if key in named_stats and not is_missing_value(named_stats[key])]
    return sum(values) if values else None


def espn_stat_ids_to_names(stats_by_id: dict) -> dict:
    """{statId: value} -> {ESPN stat name: value} (espn_api's PLAYER_STATS_MAP; an id it has no
    name for keeps its numeric string) — the shape support_kicker_model/support_week_dst_model read."""
    return {PLAYER_STATS_MAP.get(int(stat_id), str(stat_id)): value for stat_id, value in stats_by_id.items()}


def espn_stat_line_to_metrics(stats_by_id: dict, prefix: str) -> dict:
    """One ESPN {statId: value} line -> the canonical 16 metrics plus get_week_extra_stat_columns(),
    each named prefix + metric ('' for actuals, 'proj_' for projections)."""
    named = espn_stat_ids_to_names(stats_by_id)
    metrics = {}
    for metric, espn_key in _espn_stat_metric_key_map().items():
        metrics[f'{prefix}{metric}'] = named.get(espn_key)
    # Same combined kickoff+punt handling as every other ESPN transform in this module.
    metrics[f'{prefix}return_yd'] = _sum_present(named, ('kickoffReturnYards', 'puntReturnYards'))
    metrics[f'{prefix}return_td'] = _sum_present(named, ('kickoffReturnTouchdowns', 'puntReturnTouchdowns'))
    for extra, keys in _espn_week_extra_stat_key_map().items():
        metrics[f'{prefix}{extra}'] = _sum_present(named, keys)
    return metrics


def _parse_utc(timestamp: str) -> datetime:
    return datetime.strptime(timestamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def compute_game_state(kickoff_utc, stats_official: bool, now_utc: str, final_after_hours: float = 4.0) -> str:
    """not_started / in_progress / final / no_game (bye, or a player without an NFL team). ESPN's
    statsOfficial flag can lag by days, so a game is also treated as final once final_after_hours
    have passed since kickoff — any later stat correction still reaches week_stats_log."""
    if is_missing_value(kickoff_utc) or not kickoff_utc:
        return 'no_game'
    kickoff = _parse_utc(kickoff_utc)
    now = _parse_utc(now_utc)
    if now < kickoff:
        return 'not_started'
    if stats_official or now >= kickoff + timedelta(hours=final_after_hours):
        return 'final'
    return 'in_progress'


def _week_pool_identity(source_row: pd.Series, pulled_at: str) -> dict:
    row = {col: source_row.get(col) for col in get_espn_week_identity_columns() if col != 'game_state'}
    row['game_state'] = compute_game_state(source_row.get('kickoff_utc'), bool(source_row.get('stats_official')), pulled_at)
    return row


def transform_espn_week_pool_to_stats(raw_pool: pd.DataFrame, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_week_player_pool -> 1_stats_espn_global_w_<week>.xlsx/
    week_stats_current rows: only players with an actual stat line this week."""
    rows = []
    for _, source_row in raw_pool.iterrows():
        stats = source_row.get('actual_stats')
        if not isinstance(stats, dict) or not stats:
            continue
        row = _week_pool_identity(source_row, pulled_at)
        row.update(espn_stat_line_to_metrics(stats, prefix=''))
        row['raw_stats_json'] = json.dumps(stats, sort_keys=True)
        row.update({'source_data_as_of': pulled_at[:10], 'pulled_at': pulled_at, 'source': source_name})
        rows.append(row)
    return pd.DataFrame(rows)


def transform_espn_week_pool_to_proj(raw_pool: pd.DataFrame, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_week_player_pool -> 2_proj_espn_global_w_<week>.xlsx/
    pool_proj_current rows: only players ESPN projects for this week."""
    rows = []
    for _, source_row in raw_pool.iterrows():
        stats = source_row.get('proj_stats')
        if not isinstance(stats, dict) or not stats:
            continue
        row = _week_pool_identity(source_row, pulled_at)
        row.update(espn_stat_line_to_metrics(stats, prefix='proj_'))
        proj_pts = source_row.get('proj_pts')
        row['proj_fantasy_pts_published'] = None if is_missing_value(proj_pts) else round(float(proj_pts), 2)
        row['raw_proj_json'] = json.dumps(stats, sort_keys=True)
        row.update({'source_data_as_of': pulled_at[:10], 'pulled_at': pulled_at, 'source': source_name})
        rows.append(row)
    return pd.DataFrame(rows)


def transform_espn_week_pool_to_actual_score(raw_pool: pd.DataFrame, source_name: str, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_week_player_pool -> 4_scoring_external_league_w_<week>.xlsx/
    week_actual_current rows: ESPN's own league-scored actual total per player with stats."""
    rows = []
    for _, source_row in raw_pool.iterrows():
        actual_pts = source_row.get('actual_pts')
        if is_missing_value(actual_pts) or not isinstance(source_row.get('actual_stats'), dict):
            continue
        identity = _week_pool_identity(source_row, pulled_at)
        rows.append({
            'player_id': identity['player_id'], 'player_name': identity['player_name'], 'pos': identity['pos'],
            'nfl_team': identity['nfl_team'], 'fantasy_team': identity['fantasy_team'], 'week': identity['week'],
            'game_state': identity['game_state'], 'espn_actual_pts': round(float(actual_pts), 2),
            'source_data_as_of': pulled_at[:10], 'pulled_at': pulled_at, 'source': source_name,
        })
    return pd.DataFrame(rows)


def add_log_ids(rows: pd.DataFrame, start_log_id: int) -> pd.DataFrame:
    """Any *_current-shaped rows -> the matching *_log shape (log_id prepended)."""
    if len(rows) == 0:
        return rows
    logged = rows.copy()
    logged.insert(0, 'log_id', range(start_log_id, start_log_id + len(logged)))
    return logged


def transform_espn_week_lineups_to_starters(raw_lineups: pd.DataFrame, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_week_lineups -> 5_roster_espn_league_y.xlsx/starters_by_week rows."""
    if len(raw_lineups) == 0:
        return raw_lineups
    rows = raw_lineups.copy()
    rows['is_starter'] = [slot not in ('BE', 'IR') for slot in rows['slot']]
    rows['pulled_at'] = pulled_at
    return rows.reindex(columns=get_workbook_schema('5_roster_espn_league_y')['starters_by_week']['columns'])


def transform_espn_matchups_to_schedule(raw_matchups: pd.DataFrame, pulled_at: str) -> pd.DataFrame:
    """support_sources.fetch_espn_matchup_schedule -> 5_roster_espn_league_y.xlsx/matchup_schedule rows."""
    if len(raw_matchups) == 0:
        return raw_matchups
    rows = raw_matchups.copy()
    rows['pulled_at'] = pulled_at
    return rows.reindex(columns=get_workbook_schema('5_roster_espn_league_y')['matchup_schedule']['columns'])


def _normalize_espn_id(value):
    if is_missing_value(value) or value in ('', 'NA'):
        return None
    return str(value).split('.')[0]


def transform_nflverse_to_player_usage_weekly(
    raw_stats: pd.DataFrame, snap_counts: pd.DataFrame, nflverse_players: pd.DataFrame,
    player_index: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """nflverse weekly offense stats + snap counts -> player_usage_weekly. player_id comes from
    nflverse's own players.csv (gsis_id -> espn_id) first; only rows that crosswalk can't map go
    through the name/team resolver. Snap counts are keyed by PFR id, bridged the same way."""
    gsis_by_pfr = {row['pfr_id']: row['gsis_id'] for _, row in nflverse_players.iterrows() if not is_missing_value(row['pfr_id'])}
    snaps = snap_counts.copy()
    snaps['gsis_id'] = snaps['pfr_player_id'].map(gsis_by_pfr)
    snaps = snaps.dropna(subset=['gsis_id']).drop_duplicates(subset=['gsis_id', 'week']).set_index(['gsis_id', 'week'])

    team_col = 'team' if 'team' in raw_stats.columns else 'recent_team'
    stats = raw_stats.reset_index(drop=True)
    stats['espn_id'] = crosswalk_espn_ids(stats, nflverse_players, player_index, team_col)

    rows = []
    for _, source_row in stats.iterrows():
        week = int(source_row['week'])
        snap_key = (source_row['player_id'], week)
        snap = snaps.loc[snap_key] if snap_key in snaps.index else None
        rows.append({
            'player_id': source_row['espn_id'], 'gsis_id': source_row['player_id'],
            'player_name': source_row['player_display_name'], 'pos': source_row['position'], 'team': source_row[team_col],
            'season': int(source_row['season']), 'week': week,
            'offense_snaps': snap['offense_snaps'] if snap is not None else None,
            'offense_pct': snap['offense_pct'] if snap is not None else None,
            'st_snaps': snap['st_snaps'] if snap is not None else None,
            'st_pct': snap['st_pct'] if snap is not None else None,
            'carries': source_row.get('carries'), 'targets': source_row.get('targets'),
            'target_share': source_row.get('target_share'), 'air_yards_share': source_row.get('air_yards_share'),
            'wopr': source_row.get('wopr'), 'receiving_air_yards': source_row.get('receiving_air_yards'),
            'source': source_name, 'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def missing_snap_team_weeks(usage: pd.DataFrame) -> list:
    """[(week, team)] whose players have stats but no snap counts at all — nflverse's snap counts (from
    Pro Football Reference) trail the stats by a day or two, so a Monday-night game is usually missing
    right after the week ends."""
    by_team_week = usage.groupby(['week', 'team'])['offense_pct'].apply(lambda shares: shares.notna().any())
    return [(int(week), team) for (week, team), has_snaps in by_team_week.items() if not has_snaps]


def transform_nflverse_injuries_to_report(
    raw_injuries: pd.DataFrame, nflverse_players: pd.DataFrame, season: int, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """nflverse injuries_<season>.csv (support_sources.fetch_nflverse_injuries) -> injury_report_weekly,
    regular season only. player_id is the ESPN id from nflverse's players.csv (gsis_id -> espn_id)."""
    espn_by_gsis = {row['gsis_id']: _normalize_espn_id(row['espn_id']) for _, row in nflverse_players.iterrows()
                    if not is_missing_value(row['gsis_id'])}
    reports = raw_injuries[(raw_injuries['season'] == season) & (raw_injuries['game_type'] == 'REG')]
    reports = reports.dropna(subset=['gsis_id']).drop_duplicates(subset=['gsis_id', 'week'], keep='last')
    return pd.DataFrame({
        'player_id': reports['gsis_id'].map(espn_by_gsis),
        'gsis_id': reports['gsis_id'],
        'player_name': reports['full_name'],
        'pos': reports['position'],
        'team': reports['team'],
        'season': season,
        'week': reports['week'].astype(int),
        'report_status': reports['report_status'],
        'report_injury': reports['report_primary_injury'],
        'practice_status': reports['practice_status'],
        'practice_injury': reports['practice_primary_injury'],
        'source': source_name,
        'pulled_at': pulled_at,
    }).reset_index(drop=True)


def get_depth_chart_positions() -> list:
    return ['QB', 'RB', 'FB', 'WR', 'TE', 'KR', 'PR', 'PK']


def _daily_depth_charts(raw_depth: pd.DataFrame, season: int) -> pd.DataFrame:
    """Fantasy positions, one snapshot per day (the day's last) from the season's September on, one
    row per (day, team, pos_abb, player) — the best rank when a player fills several slots (WR)."""
    charts = raw_depth[raw_depth['pos_abb'].isin(get_depth_chart_positions()) & raw_depth['gsis_id'].notna()].copy()
    charts['depth_date'] = charts['dt'].str[:10]
    charts = charts[charts['depth_date'] >= f'{season}-09-01']
    last_snapshot = charts.groupby('depth_date')['dt'].transform('max')
    charts = charts[charts['dt'] == last_snapshot]
    charts = charts.sort_values('pos_rank').drop_duplicates(subset=['depth_date', 'team', 'pos_abb', 'gsis_id'])
    charts['player_id'] = charts['espn_id'].map(_normalize_espn_id)
    return charts.sort_values(['depth_date', 'team', 'pos_abb', 'pos_rank']).reset_index(drop=True)


def transform_nflverse_depth_charts_to_current(raw_depth: pd.DataFrame, season: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """nflverse depth_charts_<season>.csv -> depth_chart_current (the latest day only)."""
    daily = _daily_depth_charts(raw_depth, season)
    latest = daily[daily['depth_date'] == daily['depth_date'].max()] if len(daily) else daily
    return latest.assign(pos_rank=latest['pos_rank'].astype(int), source=source_name, pulled_at=pulled_at)[
        ['depth_date', 'team', 'pos_abb', 'pos_rank', 'player_id', 'gsis_id', 'player_name', 'source', 'pulled_at']
    ].reset_index(drop=True)


def transform_nflverse_depth_charts_to_changes(raw_depth: pd.DataFrame, season: int, source_name: str, pulled_at: str) -> pd.DataFrame:
    """nflverse depth_charts_<season>.csv -> depth_chart_changes: day by day, every (team, pos_abb, player)
    whose rank differs from the previous day's — 'initial' on the first day, then 'new' (not listed
    before), 'up' / 'down' (rank moved) or 'removed' (gone from that position; pos_rank empty)."""
    daily = _daily_depth_charts(raw_depth, season)
    rows = []
    previous = {}
    for day_index, (depth_date, day) in enumerate(daily.groupby('depth_date', sort=True)):
        current = {(row['team'], row['pos_abb'], row['gsis_id']): row for _, row in day.iterrows()}
        for key, row in current.items():
            rank = int(row['pos_rank'])
            before = previous.get(key)
            prev_rank = int(before['pos_rank']) if before is not None else None
            if prev_rank == rank:
                continue
            change = 'initial' if day_index == 0 else 'new' if prev_rank is None else 'up' if rank < prev_rank else 'down'
            rows.append({'depth_date': depth_date, 'team': key[0], 'pos_abb': key[1], 'gsis_id': key[2], 'player_id': row['player_id'],
                         'player_name': row['player_name'], 'pos_rank': rank, 'prev_rank': prev_rank, 'change': change})
        for key in previous.keys() - current.keys():
            before = previous[key]
            rows.append({'depth_date': depth_date, 'team': key[0], 'pos_abb': key[1], 'gsis_id': key[2], 'player_id': before['player_id'],
                         'player_name': before['player_name'], 'pos_rank': None, 'prev_rank': int(before['pos_rank']), 'change': 'removed'})
        previous = current
    columns = ['depth_date', 'team', 'pos_abb', 'gsis_id', 'player_id', 'player_name', 'pos_rank', 'prev_rank', 'change']
    return pd.DataFrame(rows, columns=columns).assign(source=source_name, pulled_at=pulled_at)


def transform_schedules_to_game_results(
    raw_schedules: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """nflverse schedules/games.csv (support_sources.fetch_nflverse_schedules) -> game_results."""
    rows = []
    for _, source_row in raw_schedules.iterrows():
        rows.append({
            'season': int(source_row['season']),
            'week': int(source_row['week']),
            'game_date': source_row.get('gameday'),
            'home_team': source_row['home_team'],
            'away_team': source_row['away_team'],
            'home_score': source_row.get('home_score'),
            'away_score': source_row.get('away_score'),
            'game_type': source_row.get('game_type'),
            'source': source_name,
            'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def compute_team_stats(
    player_stats_weekly: pd.DataFrame, game_results: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """Derive per-team-per-week offense/defense totals from already-normalized weekly player
    stats and the season's schedule — no separate external team-stats source exists, but this is
    fully derivable from data we already fetch. A team's own _for figures (yards, sacks taken,
    turnovers given away) come straight from summing its players' rows for that week; the
    _against figures are the same sums, looked up for whichever team it played that week via the
    schedule's home/away pairing. 'sacks' in player_stats_weekly is sacks a team's own QB took,
    i.e. that team's sacks_against — the opponent's sacks_for.
    """
    offense = player_stats_weekly.copy()
    offense['yards'] = offense[['pass_yd', 'rush_yd', 'rec_yd']].fillna(0).sum(axis=1)
    offense['turnovers'] = offense[['interceptions', 'fumbles_lost']].fillna(0).sum(axis=1)
    team_week = offense.groupby(['season', 'week', 'team']).agg(
        yards_for=('yards', 'sum'),
        sacks_against=('sacks', 'sum'),
        turnovers_against=('turnovers', 'sum'),
    ).reset_index()
    stats_by_team_week = {
        (row['season'], row['week'], row['team']): row for _, row in team_week.iterrows()
    }

    matchup_by_team_week = {}
    for _, game in game_results.iterrows():
        season, week = game['season'], game['week']
        matchup_by_team_week[(season, week, game['home_team'])] = (game['away_team'], game['home_score'], game['away_score'])
        matchup_by_team_week[(season, week, game['away_team'])] = (game['home_team'], game['away_score'], game['home_score'])

    rows = []
    for (season, week, team), (opponent, points_for, points_against) in matchup_by_team_week.items():
        own = stats_by_team_week.get((season, week, team))
        opp = stats_by_team_week.get((season, week, opponent))
        rows.append({
            'team': team, 'season': season, 'week': week,
            'points_for': points_for, 'points_against': points_against,
            'yards_for': own['yards_for'] if own is not None else None,
            'yards_against': opp['yards_for'] if opp is not None else None,
            'sacks_for': opp['sacks_against'] if opp is not None else None,
            'sacks_against': own['sacks_against'] if own is not None else None,
            'turnovers_for': opp['turnovers_against'] if opp is not None else None,
            'turnovers_against': own['turnovers_against'] if own is not None else None,
            'source': source_name, 'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def transform_espn_transactions_to_roster_history_log(
    raw_transactions: pd.DataFrame, start_log_id: int, source_name: str,
) -> pd.DataFrame:
    """espn_api recent_activity (support_sources.fetch_espn_transactions) -> roster_history_log."""
    rows = []
    next_id = start_log_id
    for _, source_row in raw_transactions.iterrows():
        date_ms = source_row.get('date')
        date_iso = pd.to_datetime(date_ms, unit='ms').strftime('%Y-%m-%dT%H:%M:%SZ') if date_ms else None
        bid_amount = source_row.get('bid_amount')
        rows.append({
            'log_id': next_id,
            'date': date_iso,
            'team': source_row.get('team'),
            'action': source_row.get('action'),
            'player_id': source_row.get('player_id'),
            'player_name': source_row.get('player_name'),
            'counter_team': source_row.get('counter_team'),
            'note': f'bid ${bid_amount}' if bid_amount else None,
            'source': source_name,
        })
        next_id += 1
    return pd.DataFrame(rows)


def _transaction_keys(rows: pd.DataFrame) -> pd.Series:
    """date|team|action|player_id — player_id through _normalize_espn_id so 123, '123' and 123.0 match."""
    player_ids = rows['player_id'].map(_normalize_espn_id).astype(str)
    return rows['date'].astype(str) + '|' + rows['team'].astype(str) + '|' + rows['action'].astype(str) + '|' + player_ids


def drop_logged_transactions(fetched: pd.DataFrame, logged: pd.DataFrame) -> pd.DataFrame:
    """The fetched roster_history_log rows not logged yet (repeats within the fetch dropped too). The tab's
    primary key is log_id alone, so append_rows can't recognise a re-fetched transaction — ESPN's recent
    activity window returns the same ~100 entries run after run, and every run used to append them
    again under new log_ids. A transaction's real identity is date + team + action + player_id."""
    fetched = fetched[~_transaction_keys(fetched).duplicated()]
    if len(logged) == 0:
        return fetched.reset_index(drop=True)
    return fetched[~_transaction_keys(fetched).isin(set(_transaction_keys(logged)))].reset_index(drop=True)


def dedupe_transaction_log(logged: pd.DataFrame) -> pd.DataFrame:
    """roster_history_log without repeated transactions — the earliest log_id of each kept (one-off
    clean-up of the duplicates written before drop_logged_transactions existed)."""
    ordered = logged.sort_values('log_id')
    return ordered[~_transaction_keys(ordered).duplicated()].reset_index(drop=True)
