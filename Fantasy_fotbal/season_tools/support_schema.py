"""Single source of truth for every core workbook's tab layout.

Every run_*.py, support_workbook_io.py and support_validate.py call get_workbook_schema()
instead of hardcoding column lists — a layout change happens here once. write_mode is 'append'
(rows only ever added, never edited/removed — the log stays a full history) or 'snapshot' (a
fresh pull replaces the tab's contents wholesale). primary_key is used for duplicate checks on
append tabs and for the replace key on snapshot tabs.

Provenance columns, on any tab derived from a snapshot-dated source (projections_long,
ctp_our_league): 'pulled_at'/'as_of_date' is when THIS SCRIPT ran; 'source_data_as_of' is the
vintage of the underlying raw data itself (e.g. fantasy_2026_inputs_v031.json's own 'as_of'
field). These differ whenever a script recomputes from stats that haven't been refreshed —
re-running run_update_ctp.py updates as_of_date to today but source_data_as_of stays at whatever
the JSON snapshot's own date is, which is exactly the number that explains a stale-looking
prediction (see team_projection_check.xlsx's Dylan Sampson case, 2026-09-08).

Filename convention (adopted 2026-09-09, replacing the old data_*/scoring_models_* names):
    {level}_{level_word}_{source}_{scope}_{frequency}[_{period}]

  level / level_word — 1=stats (hard historical stats), 2=proj (player performance predictions:
    yards, TDs, ...), 3=news (injuries/transactions/depth), 4=scoring (fantasy POINT totals —
    anything that has already had a scoring ruleset applied), 5=roster (rosters/waivers/draft,
    our league's own meta/roster data).
  source — who/what produced the data: 'nflverse', 'espn', 'calc' (we computed it), 'external'
    (a third-party fantasy total, fetched not computed), 'all' (the file genuinely blends more
    than one source type — see data_official_models's old docstring on engine_json/espn_live/manual).
  scope — 'global' (true regardless of any scoring convention — a raw stat count, an injury
    status, a real game result: exactly as valid for our league as for any other) vs 'general'
    (a fantasy POINT TOTAL under some GENERIC/default ruleset, most likely NOT what our league's
    own rules would produce — e.g. ESPN's own published PPR projection) vs 'league' (a fantasy
    point total genuinely computed under THIS league's own actual scoring rules, whether that
    computation was ours (calc) or fetched from somewhere that happened to already apply our
    rules (external, e.g. espn_api's box_scores/mMatchupScore for the current week)).
  frequency — 'y' (one ongoing file, season-long — despite the letter, most 'y' workbooks are
    NOT re-created every calendar year, they're just not week-scoped) vs 'w' (one file PER NFL
    week, never mixed across weeks, same one-workbook-per-period split 'y'-but-season-scoped
    files like the old data_hard_stats_<season>.xlsx already used).
  period — only on workbooks actually split per instance: a season number (hard stats, draft
    archive) or a two-digit week number (every '_w' workbook). Omitted entirely on the five
    ongoing ('y', no natural per-instance split) workbooks.

The five ongoing workbooks use their exact filename (minus .xlsx) as their get_workbook_schema()
key, so support_workbook_io.workbook_path() resolves them directly (get_all_workbook_names()
lists exactly these five). The five period-scoped workbook FAMILIES use a short internal key
instead (e.g. 'stats_nflverse_year') — the owning run_*.py builds the actual
{prefix}_{period}.xlsx path by hand, exactly like the old data_hard_stats_<season>.xlsx did; see
each schema function's own docstring for its prefix.
"""
from __future__ import annotations


def get_stat_metric_columns() -> list:
    """The one canonical order for these 16 raw stat metrics, wherever they appear — actuals
    (1_stats_nflverse_global_y_<season>/player_stats_weekly, bare names) or projections
    (2_proj_*/*_current or *_long, 'proj_' + this name). Change the order or the set here once;
    every schema below builds off this function instead of its own copy, so they cannot drift
    apart again.
    """
    return [
        'pass_att', 'pass_cmp', 'pass_yd', 'pass_td', 'interceptions', 'sacks',
        'rush_att', 'rush_yd', 'rush_td',
        'targets', 'rec', 'rec_yd', 'rec_td',
        'fumbles_lost', 'return_yd', 'return_td',
    ]


