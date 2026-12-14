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
from bs4 import BeautifulSoup
from espn_api.football import League
from espn_api.football.box_player import BoxPlayer
from espn_api.football.constant import POSITION_MAP, PRO_TEAM_MAP, SETTINGS_SCORING_FORMAT_MAP

SLEEPER_PLAYERS_URL = 'https://api.sleeper.app/v1/players/nfl'
# nflverse retired player_stats/player_stats.csv and player_stats_kicking.csv (frozen since
# 2025-05 — confirmed 2026-09-14, which is why "2025 not published yet" looked true for so long).
# Weekly stats for every position, kickers included, now live in one file per season.
NFLVERSE_PLAYER_STATS_URL_TEMPLATE = 'https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{season}.csv'
NFLVERSE_SNAP_COUNTS_URL_TEMPLATE = 'https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_{season}.csv'
NFLVERSE_PBP_URL_TEMPLATE = 'https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{season}.csv'
NFLVERSE_PLAYERS_URL ='https://github.com/nflverse/nflverse-data/releases/download/players/players.csv'
NFLVERSE_SCHEDULES_URL = 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv'
NFLVERSE_INJURIES_URL_TEMPLATE = 'https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.csv'
NFLVERSE_DEPTH_CHARTS_URL_TEMPLATE = 'https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_{season}.csv'
ESPN_INJURIES_URL = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries'
ESPN_ATHLETE_URL_TEMPLATE = 'https://site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{player_id}'
ESPN_SCOREBOARD_URL = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard'
ESPN_PLAYER_CARD_URL_TEMPLATE = 'https://www.espn.com/nfl/player/_/id/{player_id}'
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


def default_week_window(current_week: int, requested_week: int | None, offsets: tuple, last_week: int = 18) -> list:
    """Which NFL weeks a weekly run_*.py touches: just requested_week when given, otherwise
    current_week + each offset, kept inside 1..last_week. Actuals use (-1, 0) — ESPN moves
    current_week on before a finished week's stat corrections stop arriving; projections use
    (0, 1) — the next week's estimate history should start as soon as ESPN publishes one."""
    if requested_week is not None:
        return [requested_week]
    return [current_week + offset for offset in offsets if 1 <= current_week + offset <= last_week]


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


def get_espn_default_position_map() -> dict:
    """ESPN player-pool defaultPositionId -> position, for the positions this league rosters.
    NOT espn_api's POSITION_MAP — that one is keyed by LINEUP SLOT id (1='TQB', 3='RB/WR') and
    reads a raw defaultPositionId wrong (confirmed 2026-09-14 by player: 1=QB, 2=RB, 3=WR, 4=TE,
    5=K, 16=D/ST).
    """
    return {1: 'QB', 2: 'RB', 3: 'WR', 4: 'TE', 5: 'K', 16: 'D/ST'}


