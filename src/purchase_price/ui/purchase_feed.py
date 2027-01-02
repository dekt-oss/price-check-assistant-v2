"""Shared loader for hospital procurement notices (전국 병원 낙찰 이력 + 대학병원 레이더).

Reused by ``pages/22_주요장비_Radar.py`` and ``pages/25_구매_소식.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from purchase_price.services import equipment_radar as radar
from purchase_price.services import purchase_notices
from purchase_price.ui import award_history as award_history_view

PURCHASE_FEED_HELPER_V1 = True


def load_notices(settings: Any, cache_dir: Path) -> tuple[list[dict], str, list[str]]:
    """(구매 목록, 자료 기준일 문장, 못 읽은 자료 이름). 두 자료는 따로 읽어 한쪽이 없어도 화면이 뜬다."""

    history: list[dict] = []
    radar_rows: list[dict] = []
    as_of: list[str] = []
    failed: list[str] = []
    try:
        path = award_history_view.snapshot_path() if award_history_view.enabled() else None
        if path:
            history = purchase_notices.read_history(path)
            latest = max((r["posted"] or "" for r in history if r["kind"] == "bid"), default="미확인")
            as_of.append(f"전국 병원 {latest}까지")
    except Exception as exc:  # noqa: BLE001 - 대학병원 자료만으로도 보여 준다
        failed.append(f"전국 병원 자료({type(exc).__name__})")
    try:
        found = radar.download_current(settings, cache_dir)
        if found:
            radar_rows, meta = radar.read_sqlite(found[0])
            as_of.append(f"대학병원 {meta.get('data_as_of', '미확인')}까지")
    except Exception as exc:  # noqa: BLE001 - 전국 자료만으로도 보여 준다
        failed.append(f"대학병원 자료({type(exc).__name__})")
    return purchase_notices.purchases(history, radar_rows), " · ".join(as_of), failed
