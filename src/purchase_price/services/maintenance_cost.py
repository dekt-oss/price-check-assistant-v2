"""Small read-only snapshot of hospital maintenance contracts and the lookup for one device.

Rules: docs/metrics/price.md (유지보수비).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

from purchase_price.services import equipment_radar as radar

SCHEMA = 'maintenance-cost-sqlite-v1'
PREFIX = 'derived/v1/maintenance-cost'
STATE_NAME = 'maintenance-cost-current'
MAINTENANCE_CONDITIONS_V1 = True
DISCLOSED_PURCHASES_V1 = True  # build(purchases=)
PURCHASE_DETAIL_V1 = True  # purchases with model and contract detail
_COLUMNS = ('source', 'org', 'name', 'sort', 'amount', 'units', 'days', 'yearly', 'signed', 'vendor', 'url', 'doc_url')
_NOTICE_COLUMNS = ('id', 'posted', 'org', 'name', 'work_url', 'terms_url', 'detail_url', 'url',
                   'conditions', 'yearly', 'repeat')
_PURCHASE_COLUMNS = ('org', 'name', 'amount', 'units', 'bundle', 'signed', 'vendor', 'content', 'period', 'estimate',
                     'dept', 'why', 'model', 'maker', 'model_source', 'notice_no', 'notice_url', 'specs', 'bidders',
                     'org_page')
# 계약내용 that says nothing the name does not.
_EMPTY_CONTENT = re.compile(r'(위)?(계약)?(건)?명(과|와|을)?(같음|동일|참조|상동)|상동|물품(구매)?|수의|수의시담|의료기기|의료비품|의료장비(구매|구입)?'
                            r'|입찰후수의시담|기타연구비용|기타계약수의')


def clean_content(content, name) -> str:
    """계약내용 for the detail window; empty when it repeats the name, is a generic word or carries an account."""
    def bare(text):
        return re.sub(r'\W|계약', '', text or '')

    text = (content or '').strip()
    if '계좌' in text or not bare(text) or bare(text) == bare(name) or _EMPTY_CONTENT.fullmatch(re.sub(r'\W', '', text)):
        return ''
    return text
# Condition files of a notice, in the order that wins when one file names several.
_CONDITIONS = (('work', re.compile(r'과업|과\s*제\s*지시|시방서|규격서|사양서|내용서|설명서')),
               ('terms', re.compile(r'특수\s*(\(일반\)\s*)?조건|특약|계약\s*조건|유의\s*사항')),
               ('detail', re.compile(r'내역서')))
_GENERIC_FILE = re.compile(r'예규|공고문|청렴|서약|입찰\s*유의서|제출\s*서류|안내|양식|각서|협약|확약|동의|시장\s*조사')
_FILE_PREFIX = re.compile(r'^\d{11}-\d\d_\d+_|\((수의시담\s*)?공고용\)')
_GENERAL_TERMS = re.compile(r'일반\s*(계약\s*)?조건')

# Same patterns as the collection tool (price-check-data/tools/build_maintenance.py).
KINDS = [(k, re.compile(p, re.I)) for k, p in [
 ('PACS', r'PACS|영상\s*저장|영상\s*정보|영상\s*전송'), ('CT', r'(?<!SPECT/)(?<!PET/)(?<!PET-)\b(MD)?CT\b|C\.T|CT장|전산화\s*단층|컴퓨터\s*단층|SOMATOM'), ('MRI', r'MRI|자기\s*공명'),
 ('혈관조영장치', r'혈관\s*조영|심혈관\s*촬영|Angio'), ('초음파영상진단장치', r'초음파(?!\s*(세척|흡입|수술|가습|식각))'), ('내시경', r'내시경'),
 ('엑스선촬영장치', r'엑스선(?!.{0,4}(단층|골밀도))|X-?\s?RAY|방사선\s*(발생|촬영)|\bDR\b|C-?ARM|투시'), ('선형가속기', r'선형\s*가속|LINAC|CLINAC'),
 ('감마카메라·PET', r'감마|\bPET\b|SPECT|단광자|양전자'), ('유방촬영장치', r'유방|맘모|Mammo'), ('골밀도측정기', r'골밀도'), ('인공호흡기', r'인공호흡'),
 ('마취기', r'마취기'), ('환자감시장치', r'환자\s*감시'), ('투석기', r'투석'), ('체외충격파쇄석기', r'체외\s*충격|쇄석'), ('멸균기', r'멸균'),
 ('검사분석장비', r'분석기|분석\s*장비|검사\s*장비|분석\s*시스템|질량\s*분석|PCR'), ('원심분리기', r'원심분리'), ('수술로봇', r'다빈치|da\s?vinci|수술.{0,3}로봇|로봇.{0,3}수술'), ('자동조제기', r'조제|ATC')]]
# A signer written as capital Latin words, optionally with a note in brackets; company words keep the piece.
_LATIN_PERSON = re.compile(r'(?!.*\b(?:CO|LTD|INC|KOREA|TECH|MEDICAL|HEALTH|HEALTHCARE|SYSTEMS?|AG|GMBH|BV|SIEMENS|PHILIPS|CANON|HOLOGIC|ELEKTA|VARIAN|FUJIFILM|OLYMPUS|SHIMADZU)\b)[A-Z]+(?: [A-Z]+){1,3}(?:\(.*\))?')
_PRIORITY = ('MRI', '감마카메라·PET', '혈관조영장치', '유방촬영장치', '골밀도측정기', 'CT')
_ACCESSORY = re.compile('필름|젤|겔|세척|소독|포장|카트|튜브|프로브|카세트|지시제|테이프|백(?![혈내])|파우치|커버')


_COMPANY_FORM = re.compile(r'주식회사|유한책임회사|유한회사|\(주\)|㈜|\(유\)')
# 초음파내시경(EUS) is an endoscope; a listing with a comma, ·, / or 및 names two devices.
_SCOPE_ULTRASOUND = re.compile(r'초음파[^,/·및]{0,12}?내시경|내시경[^,/·및]{0,12}?초음파')


def company_names(vendor) -> list[str]:
    """Companies of a vendor cell without the legal form."""
    names = (_COMPANY_FORM.sub('', part).strip() for part in (vendor or '').split(', '))
    return [name for name in names if name]


def top_vendors(rows: Sequence[Mapping], limit: int = 6) -> list[tuple[str, int]]:
    """(company, contracts), most first; spellings differing only in spaces count as one company."""
    spellings: dict[str, Counter] = {}
    for row in rows:
        for key, name in {re.sub(r'\s', '', n): n for n in company_names(row.get('vendor'))}.items():
            spellings.setdefault(key, Counter())[name] += 1
    found = [(counts.most_common(1)[0][0], sum(counts.values())) for counts in spellings.values()]
    return sorted(found, key=lambda item: -item[1])[:limit]


def without_scope_ultrasound(text, kinds: Sequence[str]) -> list[str]:
    """Drop the ultrasound kind when every 초음파 in the name belongs to an ultrasound endoscope."""
    kinds = list(kinds)
    if '초음파영상진단장치' in kinds and '내시경' in kinds and _SCOPE_ULTRASOUND.search(text or ''):
        if '초음파' not in _SCOPE_ULTRASOUND.sub('', text):
            kinds.remove('초음파영상진단장치')
    return kinds


def kinds_of(text) -> list[str]:
    return [kind for kind, pattern in KINDS if pattern.search(text or '')]


def item_kind(text) -> str | None:
    """One kind for a 품목 name on screen; None for consumables and accessories."""
    text = text or ''
    if _ACCESSORY.search(text):
        return None
    found = {kind: match.start() for kind, pattern in KINDS if (match := pattern.search(text))}
    found = {kind: found[kind] for kind in without_scope_ultrasound(text, found)}
    for kind in _PRIORITY:
        if kind in found:
            return kind
    return min(found, key=found.get) if found else None


def clean_vendor(text) -> str:
    """Drop masked pieces and anything that may be a person's name."""
    pieces = (p.strip() for p in re.split(r'[,/\n]', text or ''))
    return ', '.join(p for p in pieces
                     if p and not re.search(r'\*|○|OO|00', p) and not re.fullmatch(r'[가-힣]{1,4}', p)
                     and not _LATIN_PERSON.fullmatch(p))


