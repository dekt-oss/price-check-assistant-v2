"""주요장비 도입 추세 R3: HIRA 의료장비 상세 현황 (yearly CSV) aggregated into one small SQLite.

Plan docs/plans/2026-12-03-next-version-plan.md 5장 R3. HIRA files are 공공누리 1유형 (출처 표시). Each row of
the CSV is (institution, equipment class, model, permit number, count). We keep, per year and 요양종별:
devices and institutions per (대분류, 세분류, 모델), plus `cohort_devices` — devices counted only at
institutions present in every loaded year, so a change is not just hospitals entering or leaving the survey.
Counts only: nothing here is a price, and nothing feeds the quote verdict.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from statistics import median, quantiles
from typing import Any

import pandas as pd

from purchase_price.services.matching import normalize_text
from purchase_price.services.search_routing import parse_permit_number

EQUIPMENT_TRENDS_COMPANY_V1 = True  # 무재시작 배포 때 페이지가 옛 모듈을 다시 읽게 하는 표식
HOLDINGS_V1 = True
TRENDS_COMPARE_V2 = True
UNKNOWN_MODEL = "모델명 미기재"
MIN_PERCENTILE_PEERS = 5
# 외래·검사량이 보유 대수를 정하는 대형 영상·방사선치료 장비(2025 HIRA 대분류 기준). 병상당 비교에서는 흔한 장비 가운데 맨 아래로 보낸다.
# 기본 순서에서 먼저 보여 줄 만큼 흔한 장비의 보유 병원 가운데 값(이보다 드물면 작은 차이도 백분위가 크게 벌어진다).
COMMON_MEDIAN = {"per_100_beds": 0.5, "count": 2.0}
COUNT_RECOMMENDED_MAJORS = frozenset({
    "전산화단층촬영장치",
    "콘 빔(Cone beam) CT",
    "자기공명영상진단기",
    "양전자단층촬영장치",
    "감마카메라",
    "혈관조영촬영장치",
    "선형가속기",
    "후장전치료기",
    "감마나이프",
    "사이버나이프",
    "토모테라피",
    "양성자치료기",
})
TRENDS_SCHEMA = "equipment-trends-sqlite-v1"
TRENDS_PREFIX = "derived/v1/equipment-trends"
TRENDS_STATE_NAME = "equipment-trends-current"
HIRA_COLUMNS = ["inst_id", "inst", "kind", "sido", "sigungu", "major", "major_code", "minor", "minor_code", "model",
                "permit", "count"]
COLUMNS = ("year", "kind", "major_code", "major", "minor", "model", "devices", "institutions", "cohort_devices",
           "registered_company")
COMPANY_COLUMN = "허가업체"


@cache  # 색인 약 190만 줄에 서로 다른 번호는 약 7만 5천 개
def permit_key(value: object) -> str:
    """같은 허가번호를 같은 글자로: 식약처 형식이면 parse_permit_number 의 key, 아니면 글자만 남기고 '호' 를 뗀다."""

    parsed = parse_permit_number(value)
    return parsed.key if parsed else normalize_text(str(value or "")).removesuffix("호")


@cache
def permit_family_key(value: object) -> str:
    """제조/수입과 연도-번호만 남긴 키("제97-91"). 하이픈이 있어 permit_key 와 겹치지 않는다. 식약처 형식이 아니면 빈칸.

    HIRA 는 옛 번호(제허97-91)를, 식약처 색인은 인증·신고로 바뀐 번호(제인 97-91)를 적고, HIRA 신고번호에는 지역·체외가 빠지기도 한다. 번호만으로는 다른 제품과
    겹치므로(2026-12-22 실측) 이 키로 이을 때는 모델명도 같아야 한다."""

    parsed = parse_permit_number(value)
    return f"{parsed.kind[0]}{parsed.year}-{int(parsed.serial)}" if parsed else ""


def load_permit_companies(index_path: Path) -> dict[str, dict[str, set[str]]]:
    """식약처 품목 식별 색인(읽기 전용) -> {permit_key 와 permit_family_key: {허가업체(수입사·제조사): {그 번호의 모델명 정규화 값}}}."""

    companies: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    with sqlite3.connect(f"file:{index_path.as_posix()}?mode=ro", uri=True) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(mfds_identity)")}
        model_sql = "model_name" if "model_name" in columns else "NULL"
        for number, company, model_name in db.execute(
            f"SELECT DISTINCT permit_number, registered_company, {model_sql} FROM mfds_identity "
            "WHERE permit_number IS NOT NULL AND TRIM(registered_company) != ''"
        ):
            company, model = company.strip(), normalize_text(model_name)
            for key in filter(None, (permit_key(number), permit_family_key(number))):
                companies[key][company].add(model)
    db.close()
    return companies


def _resolve_company(companies: Mapping[str, Mapping[str, set[str]]], permit: str, model: str) -> str:
    """모델명이 맞는 업체를 같은 허가번호, permit_family_key 순서로 찾는다(둘 이상이면 빈칸). 없으면 같은 허가번호의 업체가 하나일 때만 그 업체."""

    exact = companies.get(permit_key(permit)) or {}
    key = normalize_text(model)
    if key:  # 빈 키는 색인의 빈 모델명과 "일치"로 잡히면 안 된다
        for by_company in (exact, companies.get(permit_family_key(permit)) or {}):
            hits = [c for c, models in by_company.items() if key in models]
            if hits:
                return hits[0] if len(hits) == 1 else ""
    return next(iter(exact)) if len(exact) == 1 else ""


def read_hira_csv(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, encoding="cp949", dtype=str)
    if len(frame.columns) != len(HIRA_COLUMNS):
        raise ValueError(f"{path.name}: expected {len(HIRA_COLUMNS)} columns, got {len(frame.columns)}")
    frame.columns = HIRA_COLUMNS
    numbers = pd.to_numeric(frame["count"], errors="coerce")
    bad = numbers.isna() | (numbers < 0) | (numbers % 1 != 0)
    if bad.any():  # a broken file must not be published as a real snapshot
        raise ValueError(f"{path.name}: {int(bad.sum())} rows with a missing, negative or fractional 장비수")
    frame["count"] = numbers.astype(int)
    frame["model"] = frame["model"].fillna("").str.strip().replace("", UNKNOWN_MODEL)
    frame["minor"] = frame["minor"].fillna("").str.strip()
    return frame


def _model_companies(frames: Mapping[int, pd.DataFrame], permit_companies: Mapping[str, Mapping[str, set[str]]]) -> dict[tuple[str, str], str]:
    """(대분류 코드, 모델) -> 식약처와 이어진 장비 대수 합이 가장 큰 업체(동률이면 이름순). 이어지지 않으면 키가 없다."""

    totals: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for frame in frames.values():
        for code, model, permit, count in zip(
            frame["major_code"].fillna(""), frame["model"], frame["permit"].fillna(""), frame["count"], strict=True
        ):
            company = _resolve_company(permit_companies, permit, model)
            if company and model not in ("", UNKNOWN_MODEL):
                totals[(code, model)][company] += int(count)
    return {key: min(by_company, key=lambda c: (-by_company[c], c)) for key, by_company in totals.items()}


def aggregate(frames: Mapping[int, pd.DataFrame], permit_companies: Mapping[str, Mapping[str, set[str]]] | None = None) -> list[dict[str, Any]]:
    """Rows per (year, 요양종별, 대분류, 세분류, 모델); needs at least one year.

    `permit_companies` (load_permit_companies 의 결과) 가 있으면 모델마다 허가업체 하나를 모든 행에 같은 값으로 붙인다."""

    company_of = _model_companies(frames, permit_companies or {})
    cohort = set.intersection(*(set(frame["inst_id"]) for frame in frames.values()))
    rows: list[dict[str, Any]] = []
    for year, frame in sorted(frames.items()):
        frame = frame.assign(cohort_count=frame["count"].where(frame["inst_id"].isin(cohort), 0))
        keys = ["kind", "major_code", "major", "minor", "model"]
        grouped = frame.fillna({k: "" for k in keys}).groupby(keys).agg(
            devices=("count", "sum"),
            institutions=("inst_id", "nunique"),
            cohort_devices=("cohort_count", "sum"),
        )
        for key, values in grouped.iterrows():
            row = {**dict(zip(keys, key, strict=True)), "year": year, **{k: int(v) for k, v in values.items()}}
            rows.append({**row, "registered_company": company_of.get((row["major_code"], row["model"]), "")})
    return rows


def write_sqlite(
    rows: Iterable[Mapping[str, Any]],
    path: Path,
    *,
    years: Sequence[int],
    source: str,
    holdings: Sequence[Mapping[str, Any]] = (),
    holdings_meta: Mapping[str, str] | None = None,
) -> int:
    path.unlink(missing_ok=True)
    rows = list(rows)
    with sqlite3.connect(path) as db:
        if holdings:
            db.execute(f"CREATE TABLE holdings ({', '.join(HOLDING_COLUMNS)})")
            db.executemany(f"INSERT INTO holdings VALUES ({', '.join('?' for _ in HOLDING_COLUMNS)})",
                           [tuple(row[c] for c in HOLDING_COLUMNS) for row in holdings])
            db.execute("CREATE INDEX holdings_kind ON holdings (kind)")
        db.execute(f"CREATE TABLE trends ({', '.join(COLUMNS)})")
        db.executemany(f"INSERT INTO trends VALUES ({', '.join('?' for _ in COLUMNS)})",
                       [tuple({"registered_company": "", **row}[c] for c in COLUMNS) for row in rows])
        db.execute("CREATE INDEX trends_major ON trends (major_code, year)")
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("schema", TRENDS_SCHEMA), ("years", ",".join(str(y) for y in years)), ("source", source), ("rows", str(len(rows))),
            *(holdings_meta or {}).items(),
        ])
    db.close()
    return len(rows)


def read_sqlite(path: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        meta = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM meta")}
        if meta.get("schema") != TRENDS_SCHEMA:
            raise ValueError(f"not an equipment trends snapshot: {meta.get('schema')}")
        rows = [dict(r) for r in db.execute("SELECT * FROM trends")]
    db.close()
    return rows, meta


def model_table(
    rows: Iterable[Mapping[str, Any]],
    *,
    major_code: str,
    kinds: Iterable[str],
    minor: str | None = None,
    limit: int | None = 15,
    years: Sequence[int] | None = None,
) -> list[dict[str, Any]]:
    """Top models of one 대분류 in the newest year with each year's count and the 같은 기관 기준 change."""

    kinds = set(kinds)
    devices: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    cohort: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    company: dict[str, str] = {}
    rows = list(rows)
    # The snapshot's years, not just those left after filtering: a model gone in the newest year shows 0.
    all_years: set[int] = set(years) if years else {row["year"] for row in rows}
    seen: set[int] = set()
    has_company_key = False
    for row in rows:
        if row["major_code"] != major_code or row["kind"] not in kinds or (minor and row["minor"] != minor):
            continue
        seen.add(row["year"])
        devices[row["model"]][row["year"]] += row["devices"]
        cohort[row["model"]][row["year"]] += row["cohort_devices"]
        has_company_key = has_company_key or "registered_company" in row
        # 모델마다 발행 때 정한 값이 모든 행에 같다. 옛 스냅샷에는 칸이 없다.
        company[row["model"]] = company.get(row["model"]) or row.get("registered_company") or ""
    if not seen or not all_years:
        return []
    years = all_years
    first, last = min(years), max(years)
    show_company = has_company_key  # 칸이 없는 옛 스냅샷만 열을 숨긴다(새 스냅샷은 모두 빈칸이어도 보인다)
    table = []
    for model, by_year in devices.items():
        entry: dict[str, Any] = {"모델": model}
        if show_company:
            entry[COMPANY_COLUMN] = company[model]
        entry.update({f"{year}년": by_year.get(year, 0) for year in sorted(years)})
        if first != last:
            entry[f"증감({first}→{last}, 같은 기관)"] = cohort[model].get(last, 0) - cohort[model].get(first, 0)
        table.append(entry)
    table.sort(key=lambda e: (-e[f"{last}년"], e["모델"]))
    return table if limit is None else table[:limit]


