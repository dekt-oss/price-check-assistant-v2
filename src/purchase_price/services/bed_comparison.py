"""병상 100개당 장비 대수를 병원 묶음과 견준다. 정의: docs/metrics/price.md 11절.

평균 = 묶음 안 병상 수가 확인된 병원의 전체 대수 ÷ 전체 병상 × 100. 그 장비가 0대인 병원의 병상도 분모에 넣고,
병상 수를 모르는 병원은 대수와 병상 모두에서 뺀다. 고른 병원 자신도 조건에 맞는 묶음에는 들어간다.
사실만 돌려주고 많다·적다를 판정하지 않는다.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from purchase_price.services import equipment_trends

BED_COMPARISON_V1 = True
ALL = "전국"
SIMILAR = "동종 규모"
TOP_KIND = equipment_trends.HOLDING_KINDS[0]
SIMILAR_PERCENT = 30
MIN_HOSPITALS = 5


@dataclass(frozen=True)
class BedIndex:
    """holdings 를 한 번 읽어 만든 색인. 화면은 이것을 캐시해 두고 아래 함수에 넘긴다."""

    hospitals: dict[str, dict[str, Any]]  # inst_id -> inst, kind, sido, sigungu, beds(모르면 None)
    majors: dict[str, str]  # 대분류 코드 -> 이름
    devices: dict[str, dict[str, int]]  # 대분류 코드 -> {inst_id: 대수}


def build_index(rows: Iterable[Mapping[str, Any]]) -> BedIndex:
    hospitals: dict[str, dict[str, Any]] = {}
    majors: dict[str, str] = {}
    devices: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        inst_id, code = row["inst_id"], row["major_code"]
        if inst_id not in hospitals:
            hospitals[inst_id] = {k: row[k] for k in ("inst_id", "inst", "kind", "sido", "sigungu")} | {"beds": row["beds"] or None}
        majors[code] = row["major"]
        devices[code][inst_id] += int(row["devices"])
    return BedIndex(hospitals, majors, {code: dict(held) for code, held in devices.items()})


def load_index(path: Path) -> BedIndex | None:
    """추세 스냅샷의 holdings 표로 만든 색인. 표가 없는 옛 스냅샷이면 None."""

    if not equipment_trends.query(path, "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'holdings'"):
        return None
    return build_index(equipment_trends.query(path, "SELECT * FROM holdings"))


def groups(index: BedIndex, inst_id: str | None = None) -> dict[str, dict[str, int]]:
    """{묶음 이름: {병상 수가 확인된 inst_id: 병상 수}}. 전국, (병원을 골랐으면) 동종 규모, 종별 3종, 시도 순서.

    동종 규모는 고른 병원 병상 수의 ±30%(종별 무관)이고, 고른 병원의 병상 수를 모르면 빈 묶음이다."""

    known = {key: h["beds"] for key, h in index.hospitals.items() if h["beds"]}
    out = {ALL: known}
    if inst_id is not None:
        mine = known.get(inst_id)
        out[SIMILAR] = {k: b for k, b in known.items() if mine and abs(b - mine) * 100 <= mine * SIMILAR_PERCENT}
    for field, names in (
        ("kind", equipment_trends.HOLDING_KINDS),
        ("sido", sorted({h["sido"] for h in index.hospitals.values() if h["sido"]})),
    ):
        for name in names:
            out[name] = {k: b for k, b in known.items() if index.hospitals[k][field] == name}
    return out


def _group_stats(held: Mapping[str, int], members: Mapping[str, int]) -> dict[str, Any]:
    owned = [count for inst_id, count in held.items() if count > 0 and inst_id in members]
    average = sum(owned) * 100 / sum(members.values()) if len(members) >= MIN_HOSPITALS else None
    return {"average": average, "hospitals": len(members), "holders": len(owned), "devices": sum(owned)}


def hospital_comparison(index: BedIndex, inst_id: str) -> dict[str, Any] | None:
    """병원 하나의 장비별 표. 우리가 0대여도 묶음 평균이 0보다 큰 장비는 넣는다. 우리 대수가 많은 순.

    묶음 이름은 전국 · 상급종합병원 · 동종 규모 · 그 병원의 시도."""

    me = index.hospitals.get(inst_id)
    if me is None:
        return None
    every = groups(index, inst_id)
    chosen = {name: every.get(name, {}) for name in (ALL, TOP_KIND, SIMILAR, me["sido"])}
    beds = me["beds"]
    items = []
    for code, held in index.devices.items():
        mine = held.get(inst_id, 0)
        stats = {name: _group_stats(held, members) for name, members in chosen.items()}
        if not mine and not any(s["average"] for s in stats.values()):
            continue
        for stat in stats.values():
            known = stat["average"] is not None and beds
            stat["devices_at_average"] = stat["average"] * beds / 100 if known else None
        items.append({
            "major_code": code,
            "major": index.majors[code],
            "devices": mine,
            "per_100_beds": mine * 100 / beds if beds else None,
            "groups": stats,
        })
    items.sort(key=lambda item: (-item["devices"], -(item["groups"][ALL]["average"] or 0), item["major"]))
    return {**me, "group_hospitals": {name: len(members) for name, members in chosen.items()}, "items": items}


def equipment_comparison(index: BedIndex, major_code: str, inst_id: str | None = None) -> list[dict[str, Any]]:
    """장비 하나의 묶음별 평균. 병원을 고르지 않아도 전국 · 종별 3종 · 시도가 나온다."""

    held = index.devices.get(major_code, {})
    return [{"group": name, **_group_stats(held, members)} for name, members in groups(index, inst_id).items()]


def group_hospitals(
    index: BedIndex, major_code: str, group: str = ALL, inst_id: str | None = None
) -> list[dict[str, Any]]:
    """묶음 안 병원별 값(0대인 병원 포함), 병상 100개당 대수가 많은 순. 값이 같으면 우리 병원 먼저."""

    held = index.devices.get(major_code, {})
    rows = [
        {
            **index.hospitals[key],
            "devices": held.get(key, 0),
            "per_100_beds": held.get(key, 0) * 100 / beds,
            "is_me": key == inst_id,
        }
        for key, beds in groups(index, inst_id).get(group, {}).items()
    ]
    return sorted(rows, key=lambda r: (-r["per_100_beds"], not r["is_me"], r["inst"]))