def condition_files(files) -> dict[str, str]:
    """{work|terms|detail: url} of [(name, url), ...]: the first 나라장터 file of each; generic papers are left out."""
    found: dict[str, str] = {}
    for name, url in files or ():
        name = _FILE_PREFIX.sub('', name or '')
        if not (url or '').startswith('https://www.g2b.go.kr/') or _GENERIC_FILE.search(name):
            continue
        name = _GENERAL_TERMS.sub('', name)
        key = next((key for key, pattern in _CONDITIONS if pattern.search(name)), None)
        if key:
            found.setdefault(key, url)
    return found


@contextmanager
def _database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        if dict(db.execute('SELECT key, value FROM meta')).get('schema') != SCHEMA:
            raise ValueError('Invalid maintenance cost schema')
        yield db


def build(rows: Sequence[Mapping], output: Path, *, data_as_of: str, notices: Sequence[Mapping] = (),
          purchases: Sequence[Mapping] = ()) -> dict:
    """Write the public columns atomically; every vendor passes clean_vendor. Notices without a file are left out."""
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=output.name + '.', suffix='.tmp', dir=output.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        with closing(sqlite3.connect(tmp)) as db:
            db.executescript('''
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE contracts(id INTEGER PRIMARY KEY, source TEXT, org TEXT, name TEXT, sort TEXT,
                                       amount INTEGER, units INTEGER, days INTEGER, yearly INTEGER,
                                       signed TEXT, vendor TEXT, url TEXT, doc_url TEXT);
                CREATE TABLE notices(id INTEGER PRIMARY KEY, posted TEXT, org TEXT, name TEXT, work_url TEXT,
                                     terms_url TEXT, detail_url TEXT, url TEXT, conditions TEXT,
                                     yearly INTEGER, repeat INTEGER);
                CREATE TABLE notice_kinds(notice_id INTEGER, kind TEXT);
                CREATE TABLE contract_kinds(contract_id INTEGER, kind TEXT);
                CREATE INDEX contract_kinds_kind ON contract_kinds(kind);
                CREATE INDEX contract_kinds_contract ON contract_kinds(contract_id);
                CREATE TABLE purchases(id INTEGER PRIMARY KEY, org TEXT, name TEXT, amount INTEGER, units INTEGER,
                                       bundle INTEGER, signed TEXT, vendor TEXT, content TEXT, period TEXT,
                                       estimate INTEGER, dept TEXT, why TEXT, model TEXT, maker TEXT,
                                       model_source TEXT, notice_no TEXT, notice_url TEXT, specs TEXT, bidders TEXT,
                                       org_page TEXT);
                CREATE TABLE purchase_kinds(purchase_id INTEGER, kind TEXT);
            ''')
            for number, row in enumerate(rows, 1):
                values = {**row, 'vendor': clean_vendor(row.get('vendor'))}
                db.execute(f'INSERT INTO contracts VALUES ({",".join("?" * (len(_COLUMNS) + 1))})',
                           (number, *(values.get(column) for column in _COLUMNS)))
                db.executemany('INSERT INTO contract_kinds VALUES (?,?)',
                               [(number, kind) for kind in row.get('kinds') or ()])
            filed = [n for n in notices if n.get('work_url') or n.get('terms_url') or n.get('detail_url')]
            for number, notice in enumerate(filed, 1):
                values = {**notice, 'conditions': json.dumps(notice.get('conditions') or {}, ensure_ascii=False),
                          'repeat': int(bool(notice.get('repeat')))}
                db.execute(f'INSERT INTO notices VALUES ({",".join("?" * len(_NOTICE_COLUMNS))})',
                           (number, *(values.get(column) for column in _NOTICE_COLUMNS[1:])))
                db.executemany('INSERT INTO notice_kinds VALUES (?,?)',
                               [(number, kind) for kind in notice.get('kinds') or ()])
            for number, purchase in enumerate(purchases, 1):
                values = {**purchase, 'vendor': clean_vendor(purchase.get('vendor')),
                          'bundle': int(bool(purchase.get('bundle'))),
                          'content': clean_content(purchase.get('content'), purchase.get('name')),
                          'specs': json.dumps(purchase.get('specs') or [], ensure_ascii=False),
                          # a bidder that may be a person is left out
                          'bidders': json.dumps([[rank, company, amount] for rank, vendor, amount
                                                 in purchase.get('bidders') or ()
                                                 if (company := clean_vendor(vendor))], ensure_ascii=False)}
                db.execute(f'INSERT INTO purchases VALUES ({",".join("?" * (len(_PURCHASE_COLUMNS) + 1))})',
                           (number, *(values.get(column) for column in _PURCHASE_COLUMNS)))
                db.executemany('INSERT INTO purchase_kinds VALUES (?,?)',
                               [(number, kind) for kind in purchase.get('kinds') or ()])
            result = dict(schema=SCHEMA, data_as_of=data_as_of, contracts=len(rows))
            db.executemany('INSERT INTO meta VALUES (?,?)', [(k, str(v)) for k, v in result.items()])
            db.commit()
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Maintenance cost integrity check failed')
        os.replace(tmp, output)
        return result
    finally:
        tmp.unlink(missing_ok=True)


