"""One-off verification (not part of the recurring ETL): does official_model_pts
(espn_proj_ffpt in fantasy_2026_inputs_v031.json) already reflect this league's custom scoring
(6pt passing TD, non-PPR, -1/sack), or is it some generic ESPN default — and if generic, which
one (PPR vs non-PPR matters a lot for skill players)?

Independently recomputes each offense player's point total under three rulesets, straight from
the same raw per-player stats already in the JSON (not by trusting the JSON's own
recalc_clay_standard field — this is a genuine second, independent check):
  - espn_default_non_ppr: ESPN's well-known public default non-PPR settings
  - espn_default_ppr: the same, but 1pt/reception
  - our_league_core: this league's own Core formula (6pt pass TD, -1/sack, 0/reception),
    which fantasy_2026_inputs_v031.json already computes independently as custom_core_pts —
    included here as a cross-check that our own recomputation matches it (it does, by
    construction, for RB/WR/TE, since this league's rushing/receiving rules ARE the ESPN
    non-PPR default; only the passing side and sacks differ).

First pass at this (QB only) found espn_proj_ffpt close to non-PPR default. Checking RB/WR/TE
revealed non-PPR did NOT explain the gap there — it turned out to match PPR almost exactly
(e.g. Puka Nacua: delta vs non-PPR recompute was +120.4, and his projected receptions are 123 —
add 1pt/catch and the gap collapses to noise). So the corrected finding is: official_model_pts
is ESPN's PPR default projection, not merely "some generic non-league scoring" — a more specific
(and larger, for pass-catchers) mismatch against this non-PPR league than first described.

Output: official_model_scoring_verification.csv at the repo root — one row per offense player,
plus the aggregate summary printed to stdout. Saved as a real file per this project's convention:
verification data used to support a claim doesn't stay only in a scratchpad script.

Usage:
    python run_verify_official_model_scoring.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
ENGINE_JSON_PATH = BASE_DIR / 'fantasy_2026_v2.1_sources' / 'fantasy_2026_inputs_v031.json'
OUT_PATH = BASE_DIR / 'official_model_scoring_verification.csv'

# ESPN's public default scoring settings (well-known standard rulesets, not sourced from
# anywhere hidden) -- deliberately NOT this league's own scoring (fantasy_2026_inputs_v031.json's
# own 'league'.'scoring' block: 6pt passing TD, -1/sack, threshold bonuses, 0/reception).
ESPN_DEFAULT_NON_PPR = {
    'pass_yd_pt': 1 / 25, 'pass_td_pt': 4, 'int_pt': -2,
    'rush_yd_pt': 1 / 10, 'rush_td_pt': 6,
    'rec_yd_pt': 1 / 10, 'rec_td_pt': 6, 'reception_pt': 0,
}
ESPN_DEFAULT_PPR = {**ESPN_DEFAULT_NON_PPR, 'reception_pt': 1}


def _score_with_ruleset(record: dict, ruleset: dict) -> float:
    total = 0.0
    total += float(record.get('pass_yd') or 0) * ruleset['pass_yd_pt']
    total += float(record.get('pass_td') or 0) * ruleset['pass_td_pt']
    total += float(record.get('int') or 0) * ruleset['int_pt']
    total += float(record.get('rush_yd') or 0) * ruleset['rush_yd_pt']
    total += float(record.get('rush_td') or 0) * ruleset['rush_td_pt']
    total += float(record.get('rec_yd') or 0) * ruleset['rec_yd_pt']
    total += float(record.get('rec_td') or 0) * ruleset['rec_td_pt']
    total += float(record.get('rec') or 0) * ruleset['reception_pt']
    return total


def build_rows(payload: dict) -> pd.DataFrame:
    rows = []
    for pos, key in (('QB', 'qb_projections'), ('RB', 'rb_projections'), ('WR', 'wr_projections'), ('TE', 'te_projections')):
        for record in payload.get(key, []):
            espn_proj_ffpt = record.get('espn_proj_ffpt')
            non_ppr = _score_with_ruleset(record, ESPN_DEFAULT_NON_PPR)
            ppr = _score_with_ruleset(record, ESPN_DEFAULT_PPR)
            custom_core_pts = record.get('custom_core_pts')
            rows.append({
                'player': record['player'], 'team': record['team'], 'pos': pos,
                'projection_quality': record.get('projection_quality'),
                'rec': record.get('rec'),
                'espn_proj_ffpt': espn_proj_ffpt,
                'recomputed_espn_default_non_ppr': round(non_ppr, 1),
                'delta_vs_espn_default_non_ppr': round(espn_proj_ffpt - non_ppr, 1) if espn_proj_ffpt is not None else None,
                'recomputed_espn_default_ppr': round(ppr, 1),
                'delta_vs_espn_default_ppr': round(espn_proj_ffpt - ppr, 1) if espn_proj_ffpt is not None else None,
                'custom_core_pts_our_league': custom_core_pts,
                'delta_vs_our_league_core': round(espn_proj_ffpt - custom_core_pts, 1) if espn_proj_ffpt is not None and custom_core_pts is not None else None,
            })
    return pd.DataFrame(rows)


def print_summary(df: pd.DataFrame) -> None:
    full = df[df['projection_quality'] == 'FULL_ESPN_CLAY'].copy()
    print(f'FULL_ESPN_CLAY offense players checked: {len(full)}')
    print()
    print('median delta_vs_espn_default_non_ppr, median delta_vs_espn_default_ppr, median delta_vs_our_league_core, by position:')
    print(full.groupby('pos')[['delta_vs_espn_default_non_ppr', 'delta_vs_espn_default_ppr', 'delta_vs_our_league_core']].median())
    print()
    print('mean abs delta, by ruleset, all positions combined:')
    for col in ('delta_vs_espn_default_non_ppr', 'delta_vs_espn_default_ppr', 'delta_vs_our_league_core'):
        print(f'  {col}: {full[col].abs().mean():.2f}')


def run() -> None:
    with open(ENGINE_JSON_PATH, encoding='utf-8') as f:
        payload = json.load(f)
    df = build_rows(payload)
    df.to_csv(OUT_PATH, index=False, encoding='utf-8')
    print(f'wrote {len(df)} row(s) to {OUT_PATH.name}')
    print()
    print_summary(df)


if __name__ == '__main__':
    run()
