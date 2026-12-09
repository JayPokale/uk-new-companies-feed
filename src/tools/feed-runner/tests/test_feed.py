"""Offline tests for the feed logic (no Apify needed): python3 -m pytest tests"""
from datetime import datetime, timedelta, timezone

from src.feed import check, columns_for, flatten, row_key, safe_cell, to_csv, update

NOW = datetime(2026, 11, 14, 6, 30, tzinfo=timezone.utc)


def co(number, name='Acme Ltd', **extra):
    return {'companyNumber': number, 'companyName': name,
            'sicCodes': [{'code': '62020', 'description': 'IT consultancy'}], **extra}


def run(rows, seen=None, history=None, now=NOW, days=90, cap=5000):
    return update(rows, key_fields=['companyNumber'], seen=seen or {}, history=history or [],
                  now=now, history_days=days, max_history_rows=cap)


def test_flatten():
    flat = flatten({'a': {'b': 1, 'c': {'d': None}}, 'tags': ['x', '', 'y'],
                    'sic': [{'code': '62020', 'description': 'IT consultancy'}, {'code': '62090'}], 'n': None})
    assert flat == {'a.b': 1, 'a.c.d': None, 'tags': 'x; y',
                    'sic': '62020 IT consultancy; 62090', 'n': None}


def test_row_key_falls_back_to_hash_when_key_empty():
    assert row_key({'id': 7}, ['id']) == '7'
    assert len(row_key({'id': None, 'x': 1}, ['id'])) == 40
    assert row_key({'id': None, 'x': 1}, ['id']) != row_key({'id': None, 'x': 2}, ['id'])


def test_first_run_everything_new_then_only_new_rows():
    latest, new, history, seen = run([co('1'), co('2'), co('2')])
    assert [r['companyNumber'] for r in latest] == ['1', '2']  # duplicate in one run dropped
    assert new == latest and history == latest
    assert latest[0]['sicCodes'] == '62020 IT consultancy'

    later = NOW + timedelta(days=1)
    latest2, new2, history2, seen2 = run([co('2'), co('3')], seen, history, now=later)
    assert [r['companyNumber'] for r in new2] == ['3']
    assert latest2[0]['firstSeen'] == NOW.isoformat(timespec='seconds')  # '2' keeps its first sighting
    assert [r['companyNumber'] for r in history2] == ['3', '1', '2']  # newest first
    assert seen2['2'] == [NOW.isoformat(timespec='seconds'), later.isoformat(timespec='seconds')]


def test_rows_that_keep_appearing_are_never_new_again():
    _, _, history, seen = run([co('1')], days=30)
    for day in range(1, 100, 7):  # weekly, for three months: older than the 30-day window
        _, new, history, seen = run([co('1')], seen, history, now=NOW + timedelta(days=day), days=30)
        assert new == []
    assert history == []  # first seen > 30 days ago


def test_forgotten_after_window_then_new_again():
    _, _, history, seen = run([co('1')], days=30)
    _, _, history, seen = run([co('2')], seen, history, now=NOW + timedelta(days=31), days=30)
    assert '1' not in seen
    _, new, _, _ = run([co('1')], seen, history, now=NOW + timedelta(days=32), days=30)
    assert [r['companyNumber'] for r in new] == ['1']


def test_history_cap():
    _, _, history, _ = run([co(str(i)) for i in range(10)], cap=3)
    assert len(history) == 3


def test_check():
    rows = [{'a': 1, 'b': ''}, {'a': 2, 'b': 'x'}]
    assert check(rows, min_items=1, required=['a'], min_fill_percent=95) == []
    assert check(rows, min_items=3, required=[], min_fill_percent=95) == ['2 rows, expected at least 3']
    assert check(rows, min_items=1, required=['b'], min_fill_percent=95) == [
        '"b" filled in 50% of rows, expected at least 95%']
    assert check([], min_items=0, required=['a'], min_fill_percent=95) == []


def test_safe_cell():
    assert safe_cell('=HYPERLINK("http://x")') == '\'=HYPERLINK("http://x")'
    assert safe_cell('@SUM(A1)') == "'@SUM(A1)"
    assert safe_cell('-2+A1') == "'-2+A1"
    assert safe_cell('-5.25') == '-5.25'
    assert safe_cell('+44 (0)20 7946 0000') == '+44 (0)20 7946 0000'
    assert safe_cell(None) == '' and safe_cell(0) == 0 and safe_cell('Acme') == 'Acme'


def test_csv():
    rows = [{'firstSeen': 't1', 'name': 'A, B', 'n': None}, {'firstSeen': 't2', 'name': '=1+1'}]
    assert columns_for(rows, None) == ['firstSeen', 'name', 'n']
    assert columns_for(rows, ['n', 'firstSeen']) == ['firstSeen', 'n']
    assert to_csv(rows, ['firstSeen', 'name', 'n']) == 'firstSeen,name,n\nt1,"A, B",\nt2,\'=1+1,\n'
    assert to_csv([], ['firstSeen', 'name']) == 'firstSeen,name\n'

def test_by_postcode_adds_district_and_filters():
    from src.feed import by_postcode
    rows = [{'n': 1, 'a': '1 Manchester Road, Blackpool, FY1 2AB'},
            {'n': 2, 'a': 'Flat 3, 10 King St, Manchester M2 4LQ'},
            {'n': 3, 'a': '5 Pulteney Rd, Bath, BA2 4EZ, United Kingdom'},
            {'n': 4, 'a': 'Bristol BS1 6QA'}, {'n': 5, 'a': None}]
    assert [r['postcodeDistrict'] for r in by_postcode(rows, 'a', None)] == ['FY1', 'M2', 'BA2', 'BS1', '']
    assert [r['n'] for r in by_postcode(rows, 'a', ['m', 'BA2', ' '])] == [2, 3]
    assert by_postcode([{'x': {'pc': 'EH6 5AB'}}], 'x.pc', ['EH'])[0]['postcodeDistrict'] == 'EH6'