def get_week_extra_stat_columns() -> list:
    """Raw stat columns the weekly ESPN whole-pool tables (1_stats_espn_global_w_<week>/
    week_stats_*, 2_proj_espn_global_w_<week>/pool_proj_*) carry ON TOP of the 16 canonical
    metrics — what this league scores that the canonical set can't express: kickoff vs punt
    returns split out, 2-pt conversions, kicker distance bands, D/ST counting stats. Same bare
    (actuals) vs 'proj_' (projections) naming as get_stat_metric_columns.
    """
    return [
        'kick_return_yd', 'kick_return_td', 'punt_return_yd', 'punt_return_td', 'two_pt_conv',
        'fg_made_0_39', 'fg_made_40_49', 'fg_made_50_plus', 'fg_missed', 'pat_made', 'pat_missed',
        'dst_points_allowed', 'dst_yards_allowed', 'dst_sacks', 'dst_int', 'dst_fumble_rec',
        'dst_td', 'dst_safety', 'dst_blocked_kicks',
    ]


def get_espn_week_identity_columns() -> list:
    """Leading columns shared by every weekly whole-pool table — one row per player of ESPN's
    ENTIRE player pool (rostered, waivers and free agents alike), not just this league's lineups.
    fantasy_team is empty for a player nobody rosters; kickoff_utc/game_state describe that
    player's own NFL game this week (game_state as of the row's pulled_at: not_started /
    in_progress / final / no_game).
    """
    return [
        'player_id', 'player_name', 'pos', 'nfl_team', 'opponent', 'fantasy_team', 'espn_status',
        'injury_status', 'week', 'kickoff_utc', 'game_state',
    ]


def get_league_config() -> dict:
    return {'league_id': 725845, 'season': 2026, 'our_team': 'CzechMate'}


def get_all_workbook_names() -> list:
    # The six period-scoped workbook families (stats_nflverse_year, stats_espn_week,
    # proj_espn_week, scoring_calc_week, scoring_external_week, roster_espn_draft) are
    # deliberately absent: each
    # is split one workbook per season/week and created on demand by its own run_*.py, not
    # pre-created here — see this module's own docstring on the naming convention.
    return [
        '2_proj_all_global_y', '3_news_espn_global_y',
        '4_scoring_calc_league_y', '4_scoring_external_general_y', '5_roster_espn_league_y',
    ]


def get_workbook_schema(workbook: str) -> dict:
    if workbook == 'stats_nflverse_year':
        return _stats_nflverse_year_schema()
    elif workbook == 'stats_espn_week':
        return _stats_espn_week_schema()
    elif workbook == '2_proj_all_global_y':
        return _proj_all_year_schema()
    elif workbook == 'proj_espn_week':
        return _proj_espn_week_schema()
    elif workbook == '3_news_espn_global_y':
        return _news_espn_year_schema()
    elif workbook == 'news_espn_week':
        return _news_espn_week_schema()
    elif workbook == '4_scoring_calc_league_y':
        return _scoring_calc_year_schema()
    elif workbook == 'scoring_calc_week':
        return _scoring_calc_week_schema()
    elif workbook == '4_scoring_external_general_y':
        return _scoring_external_year_schema()
    elif workbook == 'scoring_external_week':
        return _scoring_external_week_schema()
    elif workbook == '5_roster_espn_league_y':
        return _roster_espn_year_schema()
    elif workbook == 'roster_espn_draft':
        return _roster_espn_draft_schema()
    else:
        raise ValueError(f'unknown workbook: {workbook}')


