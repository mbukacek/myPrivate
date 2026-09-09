"""Fetch functions for each external data source.

One function per source, each returning a raw pandas DataFrame in that source's own shape —
support_transform.py normalizes it into a workbook tab's schema afterwards. Callers (run_*.py)
pick a source with an explicit if/elif/else, not a registry, since the set of sources is small
and fixed.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from espn_api.football import League
from espn_api.football.box_player import BoxPlayer

SLEEPER_PLAYERS_URL = 'https://api.sleeper.app/v1/players/nfl'
NFLVERSE_PLAYER_STATS_URL = 'https://github.com/nflverse/nflverse-data/releases/download/player_stats/player_stats.csv'
NFLVERSE_KICKING_STATS_URL = 'https://github.com/nflverse/nflverse-data/releases/download/player_stats/player_stats_kicking.csv'
NFLVERSE_SCHEDULES_URL = 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv'
ESPN_INJURIES_URL = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries'
OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')
# D/ST and K have no per-play stat lines in nflverse/Sleeper, so those two stay OFFENSE_POSITIONS-
# filtered; the ESPN player-pool crosswalk needs the wider set since D/ST and K do need a
# resolvable player_id (see run_update_ctp.py's D/ST board and the still-open K discussion).
ROSTER_POSITIONS = OFFENSE_POSITIONS + ('D/ST', 'K')


def load_env_file(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from season_tools/.env into os.environ (gitignored — see
    ESPN_SWID/ESPN_S2 in run_update_rosters.py's docstring for what goes in it). Never
    overrides a variable already set in the real environment. No new dependency: the file is
    just one 'KEY=VALUE' per line, '#' comments and blank lines skipped. `path` defaults to
    season_tools/.env; overridable for tests.
    """
    env_path = path or (Path(__file__).resolve().parent / '.env')
    if not env_path.exists():
        return
    with open(env_path, encoding='utf-8') as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key, value = stripped.split('=', 1)
            os.environ.setdefault(key.strip(), value.strip())


def get_espn_credentials() -> tuple:
    """(swid, espn_s2) from the real environment or season_tools/.env (the latter loaded first,
    never overriding a real env var already set). Returns (None, None) if either is missing —
    callers decide how to react (typically: print guidance and abort).
    """
    load_env_file()
    return os.environ.get('ESPN_SWID'), os.environ.get('ESPN_S2')


def pulled_at_timestamp() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def fetch_sleeper_players() -> pd.DataFrame:
    """Full active NFL player table from Sleeper (free, no auth).

    NOT used to build the player_id index (see fetch_espn_player_pool instead) — Sleeper's own
    espn_id field turned out to cover barely half of active players, missing even top picks like
    Jahmyr Gibbs. Kept for whatever else Sleeper is good for (e.g. add/drop trend data, a future
    TODO item), just not identity resolution.
    """
    response = requests.get(SLEEPER_PLAYERS_URL, timeout=30)
    response.raise_for_status()
    payload = response.json()

    rows = []
    for sleeper_id, info in payload.items():
        if info.get('position') not in OFFENSE_POSITIONS:
            continue
        rows.append({
            'sleeper_id': sleeper_id,
            'espn_id': info.get('espn_id'),
            'full_name': info.get('full_name'),
            'team': info.get('team'),
            'position': info.get('position'),
            'status': info.get('status'),
        })
    return pd.DataFrame(rows)


