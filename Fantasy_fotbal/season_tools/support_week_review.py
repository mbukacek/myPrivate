"""Week review — the pure logic behind run_analyze_week_review.py: which estimate counts as "the
last one before kickoff", our own expected CTP for that estimate, the best lineup a team could
have started, automatic per-player flags and the templated Czech summaries.

Works only on DataFrames already read from the workbooks; nothing here fetches or writes.

Estimate history comes from two logs (build_estimate_history):
  - 'pool'   — 2_proj_espn_global_w_<week>.xlsx/pool_proj_log: every player, full raw projection
               (K and D/ST included), league-scored total. Exists from 2026-09-14 on.
  - 'lineup' — week_proj_log (offense raw stats) + 4_scoring_external_league_w_<week>.xlsx/
               week_score_log (league-scored total): rostered players only, but it's what holds
               week 1's pre-kickoff estimates (pulled 2026-09-09), since the pool log didn't exist yet.
The last estimate is the latest row pulled before the player's own kickoff; with none, the
earliest row after kickoff (closest to what the estimate was when the game started) — flagged.
"""
from __future__ import annotations

import pandas as pd

from support_kicker_model import build_points_by_abbr, compute_kicker_points, map_espn_week_breakdown_to_bands
from support_league_scoring_model import parse_stat_json
from support_offense_model import fumble_points_per_lost, return_points_per_unit
from support_schema import get_stat_metric_columns, get_week_extra_stat_columns
from support_transform import compute_game_state, espn_stat_ids_to_names
from support_week_ctp_model import build_week_ctp_rows
from support_week_dst_model import compute_week_dst_points
from support_workbook_io import is_missing_value

OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')


def get_lineup_slot_rules() -> list:
    """(slot, eligible positions, count), most restrictive first — this league's starting lineup
    (mSettings lineupSlotCounts, 2026-09-14): QB, 2 RB, 2 WR, WR/TE, 2 RB/WR/TE flex, D/ST, K."""
    return [
        ('QB', ('QB',), 1), ('K', ('K',), 1), ('D/ST', ('D/ST',), 1),
        ('RB', ('RB',), 2), ('WR', ('WR',), 2),
        ('WR/TE', ('WR', 'TE'), 1), ('RB/WR/TE', ('RB', 'WR', 'TE'), 2),
    ]


def get_review_metric_pairs() -> list:
    """Offense metrics shown as actual next to proj_ in the Players sheet."""
    return [
        'pass_att', 'pass_yd', 'pass_td', 'interceptions', 'rush_att', 'rush_yd', 'rush_td',
        'targets', 'rec', 'rec_yd', 'rec_td', 'fumbles_lost', 'return_yd',
    ]


def get_player_review_columns() -> list:
    pairs = []
    for metric in get_review_metric_pairs():
        pairs += [metric, f'proj_{metric}']
    return (
        ['team', 'week', 'slot', 'is_starter', 'in_optimal_lineup', 'player_id', 'player_name', 'pos', 'nfl_team',
         'opponent', 'kickoff_utc', 'game_state', 'actual_pts', 'exp_espn_pts', 'exp_our_ctp', 'delta_vs_espn_exp',
         'delta_vs_our_ctp', 'espn_actual_pts', 'calc_quality', 'estimate_timing', 'estimate_source',
         'estimate_pulled_at', 'first_estimate_pts', 'estimates_before_kickoff', 'injury_status']
        + pairs
        + ['fg_made', 'fg_missed', 'pat_made', 'pat_missed', 'dst_points_allowed', 'dst_yards_allowed',
           'dst_sacks', 'dst_takeaways', 'dst_td']
        + ['pts_yardage', 'pts_td', 'pts_bonus', 'pts_turnover', 'pts_return', 'pts_kicking', 'pts_dst', 'pts_other']
        + ['offense_pct', 'st_pct', 'target_share', 'flags', 'auto_summary', 'claude_note']
    )