def model_trade_counts(stats: Iterable[Any] | None) -> dict[str, int] | None:
    """track_b_model_stats 결과 -> {model_key: 거래 건수}. 통계를 못 읽었으면 None(0건과 구별)."""

    if stats is None:
        return None
    counts: dict[str, int] = {}
    for stat in stats:
        key = str(getattr(stat, "model_key", "") or "")
        if key:
            counts[key] = max(counts.get(key, 0), int(getattr(stat, "trades", 0) or 0))
    return counts


def lookup_model_trades(model: str, trade_counts: Mapping[str, int] | None) -> int | None:
    """모델명의 나라장터 거래 수. 통계 읽기 실패(None)와 0건을 구별한다."""

    if trade_counts is None:
        return None
    if not model or model == UNKNOWN_MODEL:
        return 0
    key = normalize_text(model)
    return int(trade_counts.get(key, 0)) if key else 0


def _trend_end_label(end: int, delta: int, *, multi_year: bool) -> str:
    if not multi_year:
        return f"{end:,}대"
    sign = "+" if delta > 0 else ""
    return f"{end:,}대 ({sign}{delta:,})"


def trend_models(
    rows: Iterable[Mapping[str, Any]],
    *,
    major_code: str,
    kinds: Iterable[str],
    minor: str | None = None,
    years: Sequence[int] | None = None,
    sort_by: str = "growth",
    limit: int = 12,
) -> tuple[list[dict[str, Any]], list[int]]:
    """덤벨 그림용 모델 목록(최대 limit개, 미기재 제외)과 기준 연도 목록.

    sort_by='growth' 는 같은 기관 기준(cohort)만, 'total' 은 전체 신고 대수만 써서 두 값을 섞지 않는다."""

    kinds_set = set(kinds)
    rows_list = list(rows)
    all_years = sorted(set(years) if years else {int(row["year"]) for row in rows_list})
    if not all_years:
        return [], []
    use_cohort = sort_by == "growth" and len(all_years) > 1
    field = "cohort_devices" if use_cohort else "devices"
    counts: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    company: dict[str, str] = {}
    seen: set[int] = set()
    for row in rows_list:
        if row["major_code"] != major_code or row["kind"] not in kinds_set or (minor and row["minor"] != minor):
            continue
        model = str(row["model"] or "").strip()
        if not model or model == UNKNOWN_MODEL:
            continue
        year = int(row["year"])
        seen.add(year)
        counts[model][year] += int(row[field])
        company[model] = company.get(model) or str(row.get("registered_company") or "")
    if not seen:
        return [], all_years
    first, last = all_years[0], all_years[-1]
    multi_year = first != last
    items: list[dict[str, Any]] = []
    for model, by_year in counts.items():
        start = by_year.get(first, 0)
        end = by_year.get(last, 0)
        if start == 0 and end == 0:
            continue
        delta = end - start
        items.append({
            "model": model,
            "registered_company": company[model],
            "start": start,
            "end": end,
            "delta": delta,
            "label": _trend_end_label(end, delta, multi_year=multi_year),
            "basis": "cohort" if use_cohort else "total",
        })
    if sort_by == "growth" and multi_year:
        items.sort(key=lambda e: (-e["delta"], -e["end"], e["model"]))
    else:
        items.sort(key=lambda e: (-e["end"], -e["delta"], e["model"]))
    return items[:limit], all_years