def fetch_espn_player_pool(league_id: int, season: int, swid: str, espn_s2: str, free_agent_size: int = 1000) -> pd.DataFrame:
    """Every player relevant to this league — free agents plus every team's roster — via the
    authenticated espn_api League object. This is the primary source for the player_id
    crosswalk: it hands back ESPN's own athlete id directly (no separate id-matching step to
    trust), and unlike an earlier version of this function that scraped ESPN's public
    per-team-roster endpoint directly, it isn't affected by that endpoint's intermittent 404 on
    Arizona (confirmed: espn_api's own request path returns all 22 ARI players correctly), and
    it additionally covers the waiver wire, not just each team's 53-man roster. Columns match
    fetch_sleeper_players' shape (espn_id, full_name, team, position) so both can feed
    support_ids.build_player_index unchanged.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    players = list(league.free_agents(size=free_agent_size))
    for team in league.teams:
        players.extend(team.roster)

    rows = []
    for player in players:
        if player.position not in ROSTER_POSITIONS:
            continue
        rows.append({
            'espn_id': player.playerId,
            'full_name': player.name,
            'team': player.proTeam,
            'position': player.position,
        })
    return pd.DataFrame(rows).drop_duplicates(subset='espn_id')


def fetch_espn_player_projections(league_id: int, season: int, swid: str, espn_s2: str, free_agent_size: int = 1000) -> pd.DataFrame:
    """Live per-player season-long projected raw-stat breakdown, straight from ESPN's own
    authenticated API (player.stats[0]['projected_breakdown'], week 0 = season total) — no
    manual snapshot needed. Covers offense AND D/ST in one pull.

    Confirmed live 2026-09-08 (Josh Allen, Puka Nacua, Texans D/ST): count-type fields
    (*Attempts, *Completions, *Receptions, *Targets, *Touchdowns) are already season totals, but
    yardage fields (passingYards/rushingYards/receivingYards) are inexplicably a PER-GAME rate
    within the same breakdown dict — e.g. Allen's passingYards=232.19, and 232.19*17=3947.2,
    matching the known season total almost exactly. D/ST's breakdown had no such mixed units
    (defensiveYardsAllowed etc. were already season totals). This function returns the RAW
    breakdown unscaled (whatever field names/values ESPN gives); support_transform.
    transform_espn_projections_to_official_model applies the *17 correction to the yardage
    fields specifically — kept as a separate, visible step rather than silently baked in here.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    players = list(league.free_agents(size=free_agent_size))
    for team in league.teams:
        players.extend(team.roster)

    rows = []
    seen_ids = set()
    for player in players:
        if player.position not in ROSTER_POSITIONS or player.playerId in seen_ids:
            continue
        season_entry = player.stats.get(0, {})
        breakdown = season_entry.get('projected_breakdown') or {}
        if not breakdown:
            continue
        seen_ids.add(player.playerId)
        row = {
            'espn_id': str(player.playerId), 'full_name': player.name, 'team': player.proTeam,
            'position': player.position, 'projected_total_points': season_entry.get('projected_points'),
        }
        row.update(breakdown)
        rows.append(row)
    return pd.DataFrame(rows)