def fetch_espn_week_player_pool(league_id: int, season: int, swid: str, espn_s2: str, week: int, size: int = 3000) -> pd.DataFrame:
    """ESPN's WHOLE player pool for one scoring period — every rostered, waiver and free-agent
    player in a single kona_player_info request (the same view League.free_agents uses, with all
    three statuses) — each with that week's ACTUAL stat line (statSourceId=0) and PROJECTED stat
    line (statSourceId=1), both keyed by ESPN statId, plus ESPN's league-scored total for each.

    Unlike box_scores(week), this covers players nobody has in a lineup, and works for any week:
    a past week still returns its actuals, the upcoming week already returns projections
    (confirmed 2026-09-14: week 2 projections for 441 players while week 1 was still live).
    The pro schedule (kickoff time, opponent, statsOfficial) is joined on, since "last estimate
    before kickoff" and "is this game over" both need it.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    filters = {'players': {
        'filterStatus': {'value': ['FREEAGENT', 'WAIVERS', 'ONTEAM']}, 'filterSlotIds': {'value': []}, 'limit': size,
        'sortPercOwned': {'sortPriority': 1, 'sortAsc': False},
    }}
    data = league.espn_request.league_get(
        params={'view': 'kona_player_info', 'scoringPeriodId': week}, headers={'x-fantasy-filter': json.dumps(filters)},
    )
    team_names = {team.team_id: team.team_name for team in league.teams}
    schedule = parse_espn_pro_schedule(league.espn_request.get_pro_schedule(), week)
    return parse_espn_week_player_pool(data['players'], week, team_names, schedule, season=season)


def parse_espn_pro_schedule(raw_pro_schedule: dict, week: int) -> dict:
    """espn_request.get_pro_schedule() payload -> {proTeamId: {'opponent', 'kickoff_utc',
    'stats_official'}} for one scoring period. A team on bye has no entry."""
    schedule = {}
    for team in raw_pro_schedule.get('settings', {}).get('proTeams', []):
        games = (team.get('proGamesByScoringPeriod') or {}).get(str(week)) or []
        if team.get('id') == 0 or not games:
            continue
        game = games[0]
        opponent_id = game['homeProTeamId'] if team['id'] == game['awayProTeamId'] else game['awayProTeamId']
        kickoff = datetime.fromtimestamp(game['date'] / 1000.0, tz=timezone.utc)
        schedule[team['id']] = {
            'opponent': PRO_TEAM_MAP.get(opponent_id),
            'kickoff_utc': kickoff.strftime('%Y-%m-%dT%H:%M:%SZ'),
            'stats_official': bool(game.get('statsOfficial')),
        }
    return schedule


def _epoch_ms_to_utc(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_espn_week_player_pool(entries: list, week: int, team_names: dict, schedule_by_team_id: dict, season: int | None = None) -> pd.DataFrame:
    """Raw kona_player_info 'players' entries -> one row per player (ROSTER_POSITIONS only), with
    actual_stats/proj_stats as {statId: value} dicts (None when ESPN has no such line — e.g. no
    actual stats before kickoff, or for an inactive player) and actual_pts/proj_pts as ESPN's own
    league-scored totals.

    With `season`, the season-long lines ride along too (scoringPeriodId 0, split 0 — the same
    request carries them for BOTH this and last season, told apart only by seasonId, confirmed
    2026-09-14): season_proj_stats (this season's projection), season_actual_stats (this season so
    far), prev_season_actual_stats. Plus waiver_process_utc (when a WAIVERS player's claims are
    processed — ESPN's per-entry waiverProcessDate) and ESPN-wide ownership (pct_owned, its
    weekly change, pct_started).
    """
    position_map = get_espn_default_position_map()
    rows = []
    for entry in entries:
        player = entry.get('player') or {}
        pos = position_map.get(player.get('defaultPositionId'))
        if pos is None:
            continue
        lines = {}
        season_lines = {}
        for stat in player.get('stats') or []:
            if stat.get('scoringPeriodId') == week and stat.get('statSplitTypeId') == 1 and stat.get('statSourceId') in (0, 1):
                lines[stat['statSourceId']] = stat
            elif stat.get('scoringPeriodId') == 0 and stat.get('statSplitTypeId') == 0:
                season_lines[(stat.get('seasonId'), stat.get('statSourceId'))] = stat
        ownership = player.get('ownership') or {}
        pro_team_id = player.get('proTeamId')
        game = schedule_by_team_id.get(pro_team_id) or {}
        on_team_id = entry.get('onTeamId')
        rows.append({
            'player_id': str(player.get('id')), 'player_name': player.get('fullName'), 'pos': pos,
            'nfl_team': PRO_TEAM_MAP.get(pro_team_id), 'opponent': game.get('opponent'),
            'kickoff_utc': game.get('kickoff_utc'), 'stats_official': game.get('stats_official', False),
            'fantasy_team': team_names.get(on_team_id) if on_team_id else None,
            'espn_status': entry.get('status'), 'injury_status': player.get('injuryStatus'), 'week': week,
            'actual_stats': (lines.get(0) or {}).get('stats') or None,
            'actual_pts': (lines.get(0) or {}).get('appliedTotal'),
            'proj_stats': (lines.get(1) or {}).get('stats') or None,
            'proj_pts': (lines.get(1) or {}).get('appliedTotal'),
            'season_proj_stats': (season_lines.get((season, 1)) or {}).get('stats') or None,
            'season_actual_stats': (season_lines.get((season, 0)) or {}).get('stats') or None,
            'prev_season_actual_stats': (season_lines.get((season - 1, 0)) or {}).get('stats') or None if season else None,
            'waiver_process_utc': _epoch_ms_to_utc(entry.get('waiverProcessDate')),
            # Both scoped to the REQUESTED scoring period, like espn_status itself — see
            # fetch_espn_transaction_rules for why only the transaction period's values are actionable.
            'roster_locked': bool(entry.get('rosterLocked')), 'lineup_locked': bool(entry.get('lineupLocked')),
            'pct_owned': ownership.get('percentOwned'), 'pct_owned_change': ownership.get('percentChange'),
            'pct_started': ownership.get('percentStarted'),
        })
    return pd.DataFrame(rows)


def fetch_espn_team_rosters(league_id: int, season: int, swid: str, espn_s2: str) -> pd.DataFrame:
    """Every fantasy team's current roster with its lineup slot (BE/IR included) and the team's
    waiver priority (waiver_rank: 1 = claims first)."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    rows = []
    for team in league.teams:
        for player in team.roster:
            rows.append({
                'team': team.team_name, 'player_id': str(player.playerId), 'player_name': player.name,
                'pos': player.position, 'roster_slot': player.lineupSlot, 'waiver_rank': team.waiver_rank,
            })
    return pd.DataFrame(rows)


