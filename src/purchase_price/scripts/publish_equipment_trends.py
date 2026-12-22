"""Aggregate HIRA 의료장비 상세 현황 CSVs and publish the 도입 추세 snapshot to R2 (plan 2026-12-03 R3).

    python -m purchase_price.scripts.publish_equipment_trends <2023.csv> <2024.csv> <2025.csv> [--dry-run --output x.sqlite] --facility-csv <시설정보.csv> [--mfds-index 식약처색인.sqlite]

--facility-csv 는 data.go.kr 15051059 「전국 병의원 및 약국 현황」 ZIP 안의 「3.의료기관별상세정보서비스_01_시설정보」
CSV 다. 가장 최근 연도 장비 현황과 이 파일의 병상 수로 병원별 보유 비교 표(holdings)를 만든다.
--mfds-index 를 주면 그 파일을, 안 주면 R2 의 식약처 품목 식별 색인(읽기만)을 내려받아 허가번호로 허가업체를 붙인다.

Run by hand once a year when HIRA publishes a new file (the CSVs are downloaded from data.go.kr 15051055;
past years from the HIRA open-data portal). The year comes from the file name (..._YYYYMMDD.csv).
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from purchase_price.config import get_settings
from purchase_price.services import equipment_trends as trends


def _permit_companies(index: Path | None) -> dict[str, dict[str, set[str]]]:
    if index is None:
        from purchase_price.services.mfds_identity_r2 import _local_index_path

        try:
            index = _local_index_path(get_settings())
        except Exception as exc:  # 색인 없이 허가업체가 빈 스냅샷을 조용히 만들지 않는다
            raise SystemExit(f"식약처 색인을 내려받지 못했습니다 ({type(exc).__name__}). --mfds-index 로 파일을 주세요.") from exc
        if index is None:
            raise SystemExit("식약처 색인이 R2 에 없습니다. --mfds-index 로 파일을 주세요.")
    elif not index.is_file():
        raise SystemExit(f"식약처 색인 파일이 없습니다: {index}")
    return trends.load_permit_companies(index)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--facility-csv", type=Path, required=True, help="15051059 시설정보 CSV (병상 수)")
    parser.add_argument("--mfds-index", type=Path, help="식약처 품목 식별 색인 SQLite (없으면 R2 에서 읽는다)")
    args = parser.parse_args()
    frames = {}
    for path in args.csv:
        match = re.search(r"(\d{4})\d{4}\.csv$", path.name)
        if not match:
            raise SystemExit(f"year not found in file name: {path.name}")
        year = int(match.group(1))
        if year in frames:
            raise SystemExit(f"two files for {year}: give one file per year")
        frames[year] = trends.read_hira_csv(path)
    if not args.facility_csv.is_file():
        raise SystemExit(f"시설정보 파일이 없습니다: {args.facility_csv}")
    latest = max(frames)
    holdings = trends.holdings(frames[latest], trends.read_facility_csv(args.facility_csv))
    institutions = {h["inst_id"] for h in holdings}
    without_beds = {h["inst_id"] for h in holdings if not h["beds"]}
    # 보유 비교 표가 비거나 병상이 10% 넘게 안 이어진 스냅샷은 올리지 않는다(2025 장비·2026.9 시설정보 실측: 1,796곳 중 병상 없음 60곳)
    if not institutions or len(without_beds) > len(institutions) * 0.1:
        raise SystemExit(f"보유 비교 자료가 이상합니다: 기관 {len(institutions)}곳, 병상 없음 {len(without_beds)}곳. 시설정보 파일을 확인하세요.")
    rows = trends.aggregate(frames, permit_companies=_permit_companies(args.mfds_index))
    source = "건강보험심사평가원_의료장비 상세 현황 (data.go.kr 15051055, 공공누리 1유형)"
    holdings_meta = {
        "holdings_year": str(latest),
        "holdings_beds_source": f"건강보험심사평가원_전국 병의원 및 약국 현황 (data.go.kr 15051059, 공공누리 1유형) {args.facility_csv.stem}",
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = args.output or Path(tmp) / "trends.sqlite"
        trends.write_sqlite(rows, path, years=sorted(frames), source=source, holdings=holdings, holdings_meta=holdings_meta)
        models = {(r["major_code"], r["model"]): bool(r["registered_company"]) for r in rows}
        summary = {"years": sorted(frames), "rows": len(rows), "bytes": path.stat().st_size,
                   "models_with_company": sum(models.values()), "models_without_company": len(models) - sum(models.values()),
                   "holdings_institutions": len(institutions), "holdings_institutions_without_beds": len(without_beds)}
        if not args.dry_run:
            from purchase_price.storage.r2_serving_index import R2ServingIndexStore
            from purchase_price.storage.r2_state import R2OperationalStateStore

            settings = get_settings()
            ref = R2ServingIndexStore.from_settings(settings, prefix=trends.TRENDS_PREFIX, schema=trends.TRENDS_SCHEMA).put_sqlite(path)
            state = R2OperationalStateStore.from_settings(settings)
            current = state.read_json(trends.TRENDS_STATE_NAME)
            if not current or current.get("key") != ref.key:
                state.write_json(trends.TRENDS_STATE_NAME, {
                    "key": ref.key, "sha256": ref.sha256, "years": sorted(frames), "rows": len(rows),
                    "previous": {"key": current["key"], "sha256": current["sha256"]} if current else None,
                })
            summary["published"] = ref.key
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