def fetch_espn_players_by_status(league_id: int, season: int, swid: str, espn_s2: str, status: str, size: int = 1000, week: int | None = None) -> pd.DataFrame:
    """Players filtered to ONE ESPN roster status ('FREEAGENT' or 'WAIVERS') — espn_api's own
    League.free_agents() always combines both in a single filterStatus=['FREEAGENT','WAIVERS']
    request and never exposes which matched which, so this replicates that same internal request
    (view=kona_player_info) with a single status instead. Confirmed live 2026-09-09: this league
    currently has 883 pure free agents vs just 3 players still on waivers (recently dropped:
    Dallas Goedert, Jake Ferguson, Mark Andrews — the waiver period is short-lived, so this
    split's practical value is mostly "is this name safe to add outright, or do I need to submit
    a waiver claim and wait").

    Also confirmed live 2026-09-09: the SAME kona_player_info pool fetch that gives the season
    total (stats[0]) already carries a per-week one too (stats[week]) — this is the ONE way to
    get any kind of weekly signal for a non-rostered player at all, since espn_api's
    League.box_scores(week) (support_sources.fetch_espn_league_scored_week_projection) only
    returns players who are actually IN a lineup that week, which a free agent never is. Both
    week/general_week_pts here are still ESPN's GENERIC ruleset (see support_transform's own
    'ESPN non-PPR (public default)' label for this same field on rostered players) — there is no
    per-league-scored weekly number obtainable for a player nobody has rostered.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    if week is None:
        week = league.current_week

    # Mirrors espn_api.football.league.League.free_agents' own request exactly, minus combining
    # both statuses into one filter value.
    params = {'view': 'kona_player_info', 'scoringPeriodId': week}
    filters = {'players': {
        'filterStatus': {'value': [status]}, 'filterSlotIds': {'value': []}, 'limit': size,
        'sortPercOwned': {'sortPriority': 1, 'sortAsc': False},
        'sortDraftRanks': {'sortPriority': 100, 'sortAsc': True, 'value': 'STANDARD'},
    }}
    headers = {'x-fantasy-filter': json.dumps(filters)}
    data = league.espn_request.league_get(params=params, headers=headers)
    pro_schedule = league._get_pro_schedule(week)
    positional_rankings = league._get_positional_ratings(week)
    players = [BoxPlayer(player, pro_schedule, positional_rankings, week, league.year) for player in data['players']]

    rows = []
    for player in players:
        if player.position not in ROSTER_POSITIONS:
            continue
        season_entry = player.stats.get(0, {})
        week_entry = player.stats.get(week, {})
        rows.append({
            'espn_id': str(player.playerId), 'full_name': player.name, 'pos': player.position, 'team': player.proTeam,
            'espn_status': status, 'week': week,
            'general_year_pts': season_entry.get('projected_points'),
            'general_week_pts': week_entry.get('projected_points'),
            # Availability context for THIS week — BoxPlayer's own fields, no extra fetch needed:
            # injuryStatus (ACTIVE/QUESTIONABLE/OUT/IR/...), on_bye_week (this week specifically),
            # percent_started/percent_owned (league-wide roster trend, a rough "is anyone
            # confident in their role" signal).
            'injury_status': player.injuryStatus, 'on_bye_week': player.on_bye_week,
            'percent_started': player.percent_started, 'percent_owned': player.percent_owned,
        })
    return pd.DataFrame(rows)


def fetch_nflverse_player_stats(season: int) -> pd.DataFrame:
    """Weekly player stats for one NFL season from the public nflverse-data release (no auth, CSV)."""
    all_seasons = pd.read_csv(NFLVERSE_PLAYER_STATS_URL, low_memory=False)
    season_stats = all_seasons[all_seasons['season'] == season].copy()
    return season_stats[season_stats['position'].isin(OFFENSE_POSITIONS)]


def fetch_nflverse_kicking_stats(season: int) -> pd.DataFrame:
    """Season-aggregated kicking stats (FG by distance band, PAT) for one NFL season from the
    public nflverse-data release (no auth, CSV) — the raw historical basis for the kicker
    projection model (see support_kicker_model.py). Weekly rows summed to one row per kicker per
    season here (support_schema's kicker_stats_season wants season totals + games played, not
    week-by-week detail — the model only needs per-game rates).
    """
    all_seasons = pd.read_csv(NFLVERSE_KICKING_STATS_URL)
    season_rows = all_seasons[(all_seasons['season'] == season) & (all_seasons['season_type'] == 'REG')].copy()
    numeric_cols = [c for c in season_rows.columns if c.startswith(('fg_', 'pat_')) and season_rows[c].dtype != object]
    # Group by player+season only (not team): a kicker traded mid-season would otherwise produce
    # two rows sharing the same (player_id, season) primary key, and the second would silently
    # get dropped by append_rows' duplicate-key skip. 'team' takes the most recent one instead.
    season_rows = season_rows.sort_values('week')
    season_totals = season_rows.groupby(['player_id', 'player_display_name', 'season'], as_index=False).agg(
        team=('team', 'last'), games=('week', 'nunique'), **{col: (col, 'sum') for col in numeric_cols},
    )
    return season_totals


def fetch_espn_league_scoring_settings(league_id: int, season: int, swid: str, espn_s2: str) -> pd.DataFrame:
    """This league's actual scoring rules, straight from the authenticated espn_api League
    object (league.settings.scoring_format) — every category ESPN tracks (85+ here, including
    kicker distance bands and PAT), not just the ~20 fantasy_2026_inputs_v031.json's own
    'league.scoring' block happens to carry. Used both for the kicker point formula and to
    refresh scoring_models_year.xlsx/league_scoring_rules with the complete, authoritative set.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    return pd.DataFrame(league.settings.scoring_format)


