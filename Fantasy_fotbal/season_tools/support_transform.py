"""Normalize each source's raw shape into a target workbook tab's schema.

One function per (source -> tab) pair. Each takes the source's raw data plus the player_id
index (support_ids.build_player_index) and returns a DataFrame whose columns already match
support_schema.get_workbook_schema(workbook)[tab]['columns'] — ready for
support_workbook_io.append_rows/replace_snapshot.
"""
from __future__ import annotations

import pandas as pd

from support_ids import resolve_player_ids
from support_schema import get_stat_metric_columns


def transform_nflverse_to_player_stats_weekly(
    raw_stats: pd.DataFrame, player_index: pd.DataFrame, source_name: str, pulled_at: str,
) -> pd.DataFrame:
    """nflverse weekly player stats (support_sources.fetch_nflverse_player_stats) -> player_stats_weekly."""
    resolved = resolve_player_ids(raw_stats, player_index, name_col='player_display_name', team_col='recent_team')

    rows = []
    for _, source_row in resolved.iterrows():
        fumbles_lost = (
            float(source_row.get('sack_fumbles_lost') or 0)
            + float(source_row.get('rushing_fumbles_lost') or 0)
            + float(source_row.get('receiving_fumbles_lost') or 0)
        )
        rows.append({
            'player_id': source_row['player_id'],
            'player_name': source_row['player_display_name'],
            'pos': source_row['position'],
            'team': source_row['recent_team'],
            'season': int(source_row['season']),
            'week': int(source_row['week']),
            'pass_att': source_row.get('attempts'),
            'pass_cmp': source_row.get('completions'),
            'pass_yd': source_row.get('passing_yards'),
            'pass_td': source_row.get('passing_tds'),
            'interceptions': source_row.get('interceptions'),
            'sacks': source_row.get('sacks'),
            'rush_att': source_row.get('carries'),
            'rush_yd': source_row.get('rushing_yards'),
            'rush_td': source_row.get('rushing_tds'),
            'targets': source_row.get('targets'),
            'rec': source_row.get('receptions'),
            'rec_yd': source_row.get('receiving_yards'),
            'rec_td': source_row.get('receiving_tds'),
            'fumbles_lost': fumbles_lost,
            'return_yd': None,
            'return_td': None,
            'source': source_name,
            'pulled_at': pulled_at,
        })
    return pd.DataFrame(rows)


def transform_espn_injuries_to_injury_log(
    raw_injuries: pd.DataFrame, player_index: pd.DataFrame, start_log_id: int, source_name: str,
) -> pd.DataFrame:
    """ESPN injuries feed (support_sources.fetch_espn_injuries) -> injury_log rows to append.

    fetch_espn_injuries already extracts a real ESPN athlete id per row (parsed straight out of
    ESPN's own player-card link) — that is used directly as player_id, which is far more
    complete than resolving through the Sleeper crosswalk (Sleeper's own espn_id field only
    covers roughly half of active players, missing even clear starters like Trey McBride).
    The Sleeper-based resolver is only a fallback for the rare row without an extracted id.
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
            'expected_return': None,
            'source': source_name,
            'note': source_row.get('note'),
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