def parse_espn_position_limits(settings: dict) -> dict:
    """{position: max players on a roster} from rosterSettings.positionLimits, which ESPN keys by
    LINEUP SLOT id (espn_api's POSITION_MAP) and where 0 means "no limit".

    ESPN does enforce these: adding a 7th WR was refused on 2026-09-17 with 6 WRs rostered against
    a reported limit of 5, so the count is clearly not a plain per-position headcount (we hold 6),
    but the cap is real. Practical consequence: at a full position a pickup has to be paid for by
    dropping someone from that same position (see evaluate_candidate's best_drop_same_pos).
    """
    limits = (settings.get('rosterSettings') or {}).get('positionLimits') or {}
    return {
        POSITION_MAP.get(int(slot_id)): limit
        for slot_id, limit in limits.items()
        if limit and limit > 0 and POSITION_MAP.get(int(slot_id))
    }


def parse_espn_playoff_weeks(settings: dict) -> list:
    """NFL weeks the league's playoffs are played in — every scoring period of a matchup period
    beyond scheduleSettings.matchupPeriodCount (this league: 13 regular matchup periods, playoff
    periods 14-17 where the final runs over weeks 17+18, 9 of 10 teams qualify)."""
    schedule = settings.get('scheduleSettings') or {}
    regular = schedule.get('matchupPeriodCount') or 0
    weeks = []
    for period, period_weeks in (schedule.get('matchupPeriods') or {}).items():
        if int(period) > regular:
            weeks.extend(int(week) for week in period_weeks)
    return sorted(set(weeks))


def fetch_espn_transaction_rules(league_id: int, season: int, swid: str, espn_s2: str) -> dict:
    """This league's add/drop and trade rules plus the scoring period transactions currently run in.

    Confirmed 2026-09-14 (a real failed add/drop): every status ESPN hands out — FREEAGENT vs
    WAIVERS, rosterLocked — belongs to the scoring period it was requested for, and only
    status.transactionScoringPeriod is actionable. With rosterLocktimeType INDIVIDUAL_GAME, a
    player whose game has started in that period is roster-locked: a rostered one can't be dropped
    (Jordan Addison, week 1, after MIN played), a free agent turns into WAIVERS until the next
    processing run (Deebo Samuel, claim by Wed 09:00) — while the very same players asked for with
    scoringPeriodId=2 came back unlocked and FREEAGENT.
    """
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    data = league.espn_request.league_get(params={'view': 'mSettings'})
    settings, status = data['settings'], data.get('status') or {}
    trade = settings.get('tradeSettings') or {}
    return {
        'acquisition': settings.get('acquisitionSettings') or {},
        'position_limits': parse_espn_position_limits(settings),
        'playoff_weeks': parse_espn_playoff_weeks(settings),
        'trade': trade,
        'trade_deadline_utc': _epoch_ms_to_utc(trade.get('deadlineDate')),
        'roster_lock_type': (settings.get('rosterSettings') or {}).get('rosterLocktimeType'),
        'playoff_team_count': (settings.get('scheduleSettings') or {}).get('playoffTeamCount'),
        'regular_season_weeks': (settings.get('scheduleSettings') or {}).get('matchupPeriodCount'),
        'transaction_scoring_period': status.get('transactionScoringPeriod'),
        'waiver_last_execution_utc': _epoch_ms_to_utc(status.get('waiverLastExecutionDate')),
    }