def download_current(settings, cache_dir):
    return radar.download_current(settings, cache_dir, state_name=STATE_NAME, prefix=PREFIX,
                                  schema=SCHEMA, stem='maintenance-cost')


def _model_pattern(model) -> re.Pattern | None:
    """Model name inside a contract name, ignoring spaces and -_./ ; None when too vague to search."""
    text = re.sub(r'[\s\-_./]', '', model or '')
    alnum = re.sub(r'[^A-Za-z0-9]', '', text)
    if not ((len(alnum) >= 3 and re.search(r'\d', alnum)) or re.fullmatch(r'[A-Za-z]{5,}', text)):
        return None
    body = r'[\s\-_./]*'.join(re.escape(character) for character in text)
    return re.compile(rf'(?<![A-Za-z0-9]){body}(?![-./]?\d)', re.I)


def _matches(db, table: str, link: str, order: str, kind: str | None, pattern) -> tuple[list[dict], list[dict]]:
    """(rows naming the model, rows of the kind) of one table and its kind table."""
    rows = [dict(r) for r in db.execute(f'SELECT * FROM {table}s ORDER BY {order} DESC, id')]
    kinds: dict[int, set[str]] = {}
    for row_id, name in db.execute(f'SELECT {link}, kind FROM {table}_kinds'):
        kinds.setdefault(row_id, set()).add(name)
    if table == 'notice':  # here, once per row: both returned lists share the dicts
        for row in rows:
            # A snapshot from before the condition comparison has none of these columns.
            row['conditions'] = json.loads(row.get('conditions') or '{}')
            row.setdefault('yearly', None)
            row.setdefault('repeat', 0)
    return ([r for r in rows if pattern and (pattern.search(r['name'] or '') or pattern.search(r.get('model') or ''))
             and not (kind and kinds.get(r['id']) and kind not in kinds[r['id']])],
            [r for r in rows if kind in kinds.get(r['id'], ())])


