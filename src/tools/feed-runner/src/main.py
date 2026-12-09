"""Feed runner (private tool): run a source Actor, then publish its rows as stable files.

Each run updates the feed's key-value store `feed-<feedName>`:
  latest.csv / .json    every row from this run
  new.csv / .json       rows not seen in earlier runs (matched on keyFields)
  history.csv / .json   rows first seen in the last historyDays days, newest first
  status.json           checks, counts, the source run and the file links
The links are signed and permanent, so clients need no Apify account. When the source run or a
check fails, the files keep the last good data and this run fails, so monitoring catches it.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import httpx
from apify import Actor

from .feed import by_postcode, check, columns_for, to_csv, update

OUTPUTS = ('latest', 'new', 'history')


def opt(inp: dict, key: str, default):
    value = inp.get(key)
    return default if value is None else value


async def notify(inp: dict, status: dict, new: list[dict]) -> str:
    """POST counts, links and new rows to the client's webhook. Never logs the URL (a secret)."""
    url = inp.get('webhookUrl')
    if not url or not (new or inp.get('webhookAlways')):
        return 'skipped'
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, json={**status, 'items': new[:500]})
            resp.raise_for_status()
        return f'sent (HTTP {resp.status_code})'
    except httpx.HTTPError as exc:
        Actor.log.warning(f'Webhook failed: {type(exc).__name__}')
        return f'failed: {type(exc).__name__}'


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        name, source = inp.get('feedName') or '', inp.get('sourceActor') or ''
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}', name) or not source:
            await Actor.fail(status_message='Set feedName (lowercase letters, digits, dashes) and sourceActor.')
            return
        key_fields = inp.get('keyFields') or []
        now = datetime.now(timezone.utc)
        store = await Actor.open_key_value_store(name=f'feed-{name}')
        links = {f'{o}.{ext}': await store.get_public_url(f'{o}.{ext}') for o in OUTPUTS for ext in ('csv', 'json')}
        status: dict = {'feed': name, 'checkedAt': now.isoformat(timespec='seconds'), 'links': links}

        run = await Actor.call(source, inp.get('sourceInput') or {},
                               memory_mbytes=opt(inp, 'sourceMemoryMbytes', 256),
                               timeout=timedelta(seconds=opt(inp, 'sourceTimeoutSecs', 1800)))
        status['sourceRun'] = run.id
        rows: list[dict] = []
        problems: list[str] = []
        if run.status == 'SUCCEEDED':
            rows = (await Actor.apify_client.dataset(run.default_dataset_id).list_items(clean=True)).items
        else:
            problems.append(f'source run {run.status}: {run.status_message or "no message"}')
        if inp.get('postcodeField'):
            rows = by_postcode(rows, inp['postcodeField'], inp.get('postcodeAreas'))

        latest, new, history, seen = update(
            rows, key_fields=key_fields, seen=await store.get_value('seen.json') or {},
            history=await store.get_value('history.json') or [], now=now,
            history_days=opt(inp, 'historyDays', 90), max_history_rows=opt(inp, 'maxHistoryRows', 5000))
        if not problems:
            required = list(dict.fromkeys([*key_fields, *(inp.get('requiredFields') or [])]))
            problems = check(latest, min_items=opt(inp, 'minItems', 1), required=required,
                             min_fill_percent=opt(inp, 'minFillPercent', 95))
        status.update(ok=not problems, problems=problems, rows=len(latest), newRows=len(new),
                      historyRows=len(history))
        if problems:
            await store.set_value('status.json', status)
            await Actor.fail(status_message=f'Feed {name} not updated: ' + '; '.join(problems))
            return

        columns = columns_for(latest + history, inp.get('columns'))
        for label, data in (('latest', latest), ('new', new), ('history', history)):
            await store.set_value(f'{label}.csv', to_csv(data, columns), content_type='text/csv; charset=utf-8')
            # With `columns` set, the JSON files hold only those columns too (e.g. no street addresses).
            await store.set_value(f'{label}.json', [{c: r.get(c) for c in columns} for r in data]
                                  if inp.get('columns') else data)
        await store.set_value('seen.json', seen)
        status['webhook'] = await notify(inp, status, new)
        await store.set_value('status.json', status)
        msg = f'{len(latest)} rows, {len(new)} new; files updated.'
        if status['webhook'] != 'skipped':
            msg += f" Webhook {status['webhook']}."
        await Actor.set_status_message(msg, is_terminal=True)