def fetch_espn_league_scoring_items(league_id: int, season: int, swid: str, espn_s2: str) -> pd.DataFrame:
    """This league's scoring items exactly as ESPN stores them (mSettings view) — including the
    per-slot pointsOverrides that League.settings.scoring_format flattens away. The input
    support_league_scoring_model.build_scoring_table needs."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    data = league.espn_request.league_get(params={'view': 'mSettings'})
    return parse_espn_scoring_items(data['settings']['scoringSettings']['scoringItems'])


def parse_espn_scoring_items(scoring_items: list) -> pd.DataFrame:
    """Raw scoringItems -> stat_id, abbr, label, points, points_dst. points_dst is the D/ST
    (slot '16') override when one exists — including an explicit 0.0 override, which espn_api's
    own `override or points` would wrongly skip — else the default points."""
    rows = []
    for item in scoring_items:
        stat_id = int(item['statId'])
        label_info = SETTINGS_SCORING_FORMAT_MAP.get(stat_id, {})
        points = float(item.get('points') or 0.0)
        dst_override = (item.get('pointsOverrides') or {}).get('16')
        rows.append({
            'stat_id': stat_id, 'abbr': label_info.get('abbr', 'Unknown'), 'label': label_info.get('label', 'Unknown'),
            'points': points, 'points_dst': float(dst_override) if dst_override is not None else points,
        })
    return pd.DataFrame(rows)


def fetch_espn_week_lineups(league_id: int, season: int, swid: str, espn_s2: str, week: int) -> pd.DataFrame:
    """Every team's full roster for one week with its lineup slot (starters and BE/IR), ESPN's
    projected points and actual points — League.box_scores(week). Same current-week guard as
    fetch_espn_league_scored_week_projection: box_scores silently answers a FUTURE week with the
    current week's data, so a week beyond league.current_week is refused. Past weeks are fine."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    if week > league.current_week:
        raise ValueError(f"requested week {week} is beyond the league's current week {league.current_week} — box_scores() would silently return the current week instead")
    rows = []
    for matchup in league.box_scores(week=week):
        for fantasy_team, lineup in ((matchup.home_team, matchup.home_lineup), (matchup.away_team, matchup.away_lineup)):
            if fantasy_team is None:
                continue
            for player in lineup:
                rows.append({
                    'team': fantasy_team.team_name, 'week': week, 'player_id': str(player.playerId),
                    'player_name': player.name, 'pos': player.position, 'nfl_team': player.proTeam,
                    'slot': player.slot_position, 'projected_points': player.projected_points, 'actual_points': player.points,
                })
    return pd.DataFrame(rows)


