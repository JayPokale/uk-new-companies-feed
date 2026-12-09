from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote_plus, urlencode

import httpx
from apify import Actor

from .parse import (BASE, TYPES, PageChangedError, parse_advanced_csv, parse_advanced_results, parse_company,
                    parse_search, summary_fields)

USER_AGENT = 'Mozilla/5.0 (compatible; UkCompaniesHouseFeed/1.0)'
CONCURRENCY = 3  # be polite to a public service
CSV_LIMIT = 5000  # Companies House exports at most the first 5,000 advanced-search results
SUBTYPES = {'community-interest-company', 'private-fund-limited-partnership'}
ADVANCED_FIELDS = ('incorporatedFrom', 'incorporatedTo', 'sicCodes', 'statusFilter', 'companyTypes',
                   'nameIncludes', 'nameExcludes', 'addressContains', 'dissolvedFrom', 'dissolvedTo')


def normalize_number(raw: str) -> str | None:
    """'445790' -> '00445790', 'sc 123456' -> 'SC123456'."""
    n = re.sub(r'\s+', '', str(raw)).upper()
    if re.fullmatch(r'\d{1,8}', n):
        return n.zfill(8)
    if re.fullmatch(r'[A-Z]{2}\d{1,6}', n):
        return n[:2] + n[2:].zfill(6)
    return None


def parse_date_input(value: object, today: date | None = None) -> date | None:
    """'2026-11-01', 'today', 'yesterday', '7 days', '-2 weeks', '1 month ago' -> date (relative = in the past)."""
    if value in (None, ''):
        return None
    today = today or datetime.now(timezone.utc).date()
    v = str(value).strip().lower()
    if v in ('today', 'now'):
        return today
    if v == 'yesterday':
        return today - timedelta(days=1)
    m = re.fullmatch(r'([+-]?)\s*(\d+)\s*(day|week|month|year)s?(?:\s+ago)?', v)
    if m:
        days = int(m.group(2)) * {'day': 1, 'week': 7, 'month': 30, 'year': 365}[m.group(3)]
        return today + timedelta(days=days) if m.group(1) == '+' else today - timedelta(days=days)
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise ValueError(f'Unrecognised date "{value}". Use YYYY-MM-DD or e.g. "7 days".') from None


def advanced_searches(inp: dict, only_active: bool) -> list[tuple[list[tuple[str, object]], str]]:
    """Build Companies House advanced-search parameter lists (one per SIC code) with a readable label."""
    if not any(inp.get(k) for k in ADVANCED_FIELDS):
        return []
    params: list[tuple[str, object]] = []
    label: list[str] = []
    for key, param in (('nameIncludes', 'companyNameIncludes'), ('nameExcludes', 'companyNameExcludes'),
                       ('addressContains', 'registeredOfficeAddress')):
        if inp.get(key):
            params.append((param, str(inp[key]).strip()))
            label.append(f'{key}={inp[key]}')
    for prefix, frm, to in (('incorporation', 'incorporatedFrom', 'incorporatedTo'),
                            ('dissolved', 'dissolvedFrom', 'dissolvedTo')):
        start, end = parse_date_input(inp.get(frm)), parse_date_input(inp.get(to))
        for edge, d in (('From', start), ('To', end)):
            if d:
                params += [(f'{prefix}{edge}Day', d.day), (f'{prefix}{edge}Month', d.month),
                           (f'{prefix}{edge}Year', d.year)]
        if start or end:
            label.append(f"{prefix} {start or '…'} to {end or '…'}")
    statuses = inp.get('statusFilter') or (['active'] if only_active else [])
    params += [('status', s) for s in statuses]
    if statuses:
        label.append('status ' + '/'.join(statuses))
    for t in inp.get('companyTypes') or []:
        params.append(('subtype' if t in SUBTYPES else 'type', t))
    if inp.get('companyTypes'):
        label.append('type ' + '/'.join(inp['companyTypes']))

    sics = [re.sub(r'\D', '', str(c)).zfill(5) for c in inp.get('sicCodes') or [] if re.sub(r'\D', '', str(c))]
    if not sics:
        return [(params, '; '.join(label) or 'advanced search')]
    return [(params + [('sicCodes', c)], '; '.join([f'SIC {c}'] + label)) for c in dict.fromkeys(sics)]