def _stats_nflverse_year_schema() -> dict:
    # One 1_stats_nflverse_global_y_<season>.xlsx per NFL season (path built by
    # run_fetch_hard_stats.py: f'1_stats_nflverse_global_y_{season}.xlsx') — 'season' stays as a
    # column (cheap, useful if a tab is ever concatenated across files) but the workbook itself
    # is what separates seasons now, so primary keys don't need to repeat it.
    # Static/historical data (level 1): a re-download overwrites, it doesn't append+dedup — a
    # completed season's stats don't change, but if the upstream source ever issues a correction,
    # snapshot mode is what actually picks it up (append+dedup would silently keep the stale value).
    return {
        'player_stats_weekly': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'week'],
            'columns': (
                ['player_id', 'player_name', 'pos', 'team', 'season', 'week']
                + get_stat_metric_columns()
                + ['source', 'pulled_at']
            ),
        },
        'game_results': {
            'write_mode': 'snapshot',
            'primary_key': ['week', 'home_team', 'away_team'],
            'columns': [
                'season', 'week', 'game_date', 'home_team', 'away_team',
                'home_score', 'away_score', 'game_type', 'source', 'pulled_at',
            ],
        },
        'team_stats': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'week'],
            'columns': [
                'team', 'season', 'week', 'points_for', 'points_against',
                'yards_for', 'yards_against', 'sacks_for', 'sacks_against',
                'turnovers_for', 'turnovers_against', 'source', 'pulled_at',
            ],
        },
        'kicker_stats_season': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'season'],
            'columns': [
                'player_id', 'player_name', 'team', 'season', 'games',
                'fg_att', 'fg_made', 'fg_made_0_39', 'fg_made_40_49', 'fg_made_50_plus',
                'fg_missed_0_39', 'fg_missed_40_49', 'fg_missed_50_plus',
                'pat_att', 'pat_made', 'pat_missed',
                'source', 'pulled_at',
            ],
        },
        # Role/usage context per player-week (snap shares, target share, air yards) — the "why"
        # behind a boom/bust in run_analyze_week_review.py. Joined to our ESPN player_id exactly
        # through nflverse's own players.csv crosswalk (gsis_id/pfr_id -> espn_id), falling back
        # to the name/team resolver only when that crosswalk has no espn_id. Offense positions only.
        'player_usage_weekly': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'week'],
            'columns': [
                'player_id', 'gsis_id', 'player_name', 'pos', 'team', 'season', 'week',
                'offense_snaps', 'offense_pct', 'st_snaps', 'st_pct', 'carries', 'targets',
                'target_share', 'air_yards_share', 'wopr', 'receiving_air_yards', 'source', 'pulled_at',
            ],
        },
        # The official weekly injury report (added 2026-11-03): practice participation (DNP / Limited / Full)
        # next to the game status — ESPN's injury_log only has the status. Keyed by gsis_id: defenders
        # without an ESPN id still belong here (player_id empty for them).
        'injury_report_weekly': {
            'write_mode': 'snapshot',
            'primary_key': ['gsis_id', 'week'],
            'columns': [
                'player_id', 'gsis_id', 'player_name', 'pos', 'team', 'season', 'week',
                'report_status', 'report_injury', 'practice_status', 'practice_injury', 'source', 'pulled_at',
            ],
        },
        # Depth chart (added 2026-11-03), fantasy-relevant positions only (QB/RB/FB/WR/TE + KR/PR/PK).
        # _current = the latest daily snapshot; _changes = every rank change since the season start,
        # rebuilt wholesale from nflverse's full daily history each run (change: initial / new / up /
        # down / removed) — "who returns kicks now" without waiting for play-by-play.
        'depth_chart_current': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'pos_abb', 'gsis_id'],
            'columns': ['depth_date', 'team', 'pos_abb', 'pos_rank', 'player_id', 'gsis_id', 'player_name', 'source', 'pulled_at'],
        },
        'depth_chart_changes': {
            'write_mode': 'snapshot',
            'primary_key': ['depth_date', 'team', 'pos_abb', 'gsis_id'],
            'columns': [
                'depth_date', 'team', 'pos_abb', 'gsis_id', 'player_id', 'player_name',
                'pos_rank', 'prev_rank', 'change', 'source', 'pulled_at',
            ],
        },
        '_sources_log': {
            'write_mode': 'append',
            'primary_key': ['source_name', 'last_pulled_at'],
            'columns': ['source_name', 'url', 'pull_method', 'last_pulled_at', 'coverage_note'],
        },
    }


