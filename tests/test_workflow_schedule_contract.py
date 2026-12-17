"""2026-12-17 schedule cut (GitHub Actions load): each workflow keeps exactly the agreed cron."""

import re
from pathlib import Path

import pytest

from purchase_price.scripts import sync_mfds_item_status_index as item_status

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _crons(name: str) -> list[str]:
    # Text scan (no PyYAML dependency); `^\s*- cron:` skips commented lines.
    return re.findall(r'^\s*-\s*cron:\s*"([^"]+)"', _text(name), flags=re.MULTILINE)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("track-b-search-timings.yml", ["17 0 * * 1"]),
        ("mfds-item-status-index.yml", ["47 3 * * 0,3"]),
        ("track-b-daily-backfill.yml", ["10 18 * * 0,2,4"]),
        ("mfds-identity-index.yml", ["23 0 * * 0"]),
        ("news-radar-collect.yml", ["7 1-13/2,21,23 * * *", "30 23 * * *"]),
        ("track-b-history-backfill.yml", []),
    ],
)
def test_schedule_is_exactly_the_agreed_list(name: str, expected: list[str]) -> None:
    assert _crons(name) == expected


def test_history_backfill_stays_manually_runnable() -> None:
    text = _text("track-b-history-backfill.yml")
    assert re.search(r"^  workflow_dispatch:", text, flags=re.MULTILINE)
    assert not re.search(r"^  schedule:", text, flags=re.MULTILINE)


def test_item_status_cron_days_match_refresh_weekdays() -> None:
    text = _text("mfds-item-status-index.yml")
    match = re.search(r'cron: "47 3 \* \* ([\d,]+)"', text)
    assert match
    # cron: Sunday=0, Wednesday=3; Python weekday(): Monday=0 (Wed=2, Sun=6).
    cron_days = {int(day) for day in match[1].split(",")}
    assert {(day - 1) % 7 for day in cron_days} == set(item_status.REFRESH_WEEKDAYS)