def model_detail(
    rows: Iterable[Mapping[str, Any]],
    *,
    major_code: str,
    model: str,
    kinds: Iterable[str],
    minor: str | None = None,
    years: Sequence[int] | None = None,
) -> dict[str, Any]:
    """모델 상세 창 자료: 연도별 신고 대수, 최신 연도 종별 보유 기관 수, 허가업체."""

    kinds_set = set(kinds)
    rows_list = list(rows)
    all_years = sorted(set(years) if years else {int(row["year"]) for row in rows_list})
    by_year_devices: dict[int, int] = defaultdict(int)
    by_year_cohort: dict[int, int] = defaultdict(int)
    by_year_inst: dict[int, int] = defaultdict(int)
    by_kind_inst: dict[str, int] = defaultdict(int)
    by_kind_devices: dict[str, int] = defaultdict(int)
    company = ""
    last_year = all_years[-1] if all_years else None
    for row in rows_list:
        if (
            row["major_code"] != major_code
            or row["model"] != model
            or row["kind"] not in kinds_set
            or (minor and row["minor"] != minor)
        ):
            continue
        year = int(row["year"])
        devices = int(row["devices"])
        institutions = int(row["institutions"])
        by_year_devices[year] += devices
        by_year_cohort[year] += int(row["cohort_devices"])
        by_year_inst[year] += institutions
        company = company or str(row.get("registered_company") or "")
        if year == last_year:
            by_kind_inst[str(row["kind"])] += institutions
            by_kind_devices[str(row["kind"])] += devices
    yearly = [
        {
            "year": y,
            "devices": by_year_devices.get(y, 0),
            "cohort_devices": by_year_cohort.get(y, 0),
            "institutions": by_year_inst.get(y, 0),
        }
        for y in all_years
    ]
    institutions_by_kind = [
        {"kind": k, "institutions": by_kind_inst[k], "devices": by_kind_devices[k]}
        for k in sorted(by_kind_inst, key=lambda k: (-by_kind_inst[k], -by_kind_devices[k], k))
        if by_kind_inst[k] > 0 or by_kind_devices[k] > 0
    ]
    return {
        "model": model,
        "major_code": major_code,
        "registered_company": company,
        "years": all_years,
        "yearly": yearly,
        "institutions_by_kind": institutions_by_kind,
        "total_institutions": sum(item["institutions"] for item in institutions_by_kind),
        "latest_devices": by_year_devices.get(last_year, 0) if last_year is not None else 0,
    }