def lookup(path, *, kind: str | None, model: str | None) -> dict[str, list[dict]]:
    """Contracts and notices naming the model and those of the kind, newest first."""
    pattern = _model_pattern(model)
    with _database(path) as db:
        model_rows, kind_rows = _matches(db, 'contract', 'contract_id', 'signed', kind, pattern)
        # A snapshot from before the condition files has neither the table nor doc_url.
        old = not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'notices'").fetchone()
        model_notices, kind_notices = ([], []) if old else _matches(db, 'notice', 'notice_id', 'posted', kind, pattern)
    for row in (*model_rows, *kind_rows):
        row.setdefault('doc_url', None)
    return {'model_rows': model_rows, 'kind_rows': kind_rows,
            'model_notices': model_notices, 'kind_notices': kind_notices}


def summary(rows: Sequence[Mapping]) -> dict:
    """1년 비용 of the rows that have one: median, range, middle half, contract and hospital counts."""
    priced = [r for r in rows if r.get('yearly')]
    values = sorted(r['yearly'] for r in priced)
    n = len(values)
    return {
        'count': n,
        'hospitals': len({r.get('org') for r in priced}),
        'median': round(statistics.median(values)) if n else None,
        'low': values[0] if n else None,
        'high': values[-1] if n else None,
        'q1': values[n // 4] if n else None,
        'q3': values[n * 3 // 4] if n else None,
    }