def _stats_espn_week_schema() -> dict:
    """One 1_stats_espn_global_w_<week>.xlsx per NFL week (path built by run_fetch_week_stats.py:
    f'1_stats_espn_global_w_{week:02d}.xlsx') — the REAL game stats of every player in ESPN's
    pool that week (level 1: hard facts, 'global': true regardless of scoring rules). Source is the
    league's kona_player_info view (statSourceId=0 = actual), which covers free agents too, not
    just the lineups box_scores(week) would give.

    raw_stats_json keeps the complete stat line keyed by ESPN statId — every category the league
    could ever score (long-TD and yardage-game bonus flags, 2-pt conversions, D/ST bands), not
    just the columns flattened out here — so a past week can be rescored exactly if the rules
    ever change (support_league_scoring_model.score_stat_line reads it directly).

    week_stats_log is the changelog (append_rows_if_changed on raw_stats_json): mid-game pulls and
    ESPN's later stat corrections each add a row, so a week's final numbers can be traced back.
    """
    columns = (
        get_espn_week_identity_columns()
        + get_stat_metric_columns()
        + get_week_extra_stat_columns()
        + ['raw_stats_json', 'source_data_as_of', 'pulled_at', 'source']
    )
    return {
        'week_stats_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': columns,
        },
        'week_stats_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + columns,
        },
    }


def _proj_all_year_schema() -> dict:
    # 2_proj_all_global_y.xlsx — one ongoing file. 'all': genuinely blends more than one source
    # type in the same tabs (engine_json, espn_live, and an optional manual CSV import — see
    # run_fetch_official_models.py). 'global': these are raw stat-count predictions (yards, TDs,
    # INTs, ...) — true regardless of scoring convention, not yet run through anyone's scoring
    # rules. proj_fantasy_pts_published is the one column that IS scoring-convention-dependent
    # (whatever the source itself already published as a total); it stays here purely as
    # provenance/context for that source's raw stats, not as a comparison number — the real
    # "general" fantasy-point comparison now lives in its own file,
    # 4_scoring_external_general_y.xlsx (see that schema's docstring).
    _projection_columns = (
        ['player_id', 'player_name', 'pos', 'team', 'source', 'season', 'pulled_at', 'source_data_as_of', 'scoring_format']
        + [f'proj_{metric}' for metric in get_stat_metric_columns()]
        + ['proj_fantasy_pts_published', 'quality']
    )
    return {
        # current-snapshot + changelog pattern:
        # - projections_current: one row per (player_id, source) — what we believe RIGHT NOW.
        #   Written with support_workbook_io.upsert_snapshot (more than one source writes here —
        #   engine_json, espn_live, manual — a plain replace_snapshot from one would wipe the others).
        # - projections_long: the changelog. Written with append_rows_if_changed — a pull that
        #   matches the (player_id, source) key's most recent entry on every proj_* metric is
        #   skipped, not re-logged (an unchanged re-confirmation isn't a "change").
        'projections_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'source'],
            'columns': _projection_columns,
        },
        'projections_long': {
            'write_mode': 'append',
            'primary_key': ['player_id', 'source', 'pulled_at'],
            'columns': _projection_columns,
        },
        '_sources_log': {
            'write_mode': 'append',
            'primary_key': ['source', 'last_pulled_at'],
            'columns': ['source', 'url', 'access_method', 'cadence', 'last_pulled_at'],
        },
    }


