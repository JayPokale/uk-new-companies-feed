"""Parse Companies House public HTML pages. Company facts only: officers/PSC pages are never fetched."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup, Tag

BASE = 'https://find-and-update.company-information.service.gov.uk'

# Official code lists captured from Companies House (SIC 2007 descriptions, company types, statuses)
_CODES = json.loads((Path(__file__).parent / 'ch_codes.json').read_text(encoding='utf-8'))
SIC = _CODES['sic']
TYPES = _CODES['types']
STATUSES = _CODES['statuses']


class PageChangedError(Exception):
    """The page no longer has the structure we expect: fail loudly so the smoke test notices."""


def _text(el: Tag | None) -> str | None:
    if el is None:
        return None
    t = re.sub(r'\s+', ' ', el.get_text(' ', strip=True)).strip()
    return t or None


def iso_date(value: str | None) -> str | None:
    """'27 November 1947' or '14 Dec 1981' -> '1947-11-27'."""
    if not value:
        return None
    value = value.strip()
    for fmt in ('%d %B %Y', '%d %b %Y'):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return None


_DATE = r'(\d{1,2} [A-Z][a-z]+ \d{4})'


def parse_search(html: str) -> tuple[list[dict], int | None, bool]:
    """Return (rows, total_matches, has_next_page)."""
    soup = BeautifulSoup(html, 'html.parser')
    results = soup.find(id='results')
    meta = soup.find(id='search-meta')
    if results is None:
        if 'No results found' in soup.get_text() or (meta and re.search(r'\b0\s+matches', _text(meta) or '')):
            return [], 0, False
        if soup.find(id='site-search-text') is None:
            raise PageChangedError('Search page has neither #results nor a search box')
        return [], 0, False

    rows = []
    for li in results.find_all('li', recursive=False):
        link = li.find('a', href=re.compile(r'^/company/'))
        if link is None:
            continue
        number = link['href'].rstrip('/').split('/')[-1]
        crumbs = [_text(p) or '' for p in li.find_all('p', class_='crumbtrail')]
        main_crumb = next((c for c in crumbs if c.startswith(number)), '')
        previous = [t for p in li.find_all('p', class_='crumbtrail') if 'previous names' in (_text(p) or '')
                    for t in (_text(s) for s in p.find_all('span')) if t]
        paras = [p for p in li.find_all('p') if 'crumbtrail' not in (p.get('class') or [])]
        rows.append({
            'companyNumber': number,
            'companyName': _text(link),
            'summary': main_crumb[len(number):].lstrip(' -') or None,
            'address': _text(paras[-1]) if paras else None,
            'matchingPreviousNames': previous,
            'url': BASE + link['href'],
        })

    total = None
    m = re.search(r'([\d,]+)\s+matches', _text(meta) or '')
    if m:
        total = int(m.group(1).replace(',', ''))
    has_next = soup.find(id='next-page') is not None
    return rows, total, has_next


def summary_fields(summary: str | None) -> dict:
    """'00445790 - Incorporated on 27 November 1947 - Liquidation' style crumb -> fields."""
    out = {'incorporationDate': None, 'dissolutionDate': None, 'statusHint': None}
    if not summary:
        return out
    m = re.search(r'(?:Incorporated|Opened|First UK establishment opened) on ' + _DATE, summary)
    if m:
        out['incorporationDate'] = iso_date(m.group(1))
    m = re.search(r'Dissolved on ' + _DATE, summary)
    if m:
        out['dissolutionDate'] = iso_date(m.group(1))
        out['statusHint'] = 'Dissolved'
    elif 'Closed' in summary:
        out['statusHint'] = 'Closed'
    tail = summary.rsplit(' - ', 1)
    if len(tail) == 2 and not re.search(r'\d{4}$', tail[1]):
        out['statusHint'] = tail[1]
    return out


def _section(soup: BeautifulSoup, title: str) -> str | None:
    """Text of the 'Accounts' / 'Confirmation statement' block. When overdue, the heading reads
    'Warning <title> overdue' and sits in a nested help-notice div."""
    h = soup.find(lambda t: t.name in ('h2', 'h3') and re.fullmatch(
        rf'(Warning )?{title}( overdue)?', _text(t) or ''))
    if h is None:
        return None
    block = h.find_parent('div', class_='column-half') or h.parent
    return _text(block)


def parse_company(html: str, number: str) -> dict | None:
    """Return the company record, or None when Companies House has no such company."""
    soup = BeautifulSoup(html, 'html.parser')
    title = _text(soup.title) or ''
    if title.startswith('Page not found'):
        return None
    content = soup.find(id='content-container')
    if content is None or soup.find(id='company-status') is None:
        raise PageChangedError(f'Company page for {number} lacks #content-container/#company-status')

    name_el = content.find(['h1', 'p'], class_=re.compile('heading-xlarge')) or content.find('h1')
    full = _text(content) or ''

    dissolved = re.search(r'Dissolved on ' + _DATE, full)
    birth_label = _text(soup.find(id='company-birth-type')) or _text(soup.find('dt', id='creation-date'))
    birth_date = _text(soup.find(id='company-creation-date')) or _text(soup.find('dd', id='creation-date'))

    accounts = _section(soup, 'Accounts') or ''
    confirmation = _section(soup, 'Confirmation statement') or ''

    def grab(pattern: str, text: str) -> str | None:
        m = re.search(pattern + ' ' + _DATE, text)
        return iso_date(m.group(1)) if m else None

    sic = []
    for span in soup.find_all('span', id=re.compile(r'^sic\d+$')):
        t = _text(span) or ''
        code, _, desc = t.partition(' - ')
        sic.append({'code': code.strip(), 'description': desc.strip() or None})

    previous = []
    for td in soup.find_all('td', id=re.compile(r'^previous-name-\d+$')):
        idx = td['id'].rsplit('-', 1)[1]
        period = _text(soup.find(id=f'previous-date-{idx}')) or ''
        start, _, end = (p.strip() for p in period.partition('-'))
        previous.append({'name': _text(td), 'from': iso_date(start), 'to': iso_date(end)})

    company_type = _text(soup.find(id='company-type-value')) or _text(soup.find(id='company-type')) \
        or _text(soup.find(id='type-of-business'))

    return {
        'companyNumber': number,
        'companyName': _text(name_el),
        'companyStatus': _text(soup.find(id='company-status')),
        'companyType': company_type,
        'registeredOfficeAddress': _text(soup.find(id='roa-address')),
        'incorporationDate': iso_date(birth_date),
        'incorporationLabel': birth_label,
        'dissolutionDate': iso_date(dissolved.group(1)) if dissolved else None,
        'sicCodes': sic,
        'accounts': {
            'nextMadeUpTo': grab('(?:Next|First) accounts made up to', accounts),
            'nextDueBy': grab(r'(?:Next|First) accounts made up to \d{1,2} [A-Z][a-z]+ \d{4} due by', accounts),
            'lastMadeUpTo': grab('Last accounts made up to', accounts),
            'overdue': 'accounts overdue' in accounts.lower(),
        },
        'confirmationStatement': {
            'nextDate': grab('(?:Next|First) statement date', confirmation),
            'nextDueBy': grab(r'(?:Next|First) statement date \d{1,2} [A-Z][a-z]+ \d{4} due by', confirmation),
            'lastDated': grab('Last statement dated', confirmation),
            'overdue': 'statement overdue' in confirmation.lower(),
        },
        'previousNames': previous,
        'parentCompanyNumber': _text(soup.find(id='parent_company_number')),
        'incorporatedIn': _text(soup.find(id='incorporated_in')),
        'url': f'{BASE}/company/{number}',
    }


def sic_list(codes: list[str]) -> list[dict]:
    return [{'code': c, 'description': SIC.get(c)} for c in codes]


def parse_advanced_results(html: str) -> tuple[list[dict], int]:
    """Advanced search results page -> (rows, total matches). 20 rows per page."""
    soup = BeautifulSoup(html, 'html.parser')
    main = soup.find('main') or soup
    if 'No results found' in (_text(main) or ''):
        return [], 0
    count = main.find('p', class_='govuk-heading-m', string=re.compile(r'^\s*[\d,]+\s+results?\s*$'))
    table = main.find('table', class_='govuk-table')
    if count is None or table is None:
        raise PageChangedError('Advanced search page lacks the results count or table')
    total = int(re.sub(r'\D', '', count.get_text()))

    rows = []
    for tr in table.find_all('tr', class_='govuk-table__row'):
        link = tr.find('a', href=re.compile(r'^/company/'))
        if link is None:
            continue
        for hidden in link.find_all('span', class_='govuk-visually-hidden'):
            hidden.decompose()
        number = link['href'].rstrip('/').split('/')[-1]
        items = [t for t in (_text(li) for li in tr.find_all('li')) if t]
        crumb = next((t for t in items if t.startswith(number)), '')
        sic_item = next((t for t in items if t.startswith('SIC codes')), '')
        others = [t for t in items if t not in (crumb, sic_item)]
        inc = re.search(r'(?:Incorporated|Opened|Registered|Formed) on ' + _DATE, crumb)
        dis = re.search(r'Dissolved on ' + _DATE, crumb)
        rows.append({
            'companyNumber': number,
            'companyName': _text(link),
            'companyStatus': _text(tr.find('span', class_=re.compile('font-weight-bold'))),
            'companyType': others[0] if others else None,
            'incorporationDate': iso_date(inc.group(1)) if inc else None,
            'dissolutionDate': iso_date(dis.group(1)) if dis else None,
            'registeredOfficeAddress': others[-1] if len(others) > 1 else None,
            'sicCodes': sic_list(re.findall(r'\b\d{4,5}\b', sic_item)),
            'url': f'{BASE}/company/{number}',
        })
    return rows, total


_CSV_HEADER = ['company_name', 'company_number', 'company_status', 'company_type', 'company_subtype',
               'dissolution_date', 'incorporation_date', 'removed_date', 'registered_date',
               'nature_of_business', 'registered_office_address']


def parse_advanced_csv(text: str) -> list[dict]:
    """The advanced search CSV export (up to 5,000 rows).

    Its writer doesn't quote fields: a SIC list such as "[56101, 56290]" spills over several
    columns, and a company name containing a comma would too, so rows are re-assembled around
    the bracketed SIC field.
    """
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')))
    header = [h.strip() for h in next(reader, [])]
    if header != _CSV_HEADER:
        raise PageChangedError(f'Advanced search CSV header changed: {header}')
    rows = []
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue
        start = next((i for i in range(9, len(cells)) if cells[i].lstrip().startswith('[')), None)
        if start is None:  # no SIC field: assume the standard layout
            head, sic_cells, tail = cells[:9], cells[9:10], cells[10:]
        else:
            end = next((j for j in range(start, len(cells)) if cells[j].rstrip().endswith(']')), start)
            head, sic_cells, tail = cells[:start], cells[start:end + 1], cells[end + 1:]
        extra = max(0, len(head) - 9)
        name = ','.join(head[:1 + extra]).strip()
        (number, status, ctype, subtype, dissolved, incorporated, _removed, _registered) = \
            [c.strip() for c in head[1 + extra:9 + extra]]
        rows.append({
            'companyNumber': number,
            'companyName': name,
            'companyStatus': STATUSES.get(status, status.replace('-', ' ').capitalize() or None),
            'companyType': TYPES.get(ctype, ctype or None),
            'companySubtype': TYPES.get(subtype, subtype) if subtype else None,
            'incorporationDate': incorporated or None,
            'dissolutionDate': dissolved or None,
            'registeredOfficeAddress': ', '.join(t.strip() for t in tail if t.strip()) or None,
            'sicCodes': sic_list(re.findall(r'\d{4,5}', ' '.join(sic_cells))),
            'url': f'{BASE}/company/{number}',
        })
    return rows
