"""Our own weekly D/ST scoring — a DIFFERENT, simpler mechanism than the season D/ST model
(fantasy_2026_engine_v031.build_dst_board, a regression calibrated once on 2025 season counting
stats): this maps ESPN's own per-week D/ST projected_breakdown (points-allowed bands, yards-
allowed bands, sacks, takeaways, blocks, safeties, D/ST+return TDs — confirmed live 2026-09-09,
espn_api's League.box_scores(week)) directly onto this league's REAL scoring rules
(support_sources.fetch_espn_league_scoring_settings), the same "apply the league's actual point
value to each category" pattern already used for kickers (support_kicker_model.py).

Points-allowed and yards-allowed bands are mutually-exclusive, probability-weighted expected
values in ESPN's breakdown (a defense can only actually land in one band each week, so a
fractional value like 0.35 means "35% chance this is the band"), not simple counts — scored
exactly like a probability-weighted category, same idea as the season model's own pa_band/ya_band
math. Two of ESPN's bands (points allowed 22-27, yards allowed 300-349) have no rule at all in
this league (worth 0), so they stay unmapped. Yards allowed under 100 (YA100, +5.0) IS mapped —
an earlier version of this module assumed ESPN never publishes that field, but week 1 actuals
(2026-09-14) carry 'defensiveLessThan100YardsAllowed' like every other band.

Touchdowns (interception/fumble/punt-return/kickoff-return/blocked-kick-return) all score the
same 6.0 in this league, so this uses ONLY the one CONSOLIDATED field
('defensivePlusSpecialTeamsTouchdowns') rather than summing the individual return-TD fields too —
summing both would double-count the same touchdowns.
"""
from __future__ import annotations

DST_BAND_TO_ABBR = {
    'defensive0PointsAllowed': 'PA0', 'defensive1To6PointsAllowed': 'PA1',
    'defensive7To13PointsAllowed': 'PA7', 'defensive14To17PointsAllowed': 'PA14',
    'defensive18To21PointsAllowed': 'PA18', 'defensive28To34PointsAllowed': 'PA28',
    'defensive35To45PointsAllowed': 'PA35', 'defensive45PlusPointsAllowed': 'PA46',
    'defensiveLessThan100YardsAllowed': 'YA100', 'defensive100To199YardsAllowed': 'YA199', 'defensive200To299YardsAllowed': 'YA299',
    'defensive350To399YardsAllowed': 'YA399', 'defensive400To449YardsAllowed': 'YA449',
    'defensive450To499YardsAllowed': 'YA499', 'defensive500To549YardsAllowed': 'YA549',
    'defensive550PlusYardsAllowed': 'YA550',
}
DST_COUNTING_STAT_TO_ABBR = {
    'defensiveSacks': 'SK', 'defensiveInterceptions': 'INT', 'defensiveFumbles': 'FR',
    'defensiveSafeties': 'SF', 'defensiveBlockedKicks': 'BLKK',
    'defensivePlusSpecialTeamsTouchdowns': 'PRTD',  # all return/D-ST TD abbrs share 6.0 in this league
    'kickoffReturnYards': 'KR', 'puntReturnYards': 'PR',
}


def compute_week_dst_points(week_breakdown: dict, points_by_abbr: dict) -> float:
    """One D/ST's per-week projected_breakdown (espn_api's League.box_scores(week)) -> this
    league's real points, summed across every band/stat this project has a rule for. Any
    breakdown field not in DST_BAND_TO_ABBR/DST_COUNTING_STAT_TO_ABBR (raw stat ids, tackles,
    passes defensed — categories this league doesn't score for D/ST) is simply ignored.
    """
    total = 0.0
    for field, abbr in {**DST_BAND_TO_ABBR, **DST_COUNTING_STAT_TO_ABBR}.items():
        value = week_breakdown.get(field) or 0.0
        total += value * points_by_abbr.get(abbr, 0.0)
    return total