def _proj_espn_week_schema() -> dict:
    """One 2_proj_espn_global_w_<week>.xlsx per NFL week (path built by
    run_fetch_week_proj.py: f'2_proj_espn_global_w_{week:02d}.xlsx'). 'espn': the only weekly
    per-player raw-stat source available (espn_api's League.box_scores(week), the
    mMatchupScore view's projected_breakdown — see support_sources.
    fetch_espn_league_scored_week_projection). 'global': same reasoning as 2_proj_all_global_y —
    raw stat counts, not yet scored. This is the INPUT the weekly 'calc' model
    (4_scoring_calc_league_w_<week>.xlsx) is built from; proj_fantasy_pts_published here is
    ESPN's own already-applied total for that box score, which (unlike the season-long general
    score) genuinely uses this league's real rules — kept here for reference/cross-check, with
    the canonical copy of that number living in 4_scoring_external_league_w_<week>.xlsx.
    """
    columns = (
        ['player_id', 'player_name', 'pos', 'nfl_team', 'team', 'week', 'slot']
        + [f'proj_{metric}' for metric in get_stat_metric_columns()]
        + ['proj_fantasy_pts_published', 'source_data_as_of', 'pulled_at', 'source']
    )
    return {
        'week_proj_current': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'player_id'],
            'columns': columns,
        },
        'week_proj_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + columns,
        },
        # The WHOLE player pool's projection for this week (kona_player_info, statSourceId=1) —
        # rostered, waivers and free agents — not just the lineups week_proj_* covers.
        # proj_fantasy_pts_published is ESPN's league-scored projected total (matches
        # support_league_scoring_model on raw_proj_json for 469/469 players, 2026-09-14).
        # pool_proj_log is the estimate HISTORY (append_rows_if_changed on the projection and
        # injury status): every pull that moved a player's projection adds a row, which is what
        # run_analyze_week_review.py reads to pick the last estimate before that player's kickoff,
        # and what any future "how did the estimate evolve" analysis builds on.
        'pool_proj_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': _pool_proj_columns(),
        },
        'pool_proj_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + _pool_proj_columns(),
        },
        # The whole pool's projection for EVERY remaining NFL week (current week .. 18), one row per player and week
        # (added 2026-10-06 by run_fetch_future_proj.py; snapshot, replaced on every run, lives in the CURRENT week's
        # file). ESPN projects each future week with that week's opponent and 0 / no row on a bye, so summing
        # proj_fantasy_pts_published (already scored under this league's rules) over the weeks left is a
        # schedule-aware rest-of-season projection — used by A_player_card's Summary. Same columns as pool_proj_current.
        'pool_proj_future': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'week'],
            'columns': _pool_proj_columns(),
        },
        # NFL team-level betting lines (added 2026-09-24) — a genuinely INDEPENDENT team-total
        # projection source, from a sportsbook's market price rather than ESPN's own fantasy
        # projection engine (see support_transform.transform_espn_week_market_lines_to_current's
        # docstring for the cross-check this was built to support). No fantasy-league auth needed
        # for this one (support_sources.fetch_espn_week_market_lines hits ESPN's public
        # scoreboard). market_lines_log is line-movement history, same current+changelog pattern
        # as pool_proj_* — a line moving before kickoff is real signal (closing-line value), not
        # noise to discard.
        'market_lines_current': {
            'write_mode': 'snapshot',
            'primary_key': ['nfl_team', 'week'],
            'columns': _market_lines_columns(),
        },
        'market_lines_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + _market_lines_columns(),
        },
    }


def _pool_proj_columns() -> list:
    return (
        get_espn_week_identity_columns()
        + [f'proj_{metric}' for metric in get_stat_metric_columns()]
        + [f'proj_{metric}' for metric in get_week_extra_stat_columns()]
        + ['proj_fantasy_pts_published', 'raw_proj_json', 'source_data_as_of', 'pulled_at', 'source']
    )


def _market_lines_columns() -> list:
    return [
        'nfl_team', 'week', 'opponent', 'home_away', 'kickoff_utc', 'provider',
        'team_spread', 'over_under', 'implied_team_points',
        'source_data_as_of', 'pulled_at', 'source',
    ]


def _news_espn_year_schema() -> dict:
    # transactions_log/depth_charts_current/watchlist_notes removed 2026-09-29: dead schema —
    # transactions_log was a duplicate that no run_*.py ever wrote to (the real data has always
    # been 5_roster_espn_league_y.xlsx/roster_history_log, written by run_fetch_transactions.py);
    # the other two were never-implemented backlog with zero writers. Found via 3 permanently
    # empty sheets in the live workbook — see FANTASY.md §10.
    return {
        'injury_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': [
                'log_id', 'player_id', 'player_name', 'team', 'report_date', 'status',
                'injury_type', 'expected_return', 'source', 'note',
            ],
        },
    }