def fetch_espn_matchup_schedule(league_id: int, season: int, swid: str, espn_s2: str) -> pd.DataFrame:
    """The whole season's head-to-head schedule with scores, in one mMatchupScore request."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    data = league.espn_request.league_get(params={'view': 'mMatchupScore'})
    team_names = {team.team_id: team.team_name for team in league.teams}
    week_by_matchup_period = {int(period): min(weeks) for period, weeks in league.settings.matchup_periods.items()}
    return parse_espn_matchup_schedule(data['schedule'], team_names, week_by_matchup_period)


def parse_espn_matchup_schedule(schedule: list, team_names: dict, week_by_matchup_period: dict) -> pd.DataFrame:
    """Raw mMatchupScore 'schedule' -> one row per matchup. A side's score is its live total while
    the matchup is being played (totalPointsLive), its final total once ESPN names a winner, and
    empty for a matchup not started yet (ESPN reports 0.0 there, which would read as a real score)."""
    rows = []
    for matchup in schedule:
        winner = matchup.get('winner')
        decided = winner not in (None, 'UNDECIDED')
        home = matchup.get('home') or {}
        away = matchup.get('away')
        period = matchup.get('matchupPeriodId')
        rows.append({
            'week': week_by_matchup_period.get(period, period), 'matchup_id': matchup.get('id'),
            'team_home': team_names.get(home.get('teamId')),
            'team_away': team_names.get(away.get('teamId')) if away else None,
            'score_home': _matchup_side_score(home, decided),
            'score_away': _matchup_side_score(away, decided) if away else None,
            'projected_home': home.get('totalProjectedPointsLive'),
            'projected_away': away.get('totalProjectedPointsLive') if away else None,
            'winner': winner, 'result_locked': decided,
        })
    return pd.DataFrame(rows)


def _matchup_side_score(side: dict, decided: bool):
    if 'totalPointsLive' in side:
        return round(side['totalPointsLive'], 2)
    if decided:
        return round(side.get('totalPoints') or 0.0, 2)
    return None


def fetch_espn_team_jersey_numbers(league_id: int, season: int, swid: str, espn_s2: str, team_name: str) -> dict:
    """Jersey numbers for one fantasy team's current roster ({player_id (str): jersey (str or
    None)}) — display-only enrichment for run_analyze_week_focus.py, not part of the core ETL
    data taxonomy (no schema entry, nothing persisted): a jersey number is trivia for a report
    header, not something any downstream computation needs, so it isn't worth a dedicated
    workbook tab. player.jersey comes straight off espn_api's Player object."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    team = next((t for t in league.teams if t.team_name == team_name), None)
    if team is None:
        return {}
    # espn_api's Player.jersey is an empty list (not a string, not None) when the underlying
    # kona_player_info response doesn't carry a jersey number for that player — confirmed live
    # 2026-09-24, every CzechMate player came back []. Normalize that (and any other non-string)
    # to None rather than writing a raw [] into an Excel cell, which openpyxl rejects outright.
    result = {}
    for player in team.roster:
        jersey = getattr(player, 'jersey', None)
        result[str(player.playerId)] = jersey if isinstance(jersey, str) and jersey else None
    return result


def fetch_espn_week_market_lines(season: int, week: int) -> pd.DataFrame:
    """Every NFL team's point-spread/total betting line for one week, straight from ESPN's public
    (no-auth) scoreboard — no fantasy-league credentials needed at all, unlike every other fetch
    in this module. ESPN embeds a sportsbook's odds (DraftKings, confirmed live 2026-09-24)
    directly inside each game's competition object, so this is simultaneously "from ESPN" and a
    genuine market/sportsbook signal, independent of ESPN's own fantasy projection engine — see
    support_transform.transform_espn_week_market_lines_to_current's docstring for the validation
    that motivated adding this source. One row per NFL team per game.
    """
    response = requests.get(ESPN_SCOREBOARD_URL, params={'week': week, 'seasontype': 2, 'year': season}, timeout=30)
    response.raise_for_status()
    return parse_espn_week_market_lines(response.json().get('events', []), week)