def get_flag_legend() -> dict:
    """flag code -> (short Czech phrase used in auto_summary, rule)."""
    return {
        'GAME_PENDING': ('zápas ještě neskončil', 'výkop ještě nebyl nebo zápas běží — body nejsou konečné'),
        'NO_GAME': ('bez zápasu', 'tým tento týden nehraje (bye) nebo hráč nemá NFL tým'),
        'DNP': ('nenastoupil', 'zápas skončil a hráč nemá žádnou statistiku (neaktivní/zraněný)'),
        'BOOM': ('výrazně nad odhadem', 'skutečnost ≥ odhad ESPN + max(6 b., 50 % odhadu)'),
        'BUST': ('výrazně pod odhadem', 'skutečnost ≤ odhad ESPN − max(6 b., 50 % odhadu)'),
        'TD_HEAVY': ('body hlavně z TD', 'body za TD ≥ 60 % bodů a celkem ≥ 10 b.'),
        'NO_TD': ('bez TD, ač se čekal', 'odhad TD ≥ 0,5 a skutečně 0 TD'),
        'YARDS_UP': ('výrazně víc yardů', 'yardy (QB passing, jinak běh+příjem) > 150 % odhadu (odhad ≥ 30)'),
        'YARDS_DOWN': ('málo yardů', 'yardy < 60 % odhadu (odhad ≥ 30)'),
        'VOLUME_UP': ('víc příležitostí', 'pokusy (QB přihrávky, jinak běhy+targety) > 135 % odhadu (odhad ≥ 4)'),
        'VOLUME_DOWN': ('méně příležitostí', 'pokusy < 65 % odhadu (odhad ≥ 4)'),
        'LOW_SNAPS': ('pod 50 % snapů', 'RB/WR/TE s podílem útočných snapů < 50 % (nflverse), odhad ≥ 5 b.'),
        'BONUS': ('bonus za yardy / dlouhý TD', 'bonusové body ≥ 1'),
        'TURNOVER': ('ztráta míče', 'aspoň 1 INT nebo ztracený fumble'),
        'RETURN_PTS': ('body z returnů', 'body za kick/punt returny ≥ 3'),
        'INJURY_TAG': ('zdravotní status', 'ESPN injury status jiný než ACTIVE'),
        'ESTIMATE_MOVED': ('odhad se před zápasem pohnul', 'poslední odhad se liší od prvního zalogovaného o ≥ 3 b.'),
        'ESTIMATE_AFTER_KICKOFF': ('odhad až z doby po výkopu', 'žádný zalogovaný odhad před výkopem — použit první po něm'),
        'BENCHED_BOOM': ('seděl na lavičce, patřil do sestavy', 'hráč z lavičky je v nejlepší možné sestavě'),
        'STARTED_NOT_OPTIMAL': ('startoval, lepší volba seděla', 'startující hráč není v nejlepší možné sestavě'),
        'K_MISS': ('minutý kop', 'aspoň 1 minutý FG nebo PAT'),
        'DST_BLOWUP': ('obrana inkasovala 28+', 'D/ST obdržela ≥ 28 bodů'),
        'DST_TAKEAWAYS': ('3+ získané míče', 'D/ST: interceptions + fumble recoveries ≥ 3'),
        'CALC_DIFF': ('naše skóre ≠ ESPN', 'náš přepočet skutečných statistik se liší od součtu ESPN'),
    }