def _news_espn_week_schema() -> dict:
    """One 3_news_espn_global_w_<week>.xlsx per NFL week (path built by
    run_fetch_player_news.py: f'3_news_espn_global_w_{week:02d}.xlsx') — narrative fantasy blurbs
    (News / Spin / ESPN Fantasy Projection) scraped from each player's ESPN player-card page
    (support_sources.fetch_espn_player_card_news — server-rendered HTML, confirmed live
    2026-09-29, no browser needed).

    Deliberately scoped to whichever players the caller asks for (run_fetch_player_news.py
    defaults to our own roster, ~16 players) rather than the whole ~430-player pool every other
    weekly source covers: this is hundreds of individual page requests against espn.com, not one
    bulk API call, so it gets a different (opt-in, wider-scope-on-purpose) usage pattern — see
    that script's own docstring. Not part of run_refresh_all.py for the same reason.
    """
    columns = ['player_id', 'player_name', 'category', 'text', 'week', 'source_data_as_of', 'pulled_at', 'source']
    return {
        'player_news_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'category'],
            'columns': columns,
        },
        'player_news_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + columns,
        },
    }


def _scoring_calc_year_schema() -> dict:
    # 4_scoring_calc_league_y.xlsx — one ongoing file. 'calc': our own computed model (league_
    # scoring_rules is a supporting ESPN pull needed to compute it, not the file's own purpose).
    # 'league': by construction, our own CTP always uses this league's real rules.
    return {
        # current snapshot + changelog, same pattern as 2_proj_all_global_y.
        'league_scoring_rules': {
            'write_mode': 'snapshot',
            'primary_key': ['rule_name'],
            'columns': ['rule_name', 'value', 'unit', 'note'],
        },
        'league_scoring_rules_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id', 'rule_name', 'value', 'unit', 'pulled_at', 'source'],
        },
        # Latest version + timestamp only, no changelog — any past version is reproducible on
        # demand from 2_proj_all_global_y's changelog (projections_long) plus this same
        # deterministic computation, so keeping our own history here is redundant.
        # Written with upsert_snapshot: run_update_ctp.py writes offense/D-ST rows,
        # run_build_kicker_model.py writes K rows into the same tab — neither should wipe the other's.
        'ctp_our_league': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': [
                'player_id', 'player_name', 'pos', 'team', 'season', 'core', 'thr_bonus',
                'mat_bonus', 'ctp_base', 'delta_team_pct', 'delta_sos_pct', 'delta_usage_pct',
                'delta_manual', 'ctp', 'quality', 'source_data_as_of', 'as_of_date',
            ],
        },
        # web_benchmark previously lived only transiently inside run_analyze_team_projections.py —
        # persisted here so it's a real, inspectable table too. Dormant since 2026-09-08 (its
        # number turned out identical to 2_proj_all_global_y's espn_live source, field for
        # field — see run_analyze_team_projections.py's own docstring); kept, unused, as a
        # possible future alternative fetch path. Conceptually this is 'external'/'general', not
        # 'calc'/'league' — if it's ever reactivated for real, it belongs in
        # 4_scoring_external_general_y.xlsx instead, not here.
        'web_benchmark_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': ['player_id', 'player_name', 'team', 'web_benchmark_pts', 'pulled_at'],
        },
        # Both still unpopulated (need a paid FantasyPros/Yahoo key never supplied) — also
        # conceptually 'external'/'general' rather than 'calc'/'league'; leaving them here
        # dormant rather than relocating empty tables, revisit if/when actually built.
        'global_generic_models': {
            'write_mode': 'append',
            'primary_key': ['player_id', 'source', 'pulled_at'],
            'columns': ['player_id', 'player_name', 'source', 'season', 'scoring_format', 'proj_fantasy_pts', 'pulled_at'],
        },
        'model_comparison': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': ['player_id', 'player_name', 'ctp_ours', 'best_global_pts', 'source_of_global', 'delta', 'delta_pct'],
        },
    }