def fetch_espn_league_scored_week_projection(league_id: int, season: int, swid: str, espn_s2: str, week: int) -> pd.DataFrame:
    """This league's own per-player projected points for one specific NFL week, genuinely scored
    under the league's real settings — via espn_api's League.box_scores(week) (the mMatchupScore
    view), NOT the generic season-long projected_points every other fetch function in this module
    returns (support_sources.fetch_espn_player_projections and espn_api's own
    Player.projected_total_points; confirmed 2026-09-08 to be the exact same field, and to be
    ESPN's generic PPR default regardless of this league's actual settings).

    Verified 2026-09-08 by hand (DeVonta Smith, week 1): box score projected_points=9.71 vs a
    manual recompute of that SAME box score's raw projected_breakdown under this league's actual
    non-PPR rules plus its real 100-199-yard-game bonus = 9.70 (rounding); the PPR reading of the
    identical breakdown would have been 14.8 — nowhere close. So this genuinely reflects
    league.settings.scoring_format, unlike every other projected-points field in this project.

    espn_api's box_scores() has one sharp edge: it can only resolve the CURRENT NFL week — asking
    for a week beyond league.current_week silently returns that current week's data instead of
    raising (its matchup_period lookup only overrides scoring_period when the requested week is
    already <= current_week). Rather than let that silently mislabel a future week's placeholder
    as real data, this function checks first and raises if `week` isn't the league's current week.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    if week != league.current_week:
        raise ValueError(
            f"requested week {week} but the league's current week is {league.current_week} — "
            "espn_api's box_scores() can only resolve the current week (a future week silently "
            "comes back as current-week data instead of erroring), so this refuses rather than "
            "risk mislabeling it."
        )

    matchups = league.box_scores(week=week)
    rows = []
    for matchup in matchups:
        for fantasy_team, lineup in ((matchup.home_team, matchup.home_lineup), (matchup.away_team, matchup.away_lineup)):
            if fantasy_team is None:  # bye week (odd team count) — no opponent, nothing to record
                continue
            for player in lineup:
                row = {
                    'team': fantasy_team.team_name,
                    'player_id': str(player.playerId),
                    'player_name': player.name,
                    'pos': player.position,
                    'nfl_team': player.proTeam,
                    'slot': player.slot_position,
                    'week_score_pts': player.projected_points,
                }
                # Flattened alongside the identifying fields (not nested), same shape
                # fetch_espn_player_projections already uses for the season breakdown — lets both
                # feed the same _espn_stat_metric_key_map() in support_transform.py. Empty for a
                # player with no games this week (e.g. suspended/exempt — see this function's own
                # docstring example), which is real signal, not missing data.
                row.update(player.projected_breakdown)
                rows.append(row)
    return pd.DataFrame(rows)


def fetch_nflverse_schedules(season: int) -> pd.DataFrame:
    """Game-level schedule/results for one NFL season from the public nflverse-data release
    (no auth, CSV) — the source for game_results, and (paired with player_stats_weekly) for the
    derived team_stats tab.
    """
    all_seasons = pd.read_csv(NFLVERSE_SCHEDULES_URL)
    return all_seasons[all_seasons['season'] == season].copy()


def fetch_espn_transactions(league_id: int, season: int, swid: str, espn_s2: str, size: int = 100) -> pd.DataFrame:
    """Recent roster transactions (adds/drops/waivers/trades) via espn_api's League.recent_activity.

    A trade emits two adjacent rows in one Activity (TRADE_SENT from one team, TRADE_RECEIVED by
    the other, same player) — counter_team is filled in here from that adjacency, since it's
    only available while iterating the raw activity list in its original order.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    activities = league.recent_activity(size=size)

    rows = []
    for activity in activities:
        actions = activity.actions
        for i, (team, action, player, bid_amount) in enumerate(actions):
            counter_team = None
            if action == 'TRADE_SENT' and i + 1 < len(actions):
                counter_team = getattr(actions[i + 1][0], 'team_name', None)
            elif action == 'TRADE_RECEIVED' and i > 0:
                counter_team = getattr(actions[i - 1][0], 'team_name', None)
            player_id = getattr(player, 'playerId', None)
            rows.append({
                'date': activity.date,
                'team': getattr(team, 'team_name', None) if team else None,
                'action': action,
                'player_id': str(player_id) if player_id is not None else None,
                'player_name': getattr(player, 'name', None) or str(player),
                'bid_amount': bid_amount,
                'counter_team': counter_team,
            })
    return pd.DataFrame(rows)


def _extract_espn_athlete_id(athlete: dict) -> str:
    """ESPN's injuries feed doesn't expose athlete.id directly — pull it out of the playercard link."""
    for link in athlete.get('links', []):
        if 'playercard' in link.get('rel', []):
            match = re.search(r'/id/(\d+)/', link.get('href', ''))
            if match:
                return match.group(1)
    return ''


def fetch_espn_injuries() -> pd.DataFrame:
    """League-wide current injury report from ESPN's public site API (no auth)."""
    response = requests.get(ESPN_INJURIES_URL, timeout=30)
    response.raise_for_status()
    payload = response.json()

    rows = []
    for team_block in payload.get('injuries', []):
        for entry in team_block.get('injuries', []):
            athlete = entry.get('athlete', {})
            team_abbr = (athlete.get('team') or {}).get('abbreviation') or team_block.get('displayName')
            rows.append({
                'espn_athlete_id': _extract_espn_athlete_id(athlete),
                'player_name': athlete.get('displayName'),
                'team': team_abbr,
                'status': entry.get('status'),
                'injury_type': (entry.get('type') or {}).get('description'),
                'report_date': entry.get('date'),
                'note': entry.get('shortComment') or entry.get('longComment'),
            })
    return pd.DataFrame(rows)


def read_manual_import(path: str, column_map: dict) -> pd.DataFrame:
    """Read a manually exported CSV/XLSX and rename its columns per column_map (source -> target)."""
    if Path(path).suffix.lower() == '.csv':
        raw = pd.read_csv(path)
    else:
        raw = pd.read_excel(path)
    return raw.rename(columns=column_map)
