"""Entry point — level 5 (roster/league meta): pull current ESPN league rosters into
5_roster_espn_league_y.xlsx.

Needs SWID/espn_s2 auth cookies for this private league, read from environment variables
ESPN_SWID / ESPN_S2, or from season_tools/.env (gitignored; support_sources.get_espn_credentials
reads it, real environment variables still win if both are set).

Uses the espn_api library's League object directly rather than raw HTTP requests — an earlier
version hand-rolled the request to fantasy.espn.com and hit that domain's bot-protection (403,
then a served HTML page instead of JSON once a browser-like User-Agent was added). espn_api
handles that, and hands back real team names and player positions directly, closing two gaps an
earlier version of this script had to leave as known-untested holes.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from espn_api.football import League

from support_schema import get_league_config
from support_sources import get_espn_credentials, pulled_at_timestamp
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import replace_snapshot, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '5_roster_espn_league_y'


def run() -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)

    as_of_date = pulled_at_timestamp()[:10]
    rows = []
    for team in league.teams:
        for player in team.roster:
            rows.append({
                'team': team.team_name,
                'player_id': str(player.playerId),
                'player_name': player.name,
                'pos': player.position,
                'roster_slot': player.lineupSlot,
                'as_of_date': as_of_date,
            })
    normalized = pd.DataFrame(rows)

    findings = validate_dataframe(normalized, WORKBOOK, 'current_rosters')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    path = workbook_path(BASE_DIR, WORKBOOK)
    written = replace_snapshot(path, WORKBOOK, 'current_rosters', normalized)
    print(f'wrote {written} row(s) to {path.name}/current_rosters')


if __name__ == '__main__':
    run()