def _scoring_calc_week_schema() -> dict:
    """One 4_scoring_calc_league_w_<week>.xlsx per NFL week (path built by
    run_build_week_ctp.py: f'4_scoring_calc_league_w_{week:02d}.xlsx') — our own CTP, recomputed
    for one week from that week's raw stats (2_proj_espn_global_w_<week>.xlsx), reusing
    fantasy_2026_engine_v031.py's core scoring (score_qb_core/score_skill_core) the same way
    4_scoring_calc_league_y.xlsx does for the season. Deliberately SIMPLER than the season
    version (confirmed 2026-09-09): no threshold-game/long-TD bonus math here — that prior was
    calibrated on SEASON-level variance (fantasy_2026_inputs_v031.json's
    league_specific_model.yardage_distribution.cv), and reusing that same cv at single-game
    granularity would understate real game-to-game swinginess rather than adding a genuinely
    better number. Core scoring plus this week's live projected fumbles-lost AND return
    production (kickoff/punt return yards+TDs, added 2026-09-09 alongside the season model's
    same fix after KaVontae Turpin's CTP turned up ignoring his return role entirely) — 'week_core'
    plus 'week_fumble_pts' plus 'week_return_pts' sum to 'week_ctp', same shape as the season
    file's core/ctp_base split, just without a long-TD bonus column since there's no live source
    for that piece at single-game granularity. Snapshot only, no changelog — reconstructable on
    demand from 2_proj_espn_global_w_<week>.xlsx/week_proj_log plus this same deterministic
    computation.
    """
    return {
        'week_ctp_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': [
                'player_id', 'player_name', 'pos', 'team', 'nfl_team', 'week',
                'week_core', 'week_fumble_pts', 'week_return_pts', 'week_ctp', 'quality', 'source_data_as_of', 'as_of_date',
            ],
        },
        # Our own score of the REAL week — 1_stats_espn_global_w_<week>.xlsx's raw_stats_json run
        # through this league's full rule set (support_league_scoring_model.py: exact, bonuses and
        # D/ST bands included, unlike week_ctp's core-only projection methodology). pts_* split
        # the total by where it came from; espn_actual_pts/diff_vs_espn reconcile it against
        # ESPN's own total (4_scoring_external_league_w_<week>.xlsx/week_actual_current).
        # Snapshot only — reproducible from the stats log plus the rules.
        'week_actual_calc': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': [
                'player_id', 'player_name', 'pos', 'nfl_team', 'fantasy_team', 'week', 'game_state',
                'pts_total', 'pts_yardage', 'pts_td', 'pts_bonus', 'pts_turnover', 'pts_return',
                'pts_kicking', 'pts_dst', 'pts_other', 'espn_actual_pts', 'diff_vs_espn',
                'quality', 'source_data_as_of', 'as_of_date',
            ],
        },
    }


def _scoring_external_year_schema() -> dict:
    """4_scoring_external_general_y.xlsx — one ongoing file. 'external': a fantasy POINT TOTAL
    someone else already computed, not derived by us. 'general': ESPN's own generic/default
    ruleset (confirmed 2026-09-08 to be its PPR default) applied to that total — almost
    certainly NOT what this league's actual non-PPR rules would produce (see
    run_verify_official_model_scoring.py). One row per (player_id, source): extracted straight
    from 2_proj_all_global_y.xlsx/projections_current's proj_fantasy_pts_published column at
    write time — no re-fetch, this is a dedicated, clearly-labeled home for the comparison
    number so run_analyze_team_projections.py (and anything future) doesn't have to reach into
    the raw-stats file and know which column is actually a scored total. No changelog — already
    fully covered by 2_proj_all_global_y.xlsx/projections_long.
    """
    return {
        'external_general_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id', 'source'],
            'columns': [
                'player_id', 'player_name', 'pos', 'team', 'source', 'season',
                'external_general_pts', 'source_data_as_of', 'pulled_at',
            ],
        },
    }


def _scoring_external_week_schema() -> dict:
    """One 4_scoring_external_league_w_<week>.xlsx per NFL week (path built by
    run_fetch_week_score.py: f'4_scoring_external_league_w_{week:02d}.xlsx') — renamed from the
    old scoring_models_week_<NN>.xlsx (2026-09-09): this data was always 'external'/'league'
    (fetched, not calculated, but genuinely scored under this league's real rules — see
    run_fetch_week_score.py's own docstring for the verification), it just hadn't been split out
    from 'calc'/'league' yet under the old two-way naming. Same current-snapshot + changelog
    pattern as everything else:
      - week_score_current: what we believe RIGHT NOW for this week (upsert by player_id).
      - week_score_log: the changelog / audit trail — append_rows_if_changed, so a re-pull mid-
        week only adds a row when the league-scored projection for a (team, player_id) actually
        moved. This is what lets us watch whether 4_scoring_calc_league_w_<week>.xlsx's own
        number is drifting from this external one over the course of a week.
    """
    columns = ['team', 'week', 'player_id', 'player_name', 'pos', 'nfl_team', 'slot', 'week_score_pts', 'source_data_as_of', 'pulled_at', 'source']
    return {
        'week_score_current': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'player_id'],
            'columns': columns,
        },
        'week_score_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + columns,
        },
        # ESPN's own league-scored ACTUAL total for every pool player with stats this week
        # (appliedTotal of the statSourceId=0 line, written by run_fetch_week_stats.py) — the
        # external reference support_league_scoring_model's own total is reconciled against.
        # week_actual_log records mid-game movement and stat corrections.
        'week_actual_current': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': _week_actual_columns(),
        },
        'week_actual_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id'] + _week_actual_columns(),
        },
    }


