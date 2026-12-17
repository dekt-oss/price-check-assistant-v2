"""2026-12-17 schedule cut (GitHub Actions load): each workflow keeps exactly the agreed cron."""

import re
from pathlib import Path

from purchase_price.scripts import sync_mfds_item_status_index as item_status

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def test_history_backfill_is_manual_only() -> None:
    text = _text("track-b-history-backfill.yml")
    assert "schedule:" not in text
    assert "- cron:" not in text
    assert "workflow_dispatch:" in text


def test_search_timings_runs_weekly_on_monday() -> None:
    assert 'cron: "17 0 * * 1"' in _text("track-b-search-timings.yml")


def test_item_status_cron_days_match_refresh_weekdays() -> None:
    text = _text("mfds-item-status-index.yml")
    match = re.search(r'cron: "47 3 \* \* ([\d,]+)"', text)
    assert match
    # cron: Sunday=0, Wednesday=3; Python weekday(): Monday=0 (Wed=2, Sun=6).
    cron_days = {int(day) for day in match[1].split(",")}
    assert {(day - 1) % 7 for day in cron_days} == set(item_status.REFRESH_WEEKDAYS)