def _num(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def _opt(value):
    return None if is_missing_value(value) else float(value)


def _first_present(*values):
    for value in values:
        if not is_missing_value(value) and value != '':
            return value
    return None


def find_optimal_lineup(roster: pd.DataFrame, points_col: str) -> set:
    """player_ids of the highest-scoring legal lineup from one team's roster (IR excluded).
    Greedy fill, most restrictive slot first, is exact for this league: QB/K/D-ST are disjoint and
    WR/TE is nested inside the RB/WR/TE flex, so any better lineup could be swapped into this
    one slot by slot without losing points."""
    candidates = roster[roster['slot'] != 'IR'].copy()
    candidates['_pts'] = [_num(value) for value in candidates[points_col]]
    candidates = candidates.sort_values('_pts', ascending=False, kind='stable')
    chosen = set()
    for _, positions, count in get_lineup_slot_rules():
        eligible = candidates[candidates['pos'].isin(positions) & ~candidates['player_id'].isin(chosen)]
        chosen.update(eligible['player_id'].head(count))
    return chosen


def build_estimate_history(pool_proj_log: pd.DataFrame, week_proj_log: pd.DataFrame, week_score_log: pd.DataFrame) -> pd.DataFrame:
    """Both estimate logs (see module docstring) -> one table: player_id, pulled_at,
    estimate_source, proj_pts, injury_status, raw_proj_json and every proj_ metric. A 'lineup'
    row's proj_pts is the league-scored total published WITH that same box-score pull
    (proj_fantasy_pts_published) — never a total from a different pull: week 1's first report
    paired 2026-09-09 20:42 raw stats with an 08:30 total, and Ray Davis showed ESPN 11.0 next to
    our CTP 1.5 from the same "estimate". week_score_log (latest total at or before the pull) only
    fills a row that carries no published total of its own."""
    proj_cols = [f'proj_{m}' for m in get_stat_metric_columns()] + [f'proj_{m}' for m in get_week_extra_stat_columns()]
    columns = ['player_id', 'pulled_at', 'estimate_source', 'proj_pts', 'injury_status', 'raw_proj_json'] + proj_cols
    frames = []
    if len(pool_proj_log) > 0:
        pool = pool_proj_log.rename(columns={'proj_fantasy_pts_published': 'proj_pts'}).copy()
        pool['estimate_source'] = 'pool'
        frames.append(pool.reindex(columns=columns))
    if len(week_proj_log) > 0:
        lineup = week_proj_log.copy()
        lineup['player_id'] = lineup['player_id'].astype(str)
        lineup = lineup.drop_duplicates(subset=['player_id', 'pulled_at'])
        lineup['estimate_source'] = 'lineup'
        lineup['_ts'] = pd.to_datetime(lineup['pulled_at'], utc=True)
        lineup = lineup.sort_values('_ts')
        published = lineup['proj_fantasy_pts_published'] if 'proj_fantasy_pts_published' in lineup.columns else pd.Series(index=lineup.index, dtype=float)
        lineup['proj_pts'] = pd.to_numeric(published, errors='coerce')
        if len(week_score_log) > 0 and lineup['proj_pts'].isna().any():
            scores = week_score_log[['player_id', 'pulled_at', 'week_score_pts']].copy()
            scores['player_id'] = scores['player_id'].astype(str)
            scores = scores.drop_duplicates(subset=['player_id', 'pulled_at'])
            scores['_ts'] = pd.to_datetime(scores['pulled_at'], utc=True)
            scores = scores.drop(columns='pulled_at').sort_values('_ts')
            lineup = pd.merge_asof(lineup, scores, on='_ts', by='player_id', direction='backward')
            lineup['proj_pts'] = lineup['proj_pts'].fillna(lineup['week_score_pts'])
        frames.append(lineup.reindex(columns=columns))
    if not frames:
        return pd.DataFrame(columns=columns)
    history = pd.concat([frame for frame in frames if len(frame) > 0], ignore_index=True)
    history['player_id'] = history['player_id'].astype(str)
    return history.sort_values(['player_id', 'pulled_at']).reset_index(drop=True)


def select_last_estimate(player_history: pd.DataFrame, kickoff_utc) -> tuple:
    """One player's estimate rows -> (estimate dict or None, timing). timing: 'pre_kickoff' (latest
    row pulled before kickoff), 'after_kickoff' (no such row — earliest row after kickoff),
    'no_kickoff' (no game — latest row) or 'no_estimate'. On an identical pulled_at the pool row
    wins (it carries the full raw projection)."""
    if len(player_history) == 0:
        return None, 'no_estimate'
    ordered = player_history.assign(_rank=player_history['estimate_source'].map({'lineup': 0, 'pool': 1}).fillna(0))
    ordered = ordered.sort_values(['pulled_at', '_rank'], kind='stable')
    if is_missing_value(kickoff_utc) or not kickoff_utc:
        return ordered.iloc[-1].to_dict(), 'no_kickoff'
    # pulled_at and kickoff_utc share one ISO-8601 'Z' format, so string order is time order.
    before = ordered[ordered['pulled_at'] < kickoff_utc]
    if len(before) > 0:
        return before.iloc[-1].to_dict(), 'pre_kickoff'
    after = ordered[ordered['pulled_at'] >= kickoff_utc].sort_values(['pulled_at', '_rank'], ascending=[True, False], kind='stable')
    return after.iloc[0].to_dict(), 'after_kickoff'


def scoring_context_from_rules(league_scoring_rules: pd.DataFrame) -> dict:
    """4_scoring_calc_league_y.xlsx/league_scoring_rules ('ABBR — label', value) -> the point values
    our weekly CTP methodology uses (same flattened rules run_build_week_ctp.py applies)."""
    settings = pd.DataFrame({
        'abbr': [str(name).split()[0] for name in league_scoring_rules['rule_name']],
        'points': pd.to_numeric(league_scoring_rules['value']),
    })
    return {
        'fumble_point_value': fumble_points_per_lost(settings),
        'return_point_rates': return_points_per_unit(settings),
        'points_by_abbr': build_points_by_abbr(settings),
    }


def compute_our_week_ctp(estimate: dict, player: dict, scoring_context: dict):
    """Our weekly CTP methodology (support_week_ctp_model: core + fumbles + returns for offense,
    ESPN-breakdown K/D-ST scoring) applied to one estimate row. K/D-ST need the raw projection,
    which only 'pool' rows carry — None otherwise."""
    pos = player['pos']
    if pos in OFFENSE_POSITIONS:
        row = {key: value for key, value in estimate.items() if str(key).startswith('proj_')}
        row.update({
            'player_id': player['player_id'], 'player_name': player['player_name'], 'pos': pos, 'team': player.get('team'),
            'nfl_team': player.get('nfl_team'), 'week': player.get('week'), 'source_data_as_of': estimate.get('pulled_at'),
        })
        result = build_week_ctp_rows(
            pd.DataFrame([row]), scoring_context['fumble_point_value'], scoring_context['return_point_rates'], as_of_date='',
        )
        return float(result.iloc[0]['week_ctp']) if len(result) else None
    breakdown = espn_stat_ids_to_names(parse_stat_json(estimate.get('raw_proj_json')))
    if not breakdown:
        return None
    if pos == 'K':
        return round(compute_kicker_points(map_espn_week_breakdown_to_bands(breakdown), scoring_context['points_by_abbr']), 2)
    if pos == 'D/ST':
        return round(compute_week_dst_points(breakdown, scoring_context['points_by_abbr']), 2)
    return None


def _yards(player: dict, prefix: str):
    if player['pos'] == 'QB':
        return player.get(f'{prefix}pass_yd')
    rush, rec = player.get(f'{prefix}rush_yd'), player.get(f'{prefix}rec_yd')
    if rush is None and rec is None:
        return None
    return _num(rush) + _num(rec)


def _opportunities(player: dict, prefix: str):
    if player['pos'] == 'QB':
        return player.get(f'{prefix}pass_att')
    rush, targets = player.get(f'{prefix}rush_att'), player.get(f'{prefix}targets')
    if rush is None and targets is None:
        return None
    return _num(rush) + _num(targets)


def _touchdowns(player: dict, prefix: str):
    keys = ('pass_td', 'rush_td') if player['pos'] == 'QB' else ('rush_td', 'rec_td')
    values = [player.get(f'{prefix}{key}') for key in keys]
    if all(value is None for value in values):
        return None
    return sum(_num(value) for value in values)


def build_player_flags(player: dict) -> list:
    """Automatic flags for one assembled player row (see get_flag_legend for each rule)."""
    flags = []
    state = player.get('game_state')
    if state in ('not_started', 'in_progress'):
        flags.append('GAME_PENDING')
    elif state == 'no_game':
        flags.append('NO_GAME')
    final = state == 'final'
    has_stats = bool(player.get('has_stats'))
    if final and not has_stats:
        flags.append('DNP')

    actual, expected = player.get('actual_pts'), player.get('exp_espn_pts')
    if final and has_stats and actual is not None and expected is not None:
        margin = max(6.0, 0.5 * expected)
        if actual - expected >= margin:
            flags.append('BOOM')
        elif expected - actual >= margin:
            flags.append('BUST')

    if final and has_stats:
        pos = player['pos']
        if actual is not None and actual >= 10 and _num(player.get('pts_td')) >= 0.6 * actual:
            flags.append('TD_HEAVY')
        if pos in OFFENSE_POSITIONS:
            proj_tds, tds = _touchdowns(player, 'proj_'), _touchdowns(player, '')
            if proj_tds is not None and proj_tds >= 0.5 and not tds:
                flags.append('NO_TD')
            proj_yards, yards = _yards(player, 'proj_'), _num(_yards(player, ''))
            if proj_yards is not None and proj_yards >= 30:
                if yards > 1.5 * proj_yards:
                    flags.append('YARDS_UP')
                elif yards < 0.6 * proj_yards:
                    flags.append('YARDS_DOWN')
            proj_opps, opps = _opportunities(player, 'proj_'), _num(_opportunities(player, ''))
            if proj_opps is not None and proj_opps >= 4:
                if opps > 1.35 * proj_opps:
                    flags.append('VOLUME_UP')
                elif opps < 0.65 * proj_opps:
                    flags.append('VOLUME_DOWN')
            offense_pct = player.get('offense_pct')
            if pos != 'QB' and offense_pct is not None and offense_pct < 0.5 and _num(expected) >= 5:
                flags.append('LOW_SNAPS')
            if _num(player.get('interceptions')) + _num(player.get('fumbles_lost')) >= 1:
                flags.append('TURNOVER')
        if _num(player.get('pts_bonus')) >= 1:
            flags.append('BONUS')
        if _num(player.get('pts_return')) >= 3:
            flags.append('RETURN_PTS')
        if pos == 'K' and _num(player.get('fg_missed')) + _num(player.get('pat_missed')) >= 1:
            flags.append('K_MISS')
        if pos == 'D/ST':
            if _num(player.get('dst_points_allowed')) >= 28:
                flags.append('DST_BLOWUP')
            if _num(player.get('dst_takeaways')) >= 3:
                flags.append('DST_TAKEAWAYS')
        if player.get('calc_quality') == 'DIFFERS_FROM_ESPN':
            flags.append('CALC_DIFF')

    injury = player.get('injury_status')
    if injury and injury not in ('ACTIVE', 'NORMAL'):
        flags.append('INJURY_TAG')
    first = player.get('first_estimate_pts')
    if expected is not None and first is not None and abs(expected - first) >= 3:
        flags.append('ESTIMATE_MOVED')
    if player.get('estimate_timing') == 'after_kickoff':
        flags.append('ESTIMATE_AFTER_KICKOFF')
    if final and player.get('in_optimal_lineup') and not player.get('is_starter') and _num(actual) > 0:
        flags.append('BENCHED_BOOM')
    if final and player.get('is_starter') and not player.get('in_optimal_lineup'):
        flags.append('STARTED_NOT_OPTIMAL')
    return flags


def _fmt(value, digits: int = 0) -> str:
    if value is None:
        return '–'
    return f'{value:.{digits}f}'.replace('.', ',')


def build_player_summary(player: dict, flags: list) -> str:
    """Templated one-line Czech explanation: points vs estimate, the stat line that drove it, flags."""
    legend = get_flag_legend()
    parts = []
    actual, expected = player.get('actual_pts'), player.get('exp_espn_pts')
    if 'GAME_PENDING' in flags:
        parts.append(f"Zápas ještě neskončil (výkop {player.get('kickoff_utc') or '?'} UTC), odhad {_fmt(expected, 1)} b.")
    elif 'NO_GAME' in flags:
        parts.append('Tento týden bez zápasu.')
    elif 'DNP' in flags:
        parts.append(f'Nenastoupil: 0 b. proti odhadu {_fmt(expected, 1)} b.')
    else:
        delta = None if actual is None or expected is None else actual - expected
        parts.append(f"{_fmt(actual, 1)} b. (odhad {_fmt(expected, 1)}, {'+' if delta is not None and delta >= 0 else ''}{_fmt(delta, 1)}).")
        pos = player['pos']
        if pos == 'QB':
            parts.append(
                f"{_fmt(_num(player.get('pass_yd')))} yd přihrávkami / {_fmt(_num(player.get('pass_td')))} TD / {_fmt(_num(player.get('interceptions')))} INT "
                f"(odhad {_fmt(player.get('proj_pass_yd'))} yd / {_fmt(player.get('proj_pass_td'), 1)} TD), "
                f"běh {_fmt(_num(player.get('rush_yd')))} yd / {_fmt(_num(player.get('rush_td')))} TD."
            )
        elif pos in OFFENSE_POSITIONS:
            snaps = player.get('offense_pct')
            snap_text = f", {round(snaps * 100):d} % snapů" if snaps is not None else ''
            parts.append(
                f"{_fmt(_num(player.get('rush_att')))} běhů + {_fmt(_num(player.get('targets')))} targetů (odhad {_fmt(_opportunities(player, 'proj_'), 1)}), "
                f"{_fmt(_yards(player, ''))} yd (odhad {_fmt(_yards(player, 'proj_'))}), "
                f"{_fmt(_touchdowns(player, '') or 0.0)} TD (odhad {_fmt(_touchdowns(player, 'proj_'), 1)}){snap_text}."
            )
        elif pos == 'K':
            parts.append(f"FG {_fmt(_num(player.get('fg_made')))} (minul {_fmt(_num(player.get('fg_missed')))}), PAT {_fmt(_num(player.get('pat_made')))}.")
        elif pos == 'D/ST':
            parts.append(
                f"Obdržela {_fmt(player.get('dst_points_allowed'))} b. / {_fmt(player.get('dst_yards_allowed'))} yd, "
                f"{_fmt(_num(player.get('dst_sacks')))} sacků, {_fmt(_num(player.get('dst_takeaways')))} získaných míčů, "
                f"returny {_fmt(_num(player.get('pts_return')), 1)} b."
            )
    phrases = []
    for flag in flags:
        if flag in ('GAME_PENDING', 'NO_GAME', 'DNP'):
            continue
        phrase = legend[flag][0]
        if flag == 'INJURY_TAG':
            phrase = f"{phrase}: {player.get('injury_status')}"
        phrases.append(phrase)
    if phrases:
        parts.append('Signály: ' + '; '.join(phrases) + '.')
    return ' '.join(parts)


def _records_by_id(df: pd.DataFrame) -> dict:
    if len(df) == 0:
        return {}
    return {str(record['player_id']): record for record in df.to_dict('records')}


def build_player_rows(
    roster_week: pd.DataFrame, week_stats: pd.DataFrame, week_actual_calc: pd.DataFrame, pool_proj_current: pd.DataFrame,
    estimate_history: pd.DataFrame, usage_week: pd.DataFrame, scoring_context: dict, now_utc: str,
    injury_status_by_id: dict | None = None,
) -> pd.DataFrame:
    """One row per roster spot (5_roster_espn_league_y.xlsx/starters_by_week for the week), joined
    with the real week, the last estimate and usage, then flagged and summarized.
    injury_status_by_id (latest 3_news_espn_global_y.xlsx/injury_log status per player) only fills
    injury_status when neither the estimate nor the pool carries one — typically a player ESPN had
    stopped projecting at all (an inactive player drops out of the projection pool)."""
    stats_by_id = _records_by_id(week_stats)
    calc_by_id = _records_by_id(week_actual_calc)
    pool_by_id = _records_by_id(pool_proj_current)
    usage_by_id = _records_by_id(usage_week)
    game_by_team = {}
    for record in list(pool_by_id.values()) + list(stats_by_id.values()):
        if not is_missing_value(record.get('kickoff_utc')) and record.get('nfl_team') not in game_by_team:
            game_by_team[record.get('nfl_team')] = (record.get('kickoff_utc'), record.get('opponent'))
    history_by_id = {player_id: group for player_id, group in estimate_history.groupby('player_id')} if len(estimate_history) else {}

    rows = []
    for roster_row in roster_week.to_dict('records'):
        player_id = str(roster_row['player_id'])
        stats, calc = stats_by_id.get(player_id), calc_by_id.get(player_id) or {}
        pool, usage = pool_by_id.get(player_id) or {}, usage_by_id.get(player_id) or {}
        team_game = game_by_team.get(roster_row['nfl_team'], (None, None))
        kickoff = _first_present(pool.get('kickoff_utc'), (stats or {}).get('kickoff_utc'), team_game[0])
        game_state = compute_game_state(kickoff, False, now_utc)
        history = history_by_id.get(player_id, pd.DataFrame(columns=estimate_history.columns))
        estimate, timing = select_last_estimate(history, kickoff)
        estimate = estimate or {}
        has_stats = stats is not None

        if has_stats:
            actual = _opt(calc.get('pts_total'))
        elif game_state == 'final':
            actual = 0.0
        else:
            actual = None
        player = {
            'team': roster_row['team'], 'week': roster_row['week'], 'slot': roster_row['slot'],
            'is_starter': bool(roster_row['is_starter']) and roster_row['is_starter'] not in ('False', 0),
            'player_id': player_id, 'player_name': roster_row['player_name'], 'pos': roster_row['pos'],
            'nfl_team': roster_row['nfl_team'], 'opponent': _first_present(pool.get('opponent'), (stats or {}).get('opponent'), team_game[1]),
            'kickoff_utc': kickoff, 'game_state': game_state, 'has_stats': has_stats, 'actual_pts': actual,
            'exp_espn_pts': _opt(estimate.get('proj_pts')),
            'espn_actual_pts': _opt(calc.get('espn_actual_pts')), 'calc_quality': calc.get('quality'),
            'estimate_timing': timing, 'estimate_source': estimate.get('estimate_source'), 'estimate_pulled_at': estimate.get('pulled_at'),
            'first_estimate_pts': _opt(history.sort_values('pulled_at')['proj_pts'].dropna().iloc[0]) if len(history) and history['proj_pts'].notna().any() else None,
            'estimates_before_kickoff': int((history['pulled_at'] < kickoff).sum()) if len(history) and kickoff else 0,
            'injury_status': _first_present(estimate.get('injury_status'), pool.get('injury_status'), (injury_status_by_id or {}).get(player_id)),
            'offense_pct': _opt(usage.get('offense_pct')), 'st_pct': _opt(usage.get('st_pct')), 'target_share': _opt(usage.get('target_share')),
        }
        player['exp_our_ctp'] = compute_our_week_ctp(estimate, player, scoring_context) if estimate else None
        if player['exp_our_ctp'] is None and player['pos'] in ('K', 'D/ST') and len(history):
            # A 'lineup' estimate has no raw K/D-ST breakdown (week 1: the only pre-kickoff rows);
            # fall back to the earliest whole-pool estimate, which does.
            pool_rows = history[history['estimate_source'] == 'pool'].sort_values('pulled_at')
            if len(pool_rows):
                player['exp_our_ctp'] = compute_our_week_ctp(pool_rows.iloc[0].to_dict(), player, scoring_context)
        for metric in get_review_metric_pairs():
            player[metric] = _num(stats.get(metric)) if has_stats else None
            player[f'proj_{metric}'] = _opt(estimate.get(f'proj_{metric}'))
        stats = stats or {}
        player.update({
            'fg_made': _num(stats.get('fg_made_0_39')) + _num(stats.get('fg_made_40_49')) + _num(stats.get('fg_made_50_plus')) if has_stats else None,
            'fg_missed': _num(stats.get('fg_missed')) if has_stats else None,
            'pat_made': _num(stats.get('pat_made')) if has_stats else None,
            'pat_missed': _num(stats.get('pat_missed')) if has_stats else None,
            'dst_points_allowed': _opt(stats.get('dst_points_allowed')), 'dst_yards_allowed': _opt(stats.get('dst_yards_allowed')),
            'dst_sacks': _num(stats.get('dst_sacks')) if has_stats else None,
            'dst_takeaways': _num(stats.get('dst_int')) + _num(stats.get('dst_fumble_rec')) if has_stats else None,
            'dst_td': _num(stats.get('dst_td')) if has_stats else None,
        })
        for category in ('yardage', 'td', 'bonus', 'turnover', 'return', 'kicking', 'dst', 'other'):
            player[f'pts_{category}'] = _opt(calc.get(f'pts_{category}'))
        player['delta_vs_espn_exp'] = None if actual is None or player['exp_espn_pts'] is None else round(actual - player['exp_espn_pts'], 2)
        player['delta_vs_our_ctp'] = None if actual is None or player['exp_our_ctp'] is None else round(actual - player['exp_our_ctp'], 2)
        rows.append(player)

    table = pd.DataFrame(rows)
    if len(table) == 0:
        return pd.DataFrame(columns=get_player_review_columns())
    optimal_ids = set()
    for _, team_rows in table.groupby('team'):
        optimal_ids |= find_optimal_lineup(team_rows, 'actual_pts')
    table['in_optimal_lineup'] = table['player_id'].isin(optimal_ids)
    # to_dict('records') turns a None in a float column back into NaN, which every
    # `is not None` check in the flag/summary logic would wave through — normalize first.
    records = [
        {key: (None if is_missing_value(value) else value) for key, value in record.items()}
        for record in table.to_dict('records')
    ]
    for record in records:
        flags = build_player_flags(record)
        record['flags'] = ', '.join(flags)
        record['auto_summary'] = build_player_summary(record, flags)
    return pd.DataFrame(records).reindex(columns=get_player_review_columns())


def _count_flag(team_rows: pd.DataFrame, flag: str) -> int:
    """Exact flag matches — a substring test would also count 'BENCHED_BOOM' as a 'BOOM'."""
    return int(sum(flag in str(flags or '').split(', ') for flags in team_rows['flags']))


def build_team_rows(player_rows: pd.DataFrame, matchups_week: pd.DataFrame) -> pd.DataFrame:
    """One row per fantasy team: matchup result, starters' actual vs estimated points, what the best
    possible lineup would have scored, best starter and biggest miss, templated Czech summary."""
    pending_by_team = {
        team: int((team_rows['is_starter'].astype(bool) & team_rows['game_state'].isin(['not_started', 'in_progress'])).sum())
        for team, team_rows in player_rows.groupby('team')
    }
    rows = []
    for team, team_rows in player_rows.groupby('team'):
        starters = team_rows[team_rows['is_starter'].astype(bool)]
        bench = team_rows[~team_rows['is_starter'].astype(bool)]
        optimal = team_rows[team_rows['in_optimal_lineup'].astype(bool)]
        opponent, team_score, opponent_score, result = None, None, None, 'bez zápasu'
        if len(matchups_week) > 0:
            match = matchups_week[(matchups_week['team_home'] == team) | (matchups_week['team_away'] == team)]
            if len(match) > 0:
                matchup = match.iloc[0]
                is_home = matchup['team_home'] == team
                opponent = matchup['team_away'] if is_home else matchup['team_home']
                team_score = _opt(matchup['score_home'] if is_home else matchup['score_away'])
                opponent_score = _opt(matchup['score_away'] if is_home else matchup['score_home'])
                winner = matchup['winner']
                if winner in ('HOME', 'AWAY'):
                    result = 'výhra' if (winner == 'HOME') == is_home else 'prohra'
                elif winner == 'TIE':
                    result = 'remíza'
                elif team_score is not None and opponent_score is not None:
                    # ESPN only names a winner once it rolls over to the next week — hours after
                    # Monday night. With every starter on both sides final, the result is already known.
                    both_final = pending_by_team.get(team) == 0 and pending_by_team.get(opponent) == 0
                    if both_final:
                        result = 'výhra' if team_score > opponent_score else ('prohra' if team_score < opponent_score else 'remíza')
                        result += ' (dohráno, ESPN ještě nepotvrdilo)'
                    else:
                        result = 'vede' if team_score > opponent_score else ('prohrává' if team_score < opponent_score else 'nerozhodně')
                        result += ' (rozehráno)'
                else:
                    result = 'rozehráno'

        starters_actual = round(sum(_num(v) for v in starters['actual_pts']), 2)
        starters_exp = round(sum(_num(v) for v in starters['exp_espn_pts']), 2)
        starters_our = round(sum(_num(v) for v in starters['exp_our_ctp']), 2)
        optimal_actual = round(sum(_num(v) for v in optimal['actual_pts']), 2)
        pending = int(starters['game_state'].isin(['not_started', 'in_progress']).sum())
        final_starters = starters[starters['game_state'] == 'final']
        best = final_starters.sort_values('actual_pts', ascending=False).head(1)
        worst = final_starters.dropna(subset=['delta_vs_espn_exp']).sort_values('delta_vs_espn_exp').head(1)
        best_text = f"{best.iloc[0]['player_name']} {_fmt(best.iloc[0]['actual_pts'], 1)} b." if len(best) else '–'
        worst_text = f"{worst.iloc[0]['player_name']} {_fmt(worst.iloc[0]['delta_vs_espn_exp'], 1)} b. vs odhad" if len(worst) else '–'
        left_on_bench = round(optimal_actual - starters_actual, 2)

        summary = (
            f"{result.capitalize()}{' proti ' + opponent if opponent else ''}"
            f"{' ' + _fmt(team_score, 2) + ' : ' + _fmt(opponent_score, 2) if team_score is not None else ''}. "
            f"Sestava {_fmt(starters_actual, 1)} b. proti odhadu {_fmt(starters_exp, 1)} ({'+' if starters_actual >= starters_exp else ''}{_fmt(starters_actual - starters_exp, 1)}). "
            f"Nejlepší možná sestava {_fmt(optimal_actual, 1)} b. — na lavičce zůstalo {_fmt(left_on_bench, 1)} b. "
            f"Tahoun: {best_text} Největší propad: {worst_text}."
            + (f" Ještě hraje {pending} hráč(ů) ze sestavy." if pending else '')
        )
        rows.append({
            'team': team, 'opponent': opponent, 'team_score': team_score, 'opponent_score': opponent_score, 'result': result,
            'starters_actual': starters_actual, 'starters_exp_espn': starters_exp, 'starters_exp_our_ctp': starters_our,
            'delta_vs_espn_exp': round(starters_actual - starters_exp, 2), 'bench_actual': round(sum(_num(v) for v in bench['actual_pts']), 2),
            'optimal_actual': optimal_actual, 'pts_left_on_bench': left_on_bench, 'starters_pending': pending,
            'boom_count': _count_flag(team_rows, 'BOOM'), 'bust_count': _count_flag(team_rows, 'BUST'),
            'auto_summary': summary,
        })
    return pd.DataFrame(rows).sort_values('starters_actual', ascending=False).reset_index(drop=True)


def build_estimate_history_rows(player_rows: pd.DataFrame, estimate_history: pd.DataFrame) -> pd.DataFrame:
    """Every logged estimate of every rostered player, in time order, with its change since the
    previous one and whether it came before that player's kickoff — the raw material for tracking
    how estimates evolve over a week."""
    columns = ['team', 'player_name', 'pos', 'player_id', 'kickoff_utc', 'pulled_at', 'before_kickoff', 'estimate_source', 'proj_pts', 'change_vs_previous', 'injury_status']
    if len(estimate_history) == 0 or len(player_rows) == 0:
        return pd.DataFrame(columns=columns)
    merged = estimate_history.merge(player_rows[['team', 'player_name', 'pos', 'player_id', 'kickoff_utc']], on='player_id', how='inner')
    merged = merged.sort_values(['team', 'player_name', 'pulled_at', 'estimate_source'])
    merged['before_kickoff'] = [bool(kickoff) and pulled < kickoff for pulled, kickoff in zip(merged['pulled_at'], merged['kickoff_utc'].fillna(''))]
    merged['change_vs_previous'] = merged.groupby('player_id')['proj_pts'].diff().round(2)
    return merged.reindex(columns=columns)


def build_free_agent_rows(week_actual_calc: pd.DataFrame, week_stats: pd.DataFrame, estimate_history: pd.DataFrame, rostered_ids: set, top_n: int = 25) -> pd.DataFrame:
    """The best real weeks among players nobody in the league rosters — waiver context. Same
    last-estimate-before-kickoff rule as rostered players (kickoff from the week's stat line)."""
    columns = ['player_name', 'pos', 'nfl_team', 'actual_pts', 'exp_espn_pts', 'delta_vs_espn_exp', 'estimate_timing', 'pts_td', 'pts_return', 'pts_bonus']
    if len(week_actual_calc) == 0:
        return pd.DataFrame(columns=columns)
    free = week_actual_calc[~week_actual_calc['player_id'].astype(str).isin(rostered_ids)].copy()
    free = free.sort_values('pts_total', ascending=False).head(top_n)
    history_by_id = {player_id: group for player_id, group in estimate_history.groupby('player_id')} if len(estimate_history) else {}
    kickoff_by_id = {str(record['player_id']): record.get('kickoff_utc') for record in week_stats.to_dict('records')} if len(week_stats) else {}
    rows = []
    for record in free.to_dict('records'):
        history = history_by_id.get(str(record['player_id']), pd.DataFrame(columns=estimate_history.columns))
        estimate, timing = select_last_estimate(history, kickoff_by_id.get(str(record['player_id'])))
        expected = _opt((estimate or {}).get('proj_pts'))
        rows.append({
            'player_name': record['player_name'], 'pos': record['pos'], 'nfl_team': record['nfl_team'], 'actual_pts': record['pts_total'],
            'exp_espn_pts': expected, 'delta_vs_espn_exp': None if expected is None else round(record['pts_total'] - expected, 2),
            'estimate_timing': timing, 'pts_td': record['pts_td'], 'pts_return': record['pts_return'], 'pts_bonus': record['pts_bonus'],
        })
    return pd.DataFrame(rows, columns=columns)