def traded_models_for_major(
    rows: Iterable[Mapping[str, Any]],
    *,
    major_code: str,
    trade_counts: Mapping[str, int] | None,
    exclude_model: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """같은 장비 대분류에서 나라장터 거래가 1건 이상 있는 모델 목록(거래 많은 순)."""

    if trade_counts is None:
        return []
    rows_list = [r for r in rows if r["major_code"] == major_code]
    if not rows_list:
        return []
    last_year = max(int(r["year"]) for r in rows_list)
    latest_devices: dict[str, int] = defaultdict(int)
    company: dict[str, str] = {}
    seen_models: set[str] = set()
    for row in rows_list:
        model = str(row["model"] or "").strip()
        if not model or model == UNKNOWN_MODEL or model == exclude_model:
            continue
        seen_models.add(model)
        company[model] = company.get(model) or str(row.get("registered_company") or "")
        if int(row["year"]) == last_year:
            latest_devices[model] += int(row["devices"])
    found = []
    for model in seen_models:
        trades = lookup_model_trades(model, trade_counts) or 0
        if trades >= 1:
            found.append({
                "model": model,
                "registered_company": company[model],
                "trades": trades,
                "latest_devices": latest_devices.get(model, 0),
            })
    found.sort(key=lambda e: (-e["trades"], -e["latest_devices"], e["model"]))
    return found[:limit]


def download_current(settings: Any, cache_dir: Path) -> Path | None:
    from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore
    from purchase_price.storage.r2_state import R2OperationalStateStore

    pointer = R2OperationalStateStore.from_settings(settings).read_json(TRENDS_STATE_NAME)
    if not pointer:
        return None
    destination = cache_dir / f"trends-{pointer['sha256']}.sqlite"
    if not destination.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        store = R2ServingIndexStore.from_settings(settings, prefix=TRENDS_PREFIX, schema=TRENDS_SCHEMA)
        store.download_sqlite(R2ServingIndexRef(str(pointer["key"]), str(pointer["sha256"]), 0, 0), destination)
    return destination


def query(path: Path, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute(sql, params)]
    db.close()
    return rows


def majors(path: Path) -> dict[str, str]:
    """{대분류 코드: 이름}, most devices first."""

    sql = "SELECT major_code, major, SUM(devices) AS n FROM trends GROUP BY major_code, major ORDER BY n DESC"
    return {r["major_code"]: r["major"] for r in query(path, sql)}


def minors(path: Path, major_code: str) -> list[str]:
    sql = "SELECT DISTINCT minor FROM trends WHERE major_code = ? AND minor != '' ORDER BY minor"
    return [r["minor"] for r in query(path, sql, (major_code,))]


def rows_for(path: Path, major_code: str) -> list[dict[str, Any]]:
    return query(path, "SELECT * FROM trends WHERE major_code = ?", (major_code,))


def meta(path: Path) -> dict[str, str]:
    return {r["key"]: r["value"] for r in query(path, "SELECT key, value FROM meta")}


# 병원별 보유 비교(⑥-1). 옛 스냅샷에는 holdings 표가 없다.
HOLDING_KINDS = ("상급종합병원", "종합병원", "병원")
HOLDING_COLUMNS = ("inst_id", "inst", "kind", "sido", "sigungu", "major_code", "major", "devices", "beds")
# 암호화 요양기호는 base64 글자뿐이다. 2025 파일은 폐업 기관 9곳에 "2026.1.1. 이후 폐업된 요양기관 등" 같은 자리표시를 같이 쓴다.
_ENCRYPTED_ID = re.compile(r"[A-Za-z0-9+/=]{20,}")
# data.go.kr 15051059 시설정보의 입원 병상. 분만실·수술실·응급실·물리치료실은 뺀다
# (2026-12-22 대학병원 14곳에서 이 합이 허가병상수와 1개 이내로 맞았다).
BED_COLUMNS = (
    "일반입원실상급병상수", "일반입원실일반병상수", "성인중환자병상수", "소아중환자병상수", "신생아중환자병상수",
    "정신과폐쇄상급병상수", "정신과폐쇄일반병상수", "정신과개방상급병상수", "정신과개방일반병상수",
    "격리병실병상수", "무균치료실병상수",
)


def read_facility_csv(path: Path) -> dict[str, int]:
    """{암호화요양기호: 입원 병상 수}. 병상이 0인 기관은 넣지 않는다."""

    frame = pd.read_csv(path, encoding="cp949", dtype=str)
    missing = [c for c in ("암호화요양기호", *BED_COLUMNS) if c not in frame.columns]
    if missing:
        raise ValueError(f"{path.name}: 시설정보 파일이 아닙니다(없는 칸: {', '.join(missing)})")
    beds = frame[list(BED_COLUMNS)].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1)
    return {str(key): int(n) for key, n in zip(frame["암호화요양기호"], beds, strict=True) if n > 0}


