"""Small read-only snapshot of hospital maintenance contracts and the lookup for one device.

Rules: docs/metrics/price.md (유지보수비).
"""

from __future__ import annotations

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
MAINTENANCE_V2 = True
_COLUMNS = ('source', 'org', 'name', 'sort', 'amount', 'units', 'days', 'yearly', 'signed', 'vendor', 'url')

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


@contextmanager
def _database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        if dict(db.execute('SELECT key, value FROM meta')).get('schema') != SCHEMA:
            raise ValueError('Invalid maintenance cost schema')
        yield db


def build(rows: Sequence[Mapping], output: Path, *, data_as_of: str) -> dict:
    """Write the public columns atomically; every vendor passes clean_vendor."""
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
                                       signed TEXT, vendor TEXT, url TEXT);
                CREATE TABLE contract_kinds(contract_id INTEGER, kind TEXT);
                CREATE INDEX contract_kinds_kind ON contract_kinds(kind);
                CREATE INDEX contract_kinds_contract ON contract_kinds(contract_id);
            ''')
            for number, row in enumerate(rows, 1):
                values = {**row, 'vendor': clean_vendor(row.get('vendor'))}
                db.execute(f'INSERT INTO contracts VALUES ({",".join("?" * 12)})',
                           (number, *(values.get(column) for column in _COLUMNS)))
                db.executemany('INSERT INTO contract_kinds VALUES (?,?)',
                               [(number, kind) for kind in row.get('kinds') or ()])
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


def lookup(path, *, kind: str | None, model: str | None) -> dict[str, list[dict]]:
    """Contracts naming the model and contracts of the kind, newest first."""
    with _database(path) as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM contracts ORDER BY signed DESC, id')]
        kinds: dict[int, set[str]] = {}
        for contract_id, name in db.execute('SELECT contract_id, kind FROM contract_kinds'):
            kinds.setdefault(contract_id, set()).add(name)
    pattern = _model_pattern(model)
    return {
        'model_rows': [r for r in rows if pattern and pattern.search(r['name'] or '')
                       and not (kind and kinds.get(r['id']) and kind not in kinds[r['id']])],
        'kind_rows': [r for r in rows if kind in kinds.get(r['id'], ())],
    }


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
