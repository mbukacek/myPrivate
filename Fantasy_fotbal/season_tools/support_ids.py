"""Player identity resolution — canonical player_id across all season_tools workbooks.

The draft dashboard's own PLAYER MASTER 'ID' column (see fantasy_2026_v2.1_sources) is a
rank-based, single-season sequential number, not a stable cross-season key. This module builds
a separate, stable player_id (the player's ESPN athlete id) for the season_tools database, kept
decoupled from the draft toolchain on purpose (FANTASY_2026_SEASON_HANDOVER.md: the draft
toolchain stays frozen). normalize_name/normalize_team mirror the logic in
fantasy_2026_engine_v031.py conceptually, but are re-implemented locally so this toolchain does
not depend on files the draft toolchain owns.
"""
from __future__ import annotations

import re

import pandas as pd


def get_known_name_aliases() -> dict:
    """Name-suffix mismatches observed between ESPN and other sources (see stats_extract.ALIAS)."""
    return {
        'Cameron Ward': 'Cam Ward', 'James Cook': 'James Cook III',
        'Ken Walker III': 'Kenneth Walker III', 'Travis Etienne': 'Travis Etienne Jr.',
        'Kenneth Gainwell': 'Kenny Gainwell', 'Aaron Jones': 'Aaron Jones Sr.',
        'Chris Rodriguez': 'Chris Rodriguez Jr.', 'Chris Godwin': 'Chris Godwin Jr.',
        'Deebo Samuel': 'Deebo Samuel Sr.', 'Kyle Pitts': 'Kyle Pitts Sr.',
    }


def get_team_aliases() -> dict:
    """Team-code variants seen across sources, mapped to one canonical code."""
    return {
        'LA': 'LAR', 'WSH': 'WAS', 'JAC': 'JAX', 'OAK': 'LV', 'SD': 'LAC', 'STL': 'LAR',
    }


def normalize_name(name: str) -> str:
    if name is None:
        return ''
    lowered = name.lower().replace('’', "'")
    lowered = re.sub(r'\b(iii|ii|iv|jr\.?|sr\.?)\b', '', lowered)
    return re.sub(r'[^a-z0-9]+', '', lowered)


def normalize_team(team: str) -> str:
    if team is None:
        return ''
    upper = team.strip().upper()
    return get_team_aliases().get(upper, upper)


def build_player_index(sleeper_players: pd.DataFrame) -> pd.DataFrame:
    """Build a name/team-keyed lookup index from a player table.

    `sleeper_players` must have columns: espn_id, full_name, team, position — the shape returned
    by support_sources.fetch_espn_player_pool (preferred: espn_id is complete there, since it
    comes straight from ESPN) or fetch_sleeper_players (espn_id only ~55% populated; keep as a
    fallback/secondary source, not the primary one). Players without a known espn_id are
    dropped — they cannot serve as a resolution target for our player_id scheme.
    """
    index = sleeper_players[sleeper_players['espn_id'].notna()].copy()
    index['player_id'] = index['espn_id'].astype('int64').astype(str)
    index['name_key'] = index['full_name'].map(normalize_name)
    index['team_key'] = index['team'].map(normalize_team)
    return index[['player_id', 'name_key', 'team_key', 'full_name', 'team', 'position']]


def _name_candidates(name: str) -> list:
    aliases = get_known_name_aliases()
    reverse_aliases = {canonical: original for original, canonical in aliases.items()}
    candidates = [name]
    if name in aliases:
        candidates.append(aliases[name])
    if name in reverse_aliases:
        candidates.append(reverse_aliases[name])
    return candidates


def resolve_player_id(name: str, team: str, player_index: pd.DataFrame) -> dict:
    """Resolve one (name, team) pair to a player_id using the Sleeper-built index.

    Tries each known alias spelling of `name`, matched on normalized name first; when several
    players share a normalized name, `team` disambiguates. Returns a dict with player_id,
    player_name (the input name, unchanged), match_confidence ('name_team' | 'name_only' |
    'unresolved') and unresolved_espn_id (bool, for support_validate to flag).
    """
    team_key = normalize_team(team)
    matches = player_index.iloc[0:0]
    for candidate in _name_candidates(name):
        name_key = normalize_name(candidate)
        matches = player_index[player_index['name_key'] == name_key]
        if len(matches) > 0:
            break

    if len(matches) == 0:
        placeholder = f'UNRESOLVED::{normalize_name(name)}|{team_key}'
        return {
            'player_id': placeholder, 'player_name': name,
            'match_confidence': 'unresolved', 'unresolved_espn_id': True,
        }

    if len(matches) == 1:
        only_match = matches.iloc[0]
        confidence = 'name_team' if only_match['team_key'] == team_key else 'name_only'
        return {
            'player_id': only_match['player_id'], 'player_name': name,
            'match_confidence': confidence, 'unresolved_espn_id': False,
        }

    team_matches = matches[matches['team_key'] == team_key]
    if len(team_matches) == 1:
        return {
            'player_id': team_matches.iloc[0]['player_id'], 'player_name': name,
            'match_confidence': 'name_team', 'unresolved_espn_id': False,
        }

    return {
        'player_id': matches.iloc[0]['player_id'], 'player_name': name,
        'match_confidence': 'name_only', 'unresolved_espn_id': False,
    }


def resolve_player_ids(df: pd.DataFrame, player_index: pd.DataFrame, name_col: str, team_col: str) -> pd.DataFrame:
    """Return a copy of df with player_id/match_confidence/unresolved_espn_id columns added."""
    resolved_rows = []
    for name, team in zip(df[name_col], df[team_col]):
        resolved_rows.append(resolve_player_id(name, team, player_index))
    resolved = pd.DataFrame(resolved_rows)

    result = df.copy()
    result['player_id'] = resolved['player_id'].values
    result['match_confidence'] = resolved['match_confidence'].values
    result['unresolved_espn_id'] = resolved['unresolved_espn_id'].values
    return result