def _week_actual_columns() -> list:
    return [
        'player_id', 'player_name', 'pos', 'nfl_team', 'fantasy_team', 'week', 'game_state',
        'espn_actual_pts', 'source_data_as_of', 'pulled_at', 'source',
    ]


def _roster_espn_year_schema() -> dict:
    return {
        'current_rosters': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'player_id'],
            'columns': ['team', 'player_id', 'player_name', 'pos', 'roster_slot', 'as_of_date'],
        },
        'roster_history_log': {
            'write_mode': 'append',
            'primary_key': ['log_id'],
            'columns': ['log_id', 'date', 'team', 'action', 'player_id', 'player_name', 'counter_team', 'note', 'source'],
        },
        # Every roster spot of every team per week — starters AND bench (is_starter), since
        # "points left on the bench" needs both. Written by run_fetch_week_lineups.py from
        # box_scores(week): a re-run replaces that week's rows (lineups can change until each
        # player's game locks), other weeks are kept — hence snapshot-per-week, not append.
        'starters_by_week': {
            'write_mode': 'snapshot',
            'primary_key': ['team', 'week', 'player_id'],
            'columns': [
                'team', 'week', 'player_id', 'player_name', 'pos', 'nfl_team', 'slot', 'is_starter',
                'projected_points', 'actual_points', 'pulled_at',
            ],
        },
        # The whole season's head-to-head schedule in one pull (mMatchupScore). Scores are live
        # during a week and empty for weeks not yet played; result_locked once ESPN names a winner.
        # team_away is empty for a bye.
        # Keyed by ESPN's own matchup id: playoff matchups exist in the schedule before their
        # teams are known, so (week, team_home, team_away) isn't unique until they're decided.
        'matchup_schedule': {
            'write_mode': 'snapshot',
            'primary_key': ['matchup_id'],
            'columns': [
                'week', 'matchup_id', 'team_home', 'team_away', 'score_home', 'score_away',
                'projected_home', 'projected_away', 'winner', 'result_locked', 'pulled_at',
            ],
        },
    }


def _roster_espn_draft_schema() -> dict:
    # One 5_roster_espn_league_y_<season>.xlsx per season (path built by hand, same
    # {prefix}_{season}.xlsx pattern as stats_nflverse_year) — shares 5_roster_espn_league_y's
    # filename PREFIX with the ongoing roster workbook above but is a genuinely different schema
    # (draft archive, not current rosters), hence the separate internal key ('roster_espn_draft')
    # even though the two files' names only differ by the trailing season number.
    return {
        'draft_log': {
            'write_mode': 'snapshot',
            'primary_key': ['overall_pick'],
            'columns': [
                'overall_pick', 'round', 'pick_in_round', 'fantasy_team', 'player_id',
                'player_name', 'pos', 'nfl_team', 'ctp', 'vor', 'espn_rank', 'espn_pos_rank',
                'value_tag', 'quality',
            ],
        },
        'standings_post_draft': {
            'write_mode': 'snapshot',
            'primary_key': ['team'],
            'columns': [
                'rank', 'team', 'total_ctp', 'total_vor', 'starter_ctp', 'starter_rank',
                'vor_qb', 'vor_rb', 'vor_wr', 'vor_te', 'vor_dst',
            ],
        },
        'pre_draft_board': {
            'write_mode': 'snapshot',
            'primary_key': ['player_id'],
            'columns': ['player_id', 'player_name', 'pos', 'team', 'ctp', 'market_rank', 'market_pos_rank', 'quality', 'as_of_date'],
        },
    }