def parse_espn_week_market_lines(events: list, week: int) -> pd.DataFrame:
    """Raw ESPN scoreboard 'events' -> one row per NFL team per game (see
    fetch_espn_week_market_lines). Reads each side's own SIGNED spread straight off
    pointSpread.{home,away}.close.line (negative = favorite) rather than the top-level
    'spread'/'details' fields, which are phrased relative to whichever side happens to be
    favored and would need re-deriving the sign per game to turn into a per-team number.
    implied_team_points = over_under/2 - team_spread/2 (standard spread+total -> team-total
    conversion; confirmed 2026-09-24 against DAL: spread +3.5, O/U 52.5 -> 24.5, matching the
    live ESPN page). A game with no odds posted yet still gets both team rows, with
    team_spread/over_under/implied_team_points left None — same "row exists, fields blank"
    convention as game_state='no_game' elsewhere, rather than silently dropping that team for
    the week.
    """
    rows = []
    for event in events:
        competition = (event.get('competitions') or [{}])[0]
        competitors = competition.get('competitors') or []
        odds_list = competition.get('odds') or []
        odds = odds_list[0] if odds_list else {}
        provider = (odds.get('provider') or {}).get('name')
        over_under = odds.get('overUnder')
        point_spread = odds.get('pointSpread') or {}
        for competitor in competitors:
            home_away = competitor.get('homeAway')
            opponent = next((c for c in competitors if c is not competitor), {})
            side_line = (point_spread.get(home_away) or {}).get('close', {}).get('line')
            team_spread = float(side_line) if side_line not in (None, '') else None
            implied_team_points = None
            if team_spread is not None and over_under is not None:
                implied_team_points = round(over_under / 2 - team_spread / 2, 2)
            rows.append({
                'nfl_team': (competitor.get('team') or {}).get('abbreviation'),
                'week': week,
                'opponent': (opponent.get('team') or {}).get('abbreviation'),
                'home_away': home_away,
                'kickoff_utc': competition.get('date'),
                'provider': provider,
                'team_spread': team_spread,
                'over_under': over_under,
                'implied_team_points': implied_team_points,
            })
    return pd.DataFrame(rows)


def fetch_espn_player_card_news(player_id: str, player_name: str) -> pd.DataFrame:
    """One player's ESPN player-card fantasy blurbs (News / Spin / ESPN Fantasy Projection,
    whichever the page currently has) — confirmed live 2026-09-29 that this content is
    server-rendered HTML (plain requests gets it, no browser/JS needed), under
    <p class="FantasyNews__item">...<b class="FantasyNews__label">CATEGORY</b>: <span>TEXT</span>
    </p>. The trailing name slug in the URL is cosmetic (ESPN resolves the page by id alone), so a
    bare id-only URL works for any player.
    """
    url = ESPN_PLAYER_CARD_URL_TEMPLATE.format(player_id=player_id)
    response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}, timeout=20)
    response.raise_for_status()
    return parse_espn_player_card_news(response.text, str(player_id), player_name)


def parse_espn_player_card_news(html: str, player_id: str, player_name: str) -> pd.DataFrame:
    """Raw player-card HTML -> one row per blurb category present (see
    fetch_espn_player_card_news). A page with none of these blocks (bye week, no recent activity)
    comes back as an empty (but valid) DataFrame, not an error.

    The 'News' item (only that one, confirmed live 2026-09-29) carries TWO <span> children — a
    relative timestamp (class FantasyNews__relDate, e.g. '11 hours ago') before the real text
    (class FantasyNews__content) — so this prefers .FantasyNews__content when present and falls
    back to the last <span> otherwise (Spin/Projection items only ever have the one, untagged)."""
    soup = BeautifulSoup(html, 'html.parser')
    rows = []
    for item in soup.select('p.FantasyNews__item'):
        label = item.select_one('b.FantasyNews__label')
        span = item.select_one('span.FantasyNews__content')
        if span is None:
            spans = item.select('span')
            span = spans[-1] if spans else None
        if label is None or span is None:
            continue
        category = label.get_text(strip=True).rstrip(':').strip()
        text = span.get_text(strip=True)
        if category and text:
            rows.append({'player_id': player_id, 'player_name': player_name, 'category': category, 'text': text})
    return pd.DataFrame(rows, columns=['player_id', 'player_name', 'category', 'text'])


def fetch_nflverse_player_stats(season: int) -> pd.DataFrame:
    """Weekly player stats for one NFL season from the public nflverse-data release (no auth, CSV)."""
    season_stats = pd.read_csv(NFLVERSE_PLAYER_STATS_URL_TEMPLATE.format(season=season), low_memory=False)
    season_stats = season_stats[season_stats['season'] == season].copy()
    return season_stats[season_stats['position'].isin(OFFENSE_POSITIONS)]


