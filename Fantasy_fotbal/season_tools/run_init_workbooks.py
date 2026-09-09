"""Entry point: create the six core workbooks (headers only, no data) if they don't exist yet.

Run once to set them up at the repo root, next to the other active season files. Existing
workbooks are left untouched — delete a workbook file manually to regenerate it from scratch
after a support_schema.py change.
"""
from __future__ import annotations

from pathlib import Path

from support_schema import get_all_workbook_names
from support_workbook_io import create_workbook, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent


def main() -> None:
    for workbook in get_all_workbook_names():
        path = workbook_path(BASE_DIR, workbook)
        if path.exists():
            print(f'skip (already exists): {path.name}')
            continue
        create_workbook(path, workbook)
        print(f'created: {path.name}')


if __name__ == '__main__':
    main()
