"""Kicker point projection — built from scratch; no kicker scoring model existed anywhere in
this project before (kickers_2026 in fantasy_2026_inputs_v031.json has only rank/team/bye, no
stat basis at all).

Two stages, orchestrated by run_build_kicker_model.py:
  1. project_kicker_season / build_league_average_profile — turn one historical NFL season's
     actual kicking stats (support_sources.fetch_nflverse_kicking_stats, currently 2024 — the
     most recent nflverse has published) into a projected full-season stat line.
  2. compute_kicker_points — apply this league's REAL scoring rules
     (support_sources.fetch_espn_league_scoring_settings, a live pull, not a guessed generic
     kicker formula) to that projected line.

A kicker with too little personal history (rookie, recent team change with no sample) falls back
to the league-average kicker profile for that season — quality-tagged K_LEAGUE_AVERAGE_ESTIMATE
vs K_HISTORICAL_MODEL for personal history, mirroring this project's own
FULL_ESPN_CLAY/TAIL_ESTIMATE transparency convention for offense.
"""
from __future__ import annotations

import pandas as pd

MIN_GAMES_FOR_PERSONAL_HISTORY = 8

# espn_api's Player.proTeam for someone not currently on any of the 32 rosters (released,
# practice squad, futures) is the literal STRING 'None' — not Python None/NaN, so a plain
# .notna() filter misses it. Caught live 2026-09-08: Austin Seibert (team='None', a hot 9-game
# 2024 with WAS) briefly projected as the #1 kicker before this filter existed.
NO_CURRENT_TEAM_MARKERS = ('None', '', 'FA')


def filter_players_with_current_team(player_index: pd.DataFrame) -> pd.DataFrame:
    """Drop rows whose 'team' means "not currently on an NFL roster" — a player without a team
    can't score points for anyone, however good their historical stat line looks.
    """
    has_team = player_index['team'].notna() & (~player_index['team'].isin(NO_CURRENT_TEAM_MARKERS))
    return player_index[has_team]


def get_espn_kicker_scoring_map() -> dict:
    """Our kicker_stats_season band name -> ESPN scoring_format abbr (support_sources.
    fetch_espn_league_scoring_settings). FG50 (50-59yd) and FG60 (60+yd) share the same point
    value in this league (both 4.0) — kicker_stats_season already combines those two nflverse
    bands into one 'fg_made_50_plus', so looking up either abbr's point value is equivalent;
    FGM covers every missed-FG band uniformly, since ESPN's own settings only define a flat
    'Total FG Missed' penalty (-1.0), no distance-specific miss penalty beyond that.
    """
    return {
        'fg_made_0_39': 'FG0', 'fg_made_40_49': 'FG40', 'fg_made_50_plus': 'FG50',
        'fg_missed_0_39': 'FGM', 'fg_missed_40_49': 'FGM', 'fg_missed_50_plus': 'FGM',
        'pat_made': 'PAT', 'pat_missed': 'PATM',
    }


def build_points_by_abbr(scoring_settings: pd.DataFrame) -> dict:
    return dict(zip(scoring_settings['abbr'], scoring_settings['points']))


def project_kicker_season(history_row: pd.Series, games_target: int = 17) -> dict:
    """Scale one historical season's per-game rates up (or down) to a full games_target-game season."""
    games = history_row['games'] or 0
    bands = get_espn_kicker_scoring_map()
    if games <= 0:
        return {band: 0.0 for band in bands}
    scale = games_target / games
    return {band: float(history_row.get(band) or 0) * scale for band in bands}


def build_league_average_profile(history_df: pd.DataFrame, games_target: int = 17) -> dict:
    """Per-game league-average kicker profile (across kickers with at least
    MIN_GAMES_FOR_PERSONAL_HISTORY games that season), scaled to games_target — the fallback for
    a kicker with no usable personal history of their own.
    """
    bands = get_espn_kicker_scoring_map()
    qualifying = history_df[history_df['games'] >= MIN_GAMES_FOR_PERSONAL_HISTORY]
    if len(qualifying) == 0:
        return {band: 0.0 for band in bands}
    per_game_rates = {band: (qualifying[band] / qualifying['games']).mean() for band in bands}
    return {band: rate * games_target for band, rate in per_game_rates.items()}


def compute_kicker_points(projected_stats: dict, points_by_abbr: dict) -> float:
    scoring_map = get_espn_kicker_scoring_map()
    total = 0.0
    for band, abbr in scoring_map.items():
        total += projected_stats.get(band, 0.0) * points_by_abbr.get(abbr, 0.0)
    return total


def map_espn_week_breakdown_to_bands(week_breakdown: dict) -> dict:
    """espn_api's per-WEEK K projected_breakdown (madeFieldGoalsFromUnder40,
    missedFieldGoalsFrom50Plus, madeExtraPoints, ...) -> this project's own kicker_stats_season
    band names, so compute_kicker_points can score a single week with the exact same formula
    used for the season model — added 2026-09-09 once run_analyze_player_scoring.py's Week1
    sheet turned up every kicker blank (the weekly CTP builder only ever covered offense).
    """
    return {
        'fg_made_0_39': week_breakdown.get('madeFieldGoalsFromUnder40') or 0.0,
        'fg_made_40_49': week_breakdown.get('madeFieldGoalsFrom40To49') or 0.0,
        'fg_made_50_plus': week_breakdown.get('madeFieldGoalsFrom50Plus') or 0.0,
        'fg_missed_0_39': week_breakdown.get('missedFieldGoalsFromUnder40') or 0.0,
        'fg_missed_40_49': week_breakdown.get('missedFieldGoalsFrom40To49') or 0.0,
        'fg_missed_50_plus': week_breakdown.get('missedFieldGoalsFrom50Plus') or 0.0,
        'pat_made': week_breakdown.get('madeExtraPoints') or 0.0,
        'pat_missed': week_breakdown.get('missedExtraPoints') or 0.0,
    }