def fetch_nflverse_kicking_stats(season: int) -> pd.DataFrame:
    """Season-aggregated kicking stats (FG by distance band, PAT) for one NFL season from the
    public nflverse-data release (no auth, CSV) — the raw historical basis for the kicker
    projection model (see support_kicker_model.py). Read from the same weekly stats_player file
    as every other position (see NFLVERSE_PLAYER_STATS_URL_TEMPLATE), then summarized by
    summarize_nflverse_kicking_season.
    """
    weekly = pd.read_csv(NFLVERSE_PLAYER_STATS_URL_TEMPLATE.format(season=season), low_memory=False)
    return summarize_nflverse_kicking_season(weekly, season)


def summarize_nflverse_kicking_season(weekly: pd.DataFrame, season: int) -> pd.DataFrame:
    """Weekly nflverse rows (all positions) -> one row per kicker per season. Weekly rows summed
    here (support_schema's kicker_stats_season wants season totals + games played, not
    week-by-week detail — the model only needs per-game rates). Only position 'K' rows count: the
    all-position file has fg_/pat_ columns on every player (zeros), which would otherwise turn
    every offensive player into a zero-attempt 'kicker'.
    """
    season_rows = weekly[
        (weekly['season'] == season) & (weekly['season_type'] == 'REG') & (weekly['position'] == 'K')
    ].copy()
    numeric_cols = [
        c for c in season_rows.columns
        if c.startswith(('fg_', 'pat_')) and pd.api.types.is_numeric_dtype(season_rows[c])
    ]
    # Group by player+season only (not team): a kicker traded mid-season would otherwise produce
    # two rows sharing the same (player_id, season) primary key, and the second would silently
    # get dropped by append_rows' duplicate-key skip. 'team' takes the most recent one instead.
    season_rows = season_rows.sort_values('week')
    season_totals = season_rows.groupby(['player_id', 'player_display_name', 'season'], as_index=False).agg(
        team=('team', 'last'), games=('week', 'nunique'), **{col: (col, 'sum') for col in numeric_cols},
    )
    return season_totals


def fetch_nflverse_snap_counts(season: int) -> pd.DataFrame:
    """Per-game offense/defense/special-teams snap counts and shares for one season (nflverse,
    sourced from Pro Football Reference — keyed by pfr_player_id, not gsis id)."""
    return pd.read_csv(NFLVERSE_SNAP_COUNTS_URL_TEMPLATE.format(season=season), low_memory=False)


def fetch_nflverse_injuries(season: int) -> pd.DataFrame:
    """The official weekly NFL injury report for one season (nflverse, keyed by gsis_id): game status
    (report_status) AND practice participation (practice_status: Did Not Participate / Limited / Full) —
    the practice part ESPN's injury feed lacks. One row per player-week, the week's latest report."""
    return pd.read_csv(NFLVERSE_INJURIES_URL_TEMPLATE.format(season=season), low_memory=False)


def fetch_nflverse_depth_charts(season: int) -> pd.DataFrame:
    """Daily depth-chart snapshots for one season (nflverse, scraped from ESPN; dt = snapshot time),
    every position incl. special teams (KR / PR / PK), with espn_id and gsis_id. The whole history
    since the offseason comes back each time (~700k rows by November)."""
    return pd.read_csv(NFLVERSE_DEPTH_CHARTS_URL_TEMPLATE.format(season=season), low_memory=False)


def fetch_nflverse_play_by_play(season: int) -> pd.DataFrame:
    """Every play of one NFL season (all ~370 nflverse columns, no filtering — rushing, passing air
    yards, returns, kicks... are all derived from this one table later), public nflverse-data release."""
    plays = pd.read_csv(NFLVERSE_PBP_URL_TEMPLATE.format(season=season), low_memory=False)
    return plays[plays['season'] == season].copy()


def fetch_nflverse_players() -> pd.DataFrame:
    """nflverse's player master — carries espn_id next to gsis_id and pfr_id, so nflverse rows
    can be joined to our ESPN player_id exactly instead of by name (99.8% of ESPN players with
    week 1 2026 stats matched, checked 2026-09-14)."""
    return pd.read_csv(NFLVERSE_PLAYERS_URL, dtype=str, low_memory=False)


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