def holdings(frame: pd.DataFrame, beds: Mapping[str, int]) -> list[dict[str, Any]]:
    """한 해 CSV 의 기관 × 대분류 보유 대수(상급종합·종합·병원)와 그 기관의 병상 수(없으면 None)."""

    keys = ["inst_id", "inst", "kind", "sido", "sigungu", "major_code", "major"]
    frame = frame.fillna({k: "" for k in keys})
    frame = frame[frame["kind"].isin(HOLDING_KINDS) & frame["inst_id"].str.fullmatch(_ENCRYPTED_ID)]
    grouped = frame.groupby(keys)["count"].sum()
    return [{**dict(zip(keys, key, strict=True)), "devices": int(n), "beds": beds.get(key[0])} for key, n in grouped.items()]


def holding_institutions(path: Path) -> list[dict[str, Any]]:
    if not query(path, "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'holdings'"):
        return []
    sql = "SELECT inst_id, inst, kind, sido, sigungu, MAX(beds) AS beds FROM holdings GROUP BY inst_id, inst, kind, sido, sigungu ORDER BY inst"
    return query(path, sql)


def holding_rows(path: Path, kind: str) -> list[dict[str, Any]]:
    return query(path, "SELECT * FROM holdings WHERE kind = ?", (kind,))


def compare_holdings(
    rows: Iterable[Mapping[str, Any]], inst_id: str, *, same_sido: bool = False
) -> tuple[list[dict[str, Any]], int]:
    """한 기관의 대분류별 보유 대수를 같은 종별(선택하면 같은 시도) 기관과 견준 표와 비교 기관 수.

    우리 기관이 가진 장비와, 비교 기관 절반 이상이 가진 장비를 보인다. 가운데 값은 그 장비를 가진 기관만 센다."""

    rows = list(rows)
    mine = {r["major_code"]: r for r in rows if r["inst_id"] == inst_id}
    if not mine:
        return [], 0
    me = next(iter(mine.values()))
    peers = [r for r in rows if r["inst_id"] != inst_id and r["kind"] == me["kind"] and (not same_sido or r["sido"] == me["sido"])]
    peer_count = len({r["inst_id"] for r in peers})
    by_major: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in peers:
        by_major[row["major_code"]].append(row)
    codes = set(mine) | {code for code, held in by_major.items() if len(held) * 2 >= peer_count}
    table = []
    for code in codes:
        held, own = by_major.get(code, []), mine.get(code)
        per_bed = [r["devices"] * 100 / r["beds"] for r in held if r["beds"]]
        devices = own["devices"] if own else 0
        table.append({
            "장비": (own or held[0])["major"],
            "우리 병원 대수": devices,
            "우리 병원 병상 100개당": round(devices * 100 / me["beds"], 2) if me["beds"] else None,
            "보유 병원 가운데 값(대수)": median(r["devices"] for r in held) if held else None,
            "보유 병원 병상 100개당 가운데 값": round(median(per_bed), 2) if per_bed else None,
            "보유 병원 비율(%)": round(len(held) * 100 / peer_count) if peer_count else None,
        })
    table.sort(key=lambda e: (-e["우리 병원 대수"], -(e["보유 병원 비율(%)"] or 0), e["장비"]))
    return table, peer_count


