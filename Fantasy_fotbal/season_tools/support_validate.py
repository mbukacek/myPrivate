"""Data-quality checks run after every load into a core workbook.

Each check returns a list of finding dicts ({'check', 'severity', 'detail'}) instead of raising
— a run_*.py script decides whether findings are fatal (an 'error' should normally stop the
write; a 'warning' is worth surfacing but not blocking). validate_dataframe() bundles the two
checks that apply to any tab (schema shape, duplicate primary keys); tab-specific range/enum
checks are called separately where they apply.
"""
from __future__ import annotations

import pandas as pd

from support_schema import get_workbook_schema


def get_injury_status_values() -> set:
    return {
        'ACTIVE', 'QUESTIONABLE', 'DOUBTFUL', 'OUT', 'IR', 'INJURED RESERVE',
        'PUP', 'EXEMPT', 'SUSPENSION', 'PROBABLE', 'DAY-TO-DAY',
        'RESERVE-RET',  # reserve/retired list — first seen 2026-10-13 (Lane Johnson, PHI)
    }


def check_schema(df: pd.DataFrame, workbook: str, tab: str) -> list:
    expected_columns = get_workbook_schema(workbook)[tab]['columns']
    findings = []

    missing = [col for col in expected_columns if col not in df.columns]
    if missing:
        findings.append({'check': 'schema', 'severity': 'error', 'detail': f'missing columns: {missing}'})

    extra = [col for col in df.columns if col not in expected_columns]
    if extra:
        findings.append({'check': 'schema', 'severity': 'warning', 'detail': f'unexpected columns: {extra}'})

    return findings


def check_duplicate_primary_key(df: pd.DataFrame, workbook: str, tab: str) -> list:
    primary_key = get_workbook_schema(workbook)[tab]['primary_key']
    if not all(key_col in df.columns for key_col in primary_key):
        return []  # check_schema already reports the missing columns

    duplicate_mask = df.duplicated(subset=primary_key, keep=False)
    findings = []
    if duplicate_mask.any():
        duplicate_keys = df.loc[duplicate_mask, primary_key].drop_duplicates()
        findings.append({
            'check': 'duplicate_primary_key', 'severity': 'error',
            'detail': f'{len(duplicate_keys)} duplicate key(s) in {primary_key}',
        })
    return findings


def check_referential_player_id(df: pd.DataFrame) -> list:
    """Flags rows whose player_id could not be resolved (support_ids placeholder prefix)."""
    if 'player_id' not in df.columns:
        return []

    unresolved = df[df['player_id'].astype(str).str.startswith('UNRESOLVED::')]
    findings = []
    if len(unresolved) > 0:
        findings.append({
            'check': 'referential_player_id', 'severity': 'warning',
            'detail': f'{len(unresolved)} row(s) with unresolved player_id',
        })
    return findings


def check_value_range(df: pd.DataFrame, column: str, minimum: float = None, maximum: float = None) -> list:
    if column not in df.columns:
        return []

    numeric = pd.to_numeric(df[column], errors='coerce')
    findings = []
    if minimum is not None and (numeric < minimum).any():
        findings.append({'check': 'value_range', 'severity': 'error', 'detail': f'{column} has value(s) below {minimum}'})
    if maximum is not None and (numeric > maximum).any():
        findings.append({'check': 'value_range', 'severity': 'error', 'detail': f'{column} has value(s) above {maximum}'})
    return findings


def check_allowed_values(df: pd.DataFrame, column: str, allowed: set) -> list:
    if column not in df.columns:
        return []

    invalid = df[df[column].notna() & ~df[column].isin(allowed)]
    findings = []
    if len(invalid) > 0:
        findings.append({
            'check': 'allowed_values', 'severity': 'error',
            'detail': f'{column} has {len(invalid)} value(s) outside {sorted(allowed)}',
        })
    return findings


def validate_dataframe(df: pd.DataFrame, workbook: str, tab: str) -> list:
    """The checks that apply to any tab: schema shape and duplicate primary keys."""
    findings = []
    findings += check_schema(df, workbook, tab)
    findings += check_duplicate_primary_key(df, workbook, tab)
    return findings


def has_blocking_errors(findings: list) -> bool:
    return any(finding['severity'] == 'error' for finding in findings)
