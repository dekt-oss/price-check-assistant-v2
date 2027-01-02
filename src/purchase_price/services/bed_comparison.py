"""고른 병원의 장비 대수를 비교 병원들과 견준다. 정의: docs/metrics/price.md 11절.

평균 = 비교 병원의 전체 대수 ÷ 전체 병상. 그 장비가 0대인 병원의 병상도 분모에 넣고, 병상 수를 모르는 병원은
대수·병상·병원 수 모두에서 뺀다. 고른 병원 자신은 비교 병원이 아니다. 환산 평균 = 위 값 × 고른 병원 병상이고,
고른 병원의 병상 수를 모르면 비교 병원의 병원당 평균 대수를 쓴다.
사실만 돌려주고 많다·적다를 판정하지 않는다.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from purchase_price.services import equipment_trends

BED_COMPARISON_V3 = True
SAME_KIND = "같은 종별"
SIMILAR = "비슷한 규모"
SAME_SIDO = "같은 시도"
ALL = "전국"
SHOW_ALL = "전체"
SHOW_LESS = "평균보다 적음"
SHOW_NEAR = "평균과 비슷"
SHOW_MORE = "평균보다 많음"
SHOW_MISSING = "우리가 없는 장비"
VIEWS = (SHOW_ALL, SHOW_LESS, SHOW_NEAR, SHOW_MORE, SHOW_MISSING)
BY_GAP = "대수 차이 큰 순"
BY_RATIO = "비율 차이 큰 순"
BY_OWNED = "많이 가진 순"
SORTS = (BY_GAP, BY_RATIO, BY_OWNED)
NEAR = 0.5  # |우리 − 평균| 이 이보다 작으면 「평균과 비슷」, 아니면 적음·많음
RATIO_MIN_AVERAGE = 1  # 비율 차이 큰 순에서 평균이 이보다 작은 장비는 뒤에 놓는다
PICKED_ALL = "전체"
PICKED_MISSING = "우리만 없는 장비"
PICKED_ONLY = "우리만 있는 장비"
PICKED_VIEWS = (PICKED_ALL, PICKED_MISSING, PICKED_ONLY)
ALL_FIELDS = "전체 분야"
FIELDS = {  # 장비 분야: 대분류 코드 앞글자. 모르는 코드는 전체 분야에만 나온다.
    "검체검사": ("A1",),
    "기능검사·감시": ("A2",),
    "내시경": ("A3",),
    "영상·핵의학": ("B1", "B2", "B3"),
    "방사선치료": ("B4",),
    "재활·물리치료": ("C",),
    "수술·처치": ("D",),
    "치과": ("E",),
    "한방": ("F",),
}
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


def _others(index: BedIndex, inst_id: str) -> dict[str, int]:
    """고른 병원을 뺀, 병상 수가 확인된 병원 {inst_id: 병상 수}."""

    return {key: h["beds"] for key, h in index.hospitals.items() if h["beds"] and key != inst_id}


def groups(index: BedIndex, inst_id: str) -> dict[str, dict[str, int]]:
    """{묶음 이름: 비교 병원}. 같은 종별, 비슷한 규모(병상 ±30%, 종별 무관), 같은 시도, 전국, 나머지 종별.

    고른 병원의 병상 수를 모르면 비슷한 규모는 없다."""

    me, known = index.hospitals[inst_id], _others(index, inst_id)

    def where(field: str, value: str) -> dict[str, int]:
        return {k: b for k, b in known.items() if index.hospitals[k][field] == value}

    out = {SAME_KIND: where("kind", me["kind"])}
    if mine := me["beds"]:
        out[SIMILAR] = {k: b for k, b in known.items() if abs(b - mine) * 100 <= mine * SIMILAR_PERCENT}
    out[SAME_SIDO] = where("sido", me["sido"])
    out[ALL] = known
    for kind in equipment_trends.HOLDING_KINDS:
        if kind != me["kind"]:  # 같은 종별과 겹친다
            out[kind] = where("kind", kind)
    return out


def _stats(held: Mapping[str, int], members: Mapping[str, int], beds: int | None) -> dict[str, Any]:
    """``average`` 는 고른 병원 병상에 맞춘 환산 대수(병상을 모르면 병원당 대수)."""

    owned = [held[key] for key in members if held.get(key, 0) > 0]
    average = per_100 = None
    if len(members) >= MIN_HOSPITALS:
        total_beds = sum(members.values())
        per_100 = sum(owned) * 100 / total_beds
        average = sum(owned) * beds / total_beds if beds else sum(owned) / len(members)
    return {"average": average, "per_100_average": per_100, "hospitals": len(members), "holders": len(owned)}


def hospital_comparison(index: BedIndex, inst_id: str, group: str = SAME_KIND) -> dict[str, Any]:
    """장비별 우리 대수와 비교 병원 값(모든 장비). 보여 줄 줄과 순서는 ``arrange`` 가 정한다."""

    me = index.hospitals[inst_id]
    members, beds = groups(index, inst_id)[group], me["beds"]
    items = []
    for code, held in index.devices.items():
        mine = held.get(inst_id, 0)
        items.append({
            "major_code": code,
            "major": index.majors[code],
            "devices": mine,
            "per_100_beds": mine * 100 / beds if beds else None,
            **_stats(held, members, beds),
        })
    return {**me, "hospitals": len(members), "items": items}


def field_of(major_code: str) -> str | None:
    if not major_code[1:2].isdigit():
        return None
    return next((name for name, prefixes in FIELDS.items() if major_code.startswith(prefixes)), None)


def arrange(
    items: Iterable[Mapping[str, Any]],
    view: str = SHOW_ALL,
    sort: str = BY_GAP,
    *,
    searched: bool = False,
    rare: bool = False,
) -> list[Mapping[str, Any]]:
    """보기에 맞는 줄을 정렬 순서로 놓는다.

    우리가 0대인 장비는 비교 병원 절반 이상이 가졌을 때만(검색했으면 모두) 남긴다. ``rare`` 는 「우리가 없는 장비」
    보기에 절반 미만이 가진 장비도 넣는다."""

    def common(i: Mapping[str, Any]) -> bool:
        return bool(i["holders"]) and i["holders"] * 2 >= i["hospitals"]

    if view == SHOW_MISSING:
        missing = (i for i in items if not i["devices"] and (searched or common(i) or (rare and i["holders"])))
        return sorted(missing, key=lambda i: (-i["holders"], i["major"]))
    shown = [i for i in items if i["devices"] or searched or common(i)]
    if view in (SHOW_LESS, SHOW_NEAR, SHOW_MORE):

        def side(i: Mapping[str, Any]) -> str:
            difference = i["devices"] - i["average"]
            if abs(difference) < NEAR:
                return SHOW_NEAR
            return SHOW_MORE if difference > 0 else SHOW_LESS

        shown = [i for i in shown if i["devices"] and i["average"] is not None and side(i) == view]
    if sort == BY_OWNED:
        return sorted(shown, key=lambda i: (-i["devices"], -i["holders"], i["major"]))

    def gap(i: Mapping[str, Any]) -> tuple:
        average = i["average"]
        difference = 0 if average is None else abs(i["devices"] - average)
        if sort == BY_RATIO:
            ratio = difference / average if average else (float("inf") if difference else 0)
            return ((average or 0) < RATIO_MIN_AVERAGE, -ratio, -i["devices"], i["major"])
        return (-difference, -i["devices"], i["major"])

    return sorted(shown, key=gap)


def picked_view(items: Iterable[Mapping[str, Any]], view: str) -> list[Mapping[str, Any]]:
    """직접 고른 병원 보기. ``counts`` 의 첫 값이 우리다."""

    if view == PICKED_MISSING:
        return [i for i in items if not i["counts"][0] and all(i["counts"][1:])]
    if view == PICKED_ONLY:
        return [i for i in items if i["counts"][0] and not any(i["counts"][1:])]
    return list(items)


def nearby_peers(index: BedIndex, inst_id: str, limit: int) -> list[str]:
    """같은 시도·같은 종별 병원. ``limit`` 을 넘으면 병상 수가 가까운 곳(병상 미상은 뒤)."""

    me = index.hospitals[inst_id]

    def distance(key: str) -> tuple:
        h = index.hospitals[key]
        known = bool(h["beds"] and me["beds"])
        return (not known, abs(h["beds"] - me["beds"]) if known else 0, h["inst"])

    same = (
        key for key, h in index.hospitals.items()
        if key != inst_id and me["sido"] and h["sido"] == me["sido"] and h["kind"] == me["kind"]
    )
    return sorted(same, key=distance)[:limit]


def short_sido(sido: str) -> str:
    """부산광역시 → 부산, 경상남도 → 경남, 전북특별자치도 → 전북."""

    return sido[0] + sido[2] if len(sido) == 4 and sido.endswith(("남도", "북도")) else sido[:2]


def picked_comparison(index: BedIndex, inst_id: str, others: Sequence[str]) -> list[dict[str, Any]]:
    """직접 고른 병원들과의 실제 대수. 모두 0대인 장비는 빼고, 병원 사이 대수 차이가 큰 순."""

    items = []
    for code, held in index.devices.items():
        counts = [held.get(key, 0) for key in (inst_id, *others)]
        if any(counts):
            items.append({"major_code": code, "major": index.majors[code], "counts": counts})
    return sorted(items, key=lambda i: (min(i["counts"]) - max(i["counts"]), i["major"]))


def equipment_comparison(index: BedIndex, major_code: str, inst_id: str) -> list[dict[str, Any]]:
    """장비 하나의 묶음별 평균. 병원 구성이 똑같은 묶음은 앞의 것만 남긴다."""

    held, beds = index.devices.get(major_code, {}), index.hospitals[inst_id]["beds"]
    out, seen = [], set()
    for name, members in groups(index, inst_id).items():
        key = frozenset(members)
        if key and key in seen:
            continue
        seen.add(key)
        out.append({"group": name, **_stats(held, members, beds)})
    return out


def sido_comparison(index: BedIndex, major_code: str, inst_id: str) -> list[dict[str, Any]]:
    """장비 하나의 시도별 평균, 큰 순(평균이 없는 시도는 뒤)."""

    held, beds = index.devices.get(major_code, {}), index.hospitals[inst_id]["beds"]
    known = _others(index, inst_id)
    stats = [
        {"group": sido, **_stats(held, {k: b for k, b in known.items() if index.hospitals[k]["sido"] == sido}, beds)}
        for sido in sorted({h["sido"] for h in index.hospitals.values() if h["sido"]})
    ]
    return sorted(stats, key=lambda s: (s["average"] is None, -(s["average"] or 0), s["group"]))


def ranked_hospitals(index: BedIndex, major_code: str, inst_id: str, members: Iterable[str]) -> list[dict[str, Any]]:
    """비교 병원과 우리(맨 위)의 대수·순위. 순위는 1대 이상 가진 병원만, 100병상당 대수가 많은 순이고 같은 값은 공동 순위다.

    우리 병상 수를 모르면 순위 없이 대수가 많은 순이다."""

    held = index.devices.get(major_code, {})
    rows = []
    for key in (inst_id, *members):
        hospital = index.hospitals[key]
        devices = held.get(key, 0)
        per_100 = devices * 100 / hospital["beds"] if hospital["beds"] else None
        rows.append({**hospital, "devices": devices, "per_100_beds": per_100, "is_me": key == inst_id, "rank": None})
    if index.hospitals[inst_id]["beds"]:
        values = [r["per_100_beds"] for r in rows if r["per_100_beds"] is not None]
        for row in rows:
            if row["devices"] and row["per_100_beds"] is not None:
                row["rank"] = 1 + sum(value > row["per_100_beds"] for value in values)
        order = "per_100_beds"
    else:
        order = "devices"
    return sorted(rows, key=lambda r: (not r["is_me"], -(r[order] if r[order] is not None else -1), r["inst"]))