def mid_rank_percentile(value: float, peer_values: Sequence[float]) -> float | None:
    """비교 병원 값들 안에서의 백분위(0~100, 동률은 mid-rank). 비교 병원이 5곳 미만이면 None."""

    if len(peer_values) < MIN_PERCENTILE_PEERS:
        return None
    less = sum(1 for v in peer_values if v < value)
    equal = sum(1 for v in peer_values if v == value)
    return round((less + 0.5 * equal) / len(peer_values) * 100.0, 1)


def position_label(percentile: float | None) -> str:
    """판정(부족·과잉·적정) 없이 비교 병원 안에서의 위치만 말한다."""

    if percentile is None:
        return ""
    if percentile < 25.0:
        return "비교 병원보다 적은 쪽"
    if percentile > 75.0:
        return "비교 병원보다 많은 쪽"
    return "비교 병원 가운데 구간"


def _holding_metric(devices: int, beds: int | None, unit: str) -> float | None:
    if unit == "count":
        return float(devices)
    if not beds or beds <= 0:
        return None
    return devices * 100.0 / beds


@dataclass(frozen=True)
class HoldingItem:
    major_code: str
    major: str
    my_devices: int
    my_value: float | None
    peer_median: float | None
    holder_count: int
    all_holder_count: int
    peer_count: int
    holder_pct: int | None
    percentile: float | None
    position: str
    count_recommended: bool
    peer_values: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class HoldingComparison:
    inst_id: str
    inst: str
    kind: str
    sido: str
    beds: int | None
    unit: str
    peer_count: int
    peer_names: tuple[str, ...]
    my_beds_missing: bool
    chart_items: tuple[HoldingItem, ...]
    few_peer_items: tuple[HoldingItem, ...]
    missing_items: tuple[HoldingItem, ...]