class Fetcher:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.sem = asyncio.Semaphore(CONCURRENCY)

    async def get(self, path: str, *, timeout: float | None = None, attempts: int = 5) -> httpx.Response:
        delay = 2.0
        kwargs = {'timeout': timeout} if timeout else {}
        for attempt in range(attempts):
            last = attempt == attempts - 1
            async with self.sem:
                try:
                    resp = await self.client.get(BASE + path, **kwargs)
                except httpx.TransportError as exc:
                    if last:
                        raise
                    Actor.log.warning(f'{path[:120]}: {exc!r}, retrying')
                else:
                    if resp.status_code < 500 and resp.status_code != 429:
                        return resp
                    Actor.log.warning(f'{path[:120]}: HTTP {resp.status_code}, retrying in {delay:.0f}s')
                    if last:
                        resp.raise_for_status()
            await asyncio.sleep(delay)
            delay *= 2
        raise RuntimeError('unreachable')


def empty_record() -> dict:
    return {
        'companyNumber': None, 'companyName': None, 'companyStatus': None, 'companyType': None,
        'companySubtype': None, 'registeredOfficeAddress': None, 'incorporationDate': None,
        'incorporationLabel': None, 'dissolutionDate': None, 'sicCodes': [], 'accounts': None,
        'confirmationStatement': None, 'previousNames': [], 'parentCompanyNumber': None, 'incorporatedIn': None,
        'url': None, 'searchQuery': None, 'matchingPreviousNames': [],
    }


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        queries = [q.strip() for q in inp.get('searchQueries') or [] if str(q).strip()]
        raw_numbers = inp.get('companyNumbers') or []
        max_per_query = max(1, min(int(inp.get('maxResultsPerQuery', 20)), CSV_LIMIT))
        include_details = bool(inp.get('includeDetails', True))
        only_active = bool(inp.get('onlyActive', False))
        unknown_types = [t for t in inp.get('companyTypes') or [] if t not in TYPES]
        if unknown_types:
            Actor.log.warning(f'Ignoring unknown company types: {unknown_types}')
            inp['companyTypes'] = [t for t in inp['companyTypes'] if t in TYPES]
        try:
            searches = advanced_searches(inp, only_active)
        except ValueError as exc:
            await Actor.fail(status_message=str(exc))
            return

        numbers, bad = [], []
        for raw in raw_numbers:
            n = normalize_number(raw)
            (numbers if n else bad).append(n or raw)
        if bad:
            Actor.log.warning(f'Skipping invalid company numbers: {bad}')
        if not queries and not numbers and not searches:
            await Actor.fail(status_message='Add a search query, a company number or an advanced-search filter.')
            return

        stats = {'pushed': 0, 'not_found': 0, 'filtered': 0}
        stop = asyncio.Event()
        seen: set[str] = set()

        async with httpx.AsyncClient(
            timeout=30, headers={'User-Agent': USER_AGENT, 'Accept-Language': 'en-GB'}, follow_redirects=True,
        ) as client:
            fetcher = Fetcher(client)

            async def emit(record: dict) -> None:
                if stop.is_set():
                    return
                if only_active and (record.get('companyStatus') not in (None, 'Active') or record.get('dissolutionDate')):
                    stats['filtered'] += 1
                    return
                charge = await Actor.push_data(record)
                stats['pushed'] += 1
                if charge.event_charge_limit_reached:
                    stop.set()

            async def company(number: str, base: dict | None = None) -> None:
                if stop.is_set():
                    return
                resp = await fetcher.get(f'/company/{number}')
                details = parse_company(resp.text, number) if resp.status_code != 404 else None
                if details is None:
                    stats['not_found'] += 1
                    Actor.log.info(f'Company {number} not found')
                    return
                # keep list-level fields (e.g. SIC descriptions) when the page lacks them
                record = empty_record() | (base or {}) | {k: v for k, v in details.items() if v not in (None, [])}
                await emit(record)

            async def deliver(batch: list[dict]) -> None:
                for i in range(0, len(batch), 50):
                    if stop.is_set():
                        return
                    chunk = batch[i:i + 50]
                    if include_details:
                        await asyncio.gather(*(company(b['companyNumber'], b) for b in chunk))
                    else:
                        for b in chunk:
                            await emit(b)

            numbers = list(dict.fromkeys(numbers))
            seen.update(numbers)
            await asyncio.gather(*(company(n) for n in numbers))

            for query in queries:
                if stop.is_set():
                    break
                collected = 0
                page = 1
                while collected < max_per_query and not stop.is_set():
                    resp = await fetcher.get(f'/search/companies?q={quote_plus(query)}&page={page}')
                    rows, total, has_next = parse_search(resp.text)
                    if page == 1:
                        Actor.log.info(f'"{query}": {total} matches on Companies House')
                    if not rows:
                        break
                    batch = []
                    for row in rows[: max_per_query - collected]:
                        collected += 1
                        if row['companyNumber'] in seen:
                            continue
                        seen.add(row['companyNumber'])
                        base = empty_record() | {
                            'companyNumber': row['companyNumber'], 'companyName': row['companyName'],
                            'registeredOfficeAddress': row['address'], 'url': row['url'],
                            'searchQuery': query, 'matchingPreviousNames': row['matchingPreviousNames'],
                        }
                        hint = summary_fields(row['summary'])
                        base.update(incorporationDate=hint['incorporationDate'],
                                    dissolutionDate=hint['dissolutionDate'], companyStatus=hint['statusHint'])
                        batch.append(base)
                    await deliver(batch)
                    if not has_next:
                        break
                    page += 1

            for params, label in searches:
                if stop.is_set():
                    break
                qs = urlencode(params)
                resp = await fetcher.get(f'/advanced-search/get-results?{qs}&page=1')
                rows, total = parse_advanced_results(resp.text)
                Actor.log.info(f'Advanced search ({label}): {total} matches on Companies House')
                limit = min(max_per_query, total, CSV_LIMIT)
                if limit > len(rows):
                    try:  # one CSV request instead of up to 250 result pages
                        csv_resp = await fetcher.get(f'/advanced-search/csv?{qs}', timeout=180, attempts=2)
                        csv_resp.raise_for_status()
                        rows = parse_advanced_csv(csv_resp.text)
                    except (httpx.HTTPError, PageChangedError) as exc:
                        Actor.log.warning(f'CSV export unavailable ({exc!r}); paging through results instead')
                        page = 2
                        while len(rows) < limit and not stop.is_set():
                            more, _ = parse_advanced_results(
                                (await fetcher.get(f'/advanced-search/get-results?{qs}&page={page}')).text)
                            if not more:
                                break
                            rows += more
                            page += 1
                batch = []
                for row in rows[:limit]:
                    if row['companyNumber'] in seen:
                        continue
                    seen.add(row['companyNumber'])
                    batch.append(empty_record() | row | {'searchQuery': label})
                await deliver(batch)

        parts = [f"{stats['pushed']} companies saved"]
        if stats['not_found']:
            parts.append(f"{stats['not_found']} company numbers not found")
        if stats['filtered']:
            parts.append(f"{stats['filtered']} inactive skipped")
        if stop.is_set():
            parts.append('stopped at your spending limit')
        msg = '; '.join(parts) + '.'
        if stats['pushed'] == 0 and not stats['not_found']:
            msg = 'No companies matched your search. ' + msg
        await Actor.set_status_message(msg, is_terminal=True)
