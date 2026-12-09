"""Offline tests against saved HTML captured on Apify cloud (fixtures/)."""
from pathlib import Path

import pytest

from src.main import normalize_number
from src.parse import parse_company, parse_search, summary_fields

FIX = Path(__file__).parent.parent / 'fixtures'

# Captures that list newly incorporated companies' registered office addresses (often a founder's
# home) are left out of this repo. Re-capture them on Apify cloud to run these tests.
NEW_COMPANY_PAGES = ('adv_restaurants_nov.html', 'adv_restaurants_nov.csv', 'company_17571470.html')
needs_new_company_pages = pytest.mark.skipif(
    not all((FIX / f).exists() for f in NEW_COMPANY_PAGES),
    reason='new-company captures with street addresses are not in this repo')


def company(n):
    return parse_company((FIX / f'company_{n}.html').read_text(), n)


def test_active_plc():
    c = company('00445790')
    assert c['companyName'] == 'TESCO PLC' and c['companyStatus'] == 'Active'
    assert c['incorporationDate'] == '1947-11-27'
    assert c['sicCodes'][0]['code'] == '47110'
    assert c['accounts'] == {'nextMadeUpTo': '2027-02-26', 'nextDueBy': '2027-08-26', 'lastMadeUpTo': '2026-02-28', 'overdue': False}
    assert c['confirmationStatement']['lastDated'] == '2026-06-18'
    assert c['previousNames'][1] == {'name': 'TESCO STORES (HOLDINGS) LIMITED', 'from': '1947-11-27', 'to': '1981-12-14'}


def test_dissolved():
    c = company('05888957')
    assert c['companyStatus'] == 'Dissolved' and c['dissolutionDate'] == '2025-11-12'


def test_overdue_confirmation_statement():
    c = company('10701640')
    assert c['companyStatus'] == 'Liquidation'
    assert c['confirmationStatement'] == {'nextDate': '2026-03-30', 'nextDueBy': '2026-04-13', 'lastDated': '2025-03-30', 'overdue': True}


def test_uk_establishment_and_overseas():
    b = company('BR008975')
    assert b['companyStatus'] == 'Closed' and b['parentCompanyNumber'] == 'FC026996'
    f = company('FC015640')
    assert f['companyType'] == 'Overseas company' and f['incorporatedIn'] == 'CHANNEL ISLANDS'


def test_not_found():
    assert company('SC005336') is None


def test_search():
    rows, total, has_next = parse_search((FIX / 'search_companies_q-tesco.html').read_text())
    assert total == 356 and has_next and len(rows) == 20
    assert rows[0]['companyNumber'] == '00445790'
    assert rows[0]['matchingPreviousNames'] == ['TESCO STORES (HOLDINGS) PUBLIC LIMITED COMPANY']
    assert parse_search((FIX / 'search_companies_q-zzqqxxnonexistent.html').read_text()) == ([], 0, False)


def test_summary_and_numbers():
    assert summary_fields('Incorporated on 31 March 2017 - Liquidation')['statusHint'] == 'Liquidation'
    assert summary_fields('Dissolved on 12 November 2025')['dissolutionDate'] == '2025-11-12'
    assert normalize_number('445790') == '00445790'
    assert normalize_number('sc 5336') == 'SC005336'
    assert normalize_number('hello') is None


# --- advanced search (new companies) -------------------------------------------------------

from datetime import date

from src.main import advanced_searches, parse_date_input
from src.parse import parse_advanced_csv, parse_advanced_results


def test_advanced_results_none():
    assert parse_advanced_results((FIX / 'adv_none.html').read_text()) == ([], 0)


@needs_new_company_pages
def test_advanced_results_page():
    rows, total = parse_advanced_results((FIX / 'adv_restaurants_nov.html').read_text())
    assert total == 350 and len(rows) == 20
    r = rows[1]
    assert r['companyNumber'] == '17560478' and r['companyStatus'] == 'Active'
    assert r['incorporationDate'] == '2026-11-03' and r['companyType'] == 'Private limited company'
    assert [s['code'] for s in r['sicCodes']] == ['56101', '56290']
    assert r['sicCodes'][0]['description'] == 'Licenced restaurants'
    assert parse_advanced_results((FIX / 'adv_none.html').read_text()) == ([], 0)


@needs_new_company_pages
def test_advanced_csv_and_unquoted_sic_lists():
    rows = parse_advanced_csv((FIX / 'adv_restaurants_nov.csv').read_text(encoding='utf-8'))
    assert len(rows) == 350
    page = {r['companyNumber'] for r in parse_advanced_results((FIX / 'adv_restaurants_nov.html').read_text())[0]}
    assert page <= {r['companyNumber'] for r in rows}
    multi = next(r for r in rows if r['companyNumber'] == '17560478')
    assert [s['code'] for s in multi['sicCodes']] == ['56101', '56290']
    assert multi['registeredOfficeAddress'] == '108 Brick Lane London England E1 6RL'


def test_advanced_csv_company_name_with_comma():
    header = ('company_name,company_number,company_status,company_type,company_subtype,dissolution_date,'
              'incorporation_date,removed_date,registered_date,nature_of_business,registered_office_address\n')
    row = 'SMITH, JONES & CO LTD,12345678,active,ltd,,,2026-11-01,,2026-11-01,[62020, 62090],1 High St London\n'
    (r,) = parse_advanced_csv(header + row)
    assert r['companyName'] == 'SMITH, JONES & CO LTD' and r['companyNumber'] == '12345678'
    assert [s['code'] for s in r['sicCodes']] == ['62020', '62090'] and r['registeredOfficeAddress'] == '1 High St London'


def test_date_inputs():
    today = date(2026, 11, 13)
    assert parse_date_input('2026-11-01', today) == date(2026, 11, 1)
    assert parse_date_input('7 days', today) == date(2026, 11, 6)
    assert parse_date_input('-2 weeks', today) == date(2026, 10, 30)
    assert parse_date_input('yesterday', today) == date(2026, 11, 12)
    assert parse_date_input('', today) is None


def test_advanced_params():
    assert advanced_searches({'searchQueries': ['x']}, False) == []
    searches = advanced_searches({'incorporatedFrom': '2026-11-01', 'sicCodes': ['56101', '5610'],
                                  'companyTypes': ['ltd', 'community-interest-company']}, only_active=True)
    assert len(searches) == 2  # one search per SIC code
    params, label = searches[0]
    p = dict(params)
    assert p['incorporationFromDay'] == 1 and p['incorporationFromMonth'] == 11 and p['incorporationFromYear'] == 2026
    assert ('status', 'active') in params and ('type', 'ltd') in params
    assert ('subtype', 'community-interest-company') in params and p['sicCodes'] == '56101'
    assert searches[1][0][-1] == ('sicCodes', '05610') and label.startswith('SIC 56101')


@needs_new_company_pages
def test_brand_new_company_first_accounts():
    c = company('17571470')
    assert c['accounts'] == {'nextMadeUpTo': '2027-11-30', 'nextDueBy': '2028-08-10', 'lastMadeUpTo': None, 'overdue': False}
    assert c['confirmationStatement']['nextDate'] == '2027-11-09' and c['confirmationStatement']['nextDueBy'] == '2027-11-23'
    assert [s['code'] for s in c['sicCodes']] == ['62012', '62020', '62090', '70229']