def holding_comparison(
    rows: Iterable[Mapping[str, Any]],
    inst_id: str,
    *,
    unit: str = "per_100_beds",
    same_sido: bool = False,
    sort_by: str = "gap",
) -> HoldingComparison | None:
    """한 병원의 장비별 보유 위치를 백분위 위치도·적은 비교군 표·미보유 목록으로 나눠 계산한다."""

    rows_list = list(rows)
    mine_rows = [r for r in rows_list if r["inst_id"] == inst_id]
    if not mine_rows:
        return None
    me = mine_rows[0]
    my_beds = int(me["beds"]) if me.get("beds") else None
    mine = {r["major_code"]: r for r in mine_rows if int(r["devices"]) > 0}
    peers = [
        r
        for r in rows_list
        if r["inst_id"] != inst_id
        and r["kind"] == me["kind"]
        and (not same_sido or r["sido"] == me["sido"])
    ]
    peer_insts = {r["inst_id"]: str(r["inst"]) for r in peers}
    peer_count = len(peer_insts)
    peer_names = tuple(sorted(peer_insts.values()))

    by_major: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in peers:
        if int(row["devices"]) > 0:
            by_major[row["major_code"]].append(row)

    my_beds_missing = unit == "per_100_beds" and my_beds is None
    codes = set(mine) | {code for code, held in by_major.items() if peer_count and len(held) * 2 >= peer_count}

    chart_items: list[HoldingItem] = []
    few_peer_items: list[HoldingItem] = []
    missing_items: list[HoldingItem] = []

    for code in codes:
        own = mine.get(code)
        held = by_major.get(code, [])
        major_name = str((own or held[0])["major"])
        my_devices = int(own["devices"]) if own else 0
        my_value = _holding_metric(my_devices, my_beds, unit) if own else (0.0 if not my_beds_missing else None)

        valid_peers: list[tuple[str, float]] = []
        for r in held:
            val = _holding_metric(int(r["devices"]), int(r["beds"]) if r.get("beds") else None, unit)
            if val is not None:
                valid_peers.append((str(r["inst"]), val))
        valid_peers.sort(key=lambda pair: (-pair[1], pair[0]))
        peer_vals = [val for _, val in valid_peers]
        peer_med = float(median(peer_vals)) if peer_vals else None
        all_holder_count = len(held)
        holder_pct = round(all_holder_count * 100 / peer_count) if peer_count else None
        count_rec = major_name in COUNT_RECOMMENDED_MAJORS

        if my_devices == 0:
            if peer_count and all_holder_count * 2 >= peer_count:
                missing_items.append(
                    HoldingItem(
                        major_code=code,
                        major=major_name,
                        my_devices=0,
                        my_value=my_value,
                        peer_median=peer_med,
                        holder_count=len(peer_vals),
                        all_holder_count=all_holder_count,
                        peer_count=peer_count,
                        holder_pct=holder_pct,
                        percentile=None,
                        position="",
                        count_recommended=count_rec,
                        peer_values=tuple(valid_peers),
                    )
                )
            continue

        if my_beds_missing:
            continue

        assert my_value is not None
        pct = mid_rank_percentile(my_value, peer_vals)
        item = HoldingItem(
            major_code=code,
            major=major_name,
            my_devices=my_devices,
            my_value=my_value,
            peer_median=peer_med,
            holder_count=len(peer_vals),
            all_holder_count=all_holder_count,
            peer_count=peer_count,
            holder_pct=holder_pct,
            percentile=pct,
            position=position_label(pct),
            count_recommended=count_rec,
            peer_values=tuple(valid_peers),
        )
        if pct is not None:
            chart_items.append(item)
        else:
            few_peer_items.append(item)

    def _chart_key(item: HoldingItem) -> tuple[Any, ...]:
        gap = abs((item.percentile if item.percentile is not None else 50.0) - 50.0)
        bottom = item.count_recommended if unit == "per_100_beds" else False
        if sort_by == "count":
            return (bottom, -item.my_devices, -gap, item.major)
        common = (item.peer_median or 0) >= COMMON_MEDIAN[unit] and item.all_holder_count * 2 >= item.peer_count
        return (not common, bottom, -gap, -item.my_devices, item.major)

    chart_items.sort(key=_chart_key)
    few_peer_items.sort(
        key=lambda item: (item.count_recommended if unit == "per_100_beds" else False, -item.my_devices, item.major)
    )
    missing_items.sort(key=lambda item: (-(item.holder_pct or 0), -item.all_holder_count, item.major))

    return HoldingComparison(
        inst_id=inst_id,
        inst=str(me["inst"]),
        kind=str(me["kind"]),
        sido=str(me["sido"]),
        beds=my_beds,
        unit=unit,
        peer_count=peer_count,
        peer_names=peer_names,
        my_beds_missing=my_beds_missing,
        chart_items=tuple(chart_items),
        few_peer_items=tuple(few_peer_items),
        missing_items=tuple(missing_items),
    )