def parse_espn_injury_entry(entry: dict) -> dict:
    """One ESPN injury entry (league feed or athlete endpoint) -> the fields we keep.

    Fixed 2026-12-08: the body part, the ESPN return date and the long comment used to be dropped —
    'injury_type' held the STATUS word ('questionable'), expected_return was always empty and the
    long comment (where e.g. "Dike will be sidelined for the rest of the 2026 season" lives) was
    lost whenever a short comment existed. The real data sits in entry['details']: type (body part,
    e.g. 'Knee - MCL'), detail ('Surgery', 'Soreness'), side and returnDate."""
    details = entry.get('details') or {}
    body_part = details.get('type')
    detail = details.get('detail')
    if body_part and detail and detail != 'Not Specified':
        body_part = f'{body_part} ({detail})'
    return_date = details.get('returnDate')
    return {
        'status': entry.get('status'),
        'injury_type': body_part or (entry.get('type') or {}).get('description'),
        'expected_return': str(return_date)[:10] if return_date else None,
        'report_date': entry.get('date'),
        'note': entry.get('shortComment'),
        'long_note': entry.get('longComment'),
    }


def fetch_espn_injuries() -> pd.DataFrame:
    """League-wide current injury report from ESPN's public site API (no auth). NOTE: a player can
    silently drop out of this feed while still injured (Puka Nacua, IR + MCL surgery 2026-11-22,
    was absent by 2026-12-08) — fetch_espn_athlete_injury covers those."""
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
                **parse_espn_injury_entry(entry),
            })
    return pd.DataFrame(rows)


def parse_espn_athlete_injury(payload: dict, player_id: str) -> dict | None:
    """The athlete endpoint (ESPN_ATHLETE_URL_TEMPLATE) -> one row shaped like fetch_espn_injuries'
    rows from the athlete's most recent injury entry, or None when ESPN lists no injury."""
    athlete = payload.get('athlete', payload) or {}
    injuries = athlete.get('injuries') or []
    if not injuries:
        return None
    latest = sorted(injuries, key=lambda e: str(e.get('date') or ''))[-1]
    row = parse_espn_injury_entry(latest)
    row['report_date'] = str(row['report_date'])[:16] + 'Z' if row['report_date'] else None   # '2026-11-22T01:25:00.000+00:00' -> feed format
    return {'espn_athlete_id': str(player_id), 'player_name': athlete.get('displayName'),
            'team': (athlete.get('team') or {}).get('abbreviation'), **row}


def fetch_espn_athlete_injury(player_id: str) -> dict | None:
    """Single-player injury from ESPN's athlete endpoint (no auth) — used for players who dropped
    out of the league feed while their last known status was still not ACTIVE."""
    response = requests.get(ESPN_ATHLETE_URL_TEMPLATE.format(player_id=player_id), timeout=20)
    response.raise_for_status()
    return parse_espn_athlete_injury(response.json(), player_id)


def read_manual_import(path: str, column_map: dict) -> pd.DataFrame:
    """Read a manually exported CSV/XLSX and rename its columns per column_map (source -> target)."""
    if Path(path).suffix.lower() == '.csv':
        raw = pd.read_csv(path)
    else:
        raw = pd.read_excel(path)
    return raw.rename(columns=column_map)


def parse_espn_bye_weeks(raw_pro_schedule: dict) -> dict:
    """{NFL team abbreviation: bye week} out of the same pro-schedule payload the weekly pool pull
    already fetches. Keyed through PRO_TEAM_MAP so the abbreviations match the nfl_team column
    everywhere else (ESPN's own 'abbrev' field spells some teams differently)."""
    teams = raw_pro_schedule.get('settings', {}).get('proTeams', [])
    return {
        PRO_TEAM_MAP.get(team['id']): team['byeWeek']
        for team in teams if team.get('id') and team.get('byeWeek')
    }


def fetch_espn_bye_weeks(league_id: int, season: int, swid: str, espn_s2: str) -> dict:
    """This season's bye week per NFL team — the weeks a roster spot cannot score at all."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    return parse_espn_bye_weeks(league.espn_request.get_pro_schedule())
