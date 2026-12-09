"""Feed logic without Apify imports, so it can be tested offline."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timedelta

EMPTY = (None, '', [], {})
POSTCODE = re.compile(r'\b([A-Z]{1,2})(\d[A-Z\d]?) ?\d[A-Z]{2}\b')


def flatten(row: dict, prefix: str = '') -> dict:
    """One level of columns: nested dicts become dotted keys ("address.city"); lists become
    "a; b" text, and each dict inside a list becomes its values joined by spaces."""
    out: dict = {}
    for key, value in row.items():
        name = f'{prefix}{key}'
        if isinstance(value, dict):
            out.update(flatten(value, f'{name}.'))
        elif isinstance(value, list):
            out[name] = '; '.join(_text(v) for v in value if v not in EMPTY)
        else:
            out[name] = value
    return out


def _text(value) -> str:
    if isinstance(value, dict):
        return ' '.join(_text(v) for v in value.values() if v not in EMPTY)
    if isinstance(value, list):
        return ', '.join(_text(v) for v in value if v not in EMPTY)
    return str(value)


def by_postcode(rows: list[dict], field: str, areas: list[str] | None) -> list[dict]:
    """Adds `postcodeDistrict` (e.g. "BA1") from the last UK postcode in `field` (dots for nested
    fields). With `areas` (postcode areas like "M" or districts like "BA1"), keeps matching rows only."""
    wanted = {a.strip().upper() for a in areas or [] if a.strip()}
    out = []
    for row in rows:
        found = POSTCODE.findall(str(flatten(row).get(field) or '').upper())
        area, district = (found[-1][0], ''.join(found[-1])) if found else ('', '')
        if wanted and area not in wanted and district not in wanted:
            continue
        out.append({**row, 'postcodeDistrict': district})
    return out

def row_key(flat: dict, key_fields: list[str]) -> str:
    """The key fields joined, or a hash of the whole row when there are none (or they're empty)."""
    parts = [str(flat.get(f) or '') for f in key_fields]
    if any(parts):
        return '|'.join(parts)
    return hashlib.sha1(json.dumps(flat, sort_keys=True, default=str).encode()).hexdigest()


def update(rows: list[dict], *, key_fields: list[str], seen: dict[str, list[str]], history: list[dict],
           now: datetime, history_days: int, max_history_rows: int):
    """Returns (latest, new, history, seen). Output rows are flattened and carry `firstSeen`.

    `seen` maps row key -> [first seen, last seen] (ISO UTC). Keys not seen for `history_days`
    are forgotten, so a row that keeps appearing is never reported as new twice.
    """
    stamp = now.isoformat(timespec='seconds')
    cutoff = (now - timedelta(days=history_days)).isoformat(timespec='seconds')
    seen = dict(seen)
    latest, new, keys = [], [], set()
    for row in rows:
        flat = flatten(row)
        key = row_key(flat, key_fields)
        if key in keys:
            continue
        keys.add(key)
        first = seen[key][0] if key in seen else stamp
        out = {'firstSeen': first, **flat}
        latest.append(out)
        if key not in seen:
            new.append(out)
        seen[key] = [first, stamp]
    seen = {k: v for k, v in seen.items() if v[1] >= cutoff}
    history = [r for r in new + history if r['firstSeen'] >= cutoff][:max_history_rows]
    return latest, new, history, seen


def check(rows: list[dict], *, min_items: int, required: list[str], min_fill_percent: int) -> list[str]:
    """Problems that should fail the run ([] = healthy). `rows` are flattened."""
    problems = []
    if len(rows) < min_items:
        problems.append(f'{len(rows)} rows, expected at least {min_items}')
    for field in required if rows else []:
        pct = 100 * sum(r.get(field) not in EMPTY for r in rows) / len(rows)
        if pct < min_fill_percent:
            problems.append(f'"{field}" filled in {pct:.0f}% of rows, expected at least {min_fill_percent}%')
    return problems


def columns_for(rows: list[dict], wanted: list[str] | None) -> list[str]:
    """firstSeen, then the wanted columns, or every field in order of appearance."""
    rest = wanted or dict.fromkeys(k for r in rows for k in r)
    return ['firstSeen', *(c for c in rest if c != 'firstSeen')]


def safe_cell(value):
    """'' for None. Text a spreadsheet would run as a formula gets a leading quote
    (numbers and phone-like text such as "-5" or "+44 20 7946 0000" are left alone)."""
    if value is None:
        return ''
    if isinstance(value, str) and value[:1] in ('=', '@', '+', '-', '\t', '\r'):
        if not re.fullmatch(r'[+-][\d\s.,()/+-]*', value):
            return "'" + value
    return value


def to_csv(rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(columns)
    writer.writerows([safe_cell(r.get(c)) for c in columns] for r in rows)
    return buf.getvalue()