def equipment_holding_detail(
    rows: Iterable[Mapping[str, Any]],
    inst_id: str,
    major_code: str,
    *,
    unit: str = "per_100_beds",
    same_sido: bool = False,
    limit: int = 40,
) -> dict[str, Any] | None:
    """장비 상세 창 자료: 병원별 막대(최대 limit곳, 밖이면 우리 병원을 더함), 전체 병원, 우리 순위, 가운데 값, 보유 비율."""

    rows_list = list(rows)
    mine_rows = [r for r in rows_list if r["inst_id"] == inst_id]
    if not mine_rows:
        return None
    me = mine_rows[0]
    my_beds = int(me["beds"]) if me.get("beds") else None
    own = next((r for r in mine_rows if r["major_code"] == major_code and int(r["devices"]) > 0), None)
    peers = [
        r
        for r in rows_list
        if r["inst_id"] != inst_id
        and r["kind"] == me["kind"]
        and (not same_sido or r["sido"] == me["sido"])
    ]
    peer_count = len({r["inst_id"] for r in peers})
    peer_holders = [r for r in peers if r["major_code"] == major_code and int(r["devices"]) > 0]
    major_name = str((own or (peer_holders[0] if peer_holders else {})).get("major") or major_code)

    my_devices = int(own["devices"]) if own else 0
    my_value = _holding_metric(my_devices, my_beds, unit) if own else None

    ranked: list[dict[str, Any]] = []
    peer_valid_vals: list[float] = []
    excluded_no_beds = 0
    for r in peer_holders:
        beds = int(r["beds"]) if r.get("beds") else None
        val = _holding_metric(int(r["devices"]), beds, unit)
        if val is None:
            excluded_no_beds += 1
            continue
        peer_valid_vals.append(val)
        ranked.append({
            "inst_id": str(r["inst_id"]),
            "inst": str(r["inst"]),
            "devices": int(r["devices"]),
            "beds": beds,
            "value": val,
            "is_me": False,
        })
    if own is not None and my_value is not None:
        ranked.append({
            "inst_id": inst_id,
            "inst": str(me["inst"]),
            "devices": my_devices,
            "beds": my_beds,
            "value": my_value,
            "is_me": True,
        })

    ranked.sort(key=lambda h: (-h["value"], not h["is_me"], h["inst"]))
    ranked_total = len(ranked)
    rank = (
        1 + sum(1 for h in ranked if h["value"] > my_value)
        if own is not None and my_value is not None
        else None
    )

    truncated = ranked_total > limit
    shown = ranked[:limit]
    if truncated and own is not None and my_value is not None and not any(h["is_me"] for h in shown):
        my_entry = next(h for h in ranked if h["is_me"])
        shown = [*shown, my_entry]

    peer_med = float(median(peer_valid_vals)) if peer_valid_vals else None
    pct = mid_rank_percentile(my_value, peer_valid_vals) if my_value is not None else None
    peer_holder_count = len(peer_holders)
    holder_pct = round(peer_holder_count * 100 / peer_count) if peer_count else None

    return {
        "major_code": major_code,
        "major": major_name,
        "unit": unit,
        "inst": str(me["inst"]),
        "my_devices": my_devices,
        "my_value": my_value,
        "peer_count": peer_count,
        "peer_holder_count": peer_holder_count,
        "holder_pct": holder_pct,
        "peer_median": peer_med,
        "middle_half": tuple(quantiles(peer_valid_vals, n=4, method="inclusive")[::2]) if pct is not None else None,
        "percentile": pct,
        "position": position_label(pct),
        "rank": rank,
        "ranked_total": ranked_total,
        "excluded_no_beds": excluded_no_beds,
        "truncated": truncated,
        "hospitals": shown,
        "all_hospitals": ranked,
    }
