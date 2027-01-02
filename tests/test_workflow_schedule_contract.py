"""2026-12-17 schedule cut (GitHub Actions load): each workflow keeps exactly the agreed cron."""

import re
from pathlib import Path

import pytest

from purchase_price.scripts import sync_mfds_item_status_index as item_status

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


# Text scan (no PyYAML dependency): double-quoted, single-quoted or bare values; `^\s*- cron:` skips comments.
_CRON = re.compile(r"""^\s*-\s*cron:\s*(?:"([^"]*)"|'([^']*)'|([^\s#'"][^#\n]*?))\s*(?:#.*)?$""", re.MULTILINE)


def _parse_crons(text: str) -> list[str]:
    return [double or single or bare for double, single, bare in _CRON.findall(text)]


def _crons(name: str) -> list[str]:
    return _parse_crons(_text(name))


def test_cron_reader_sees_every_quote_style() -> None:
    text = """  schedule:
    - cron: "7 1 * * *"
    - cron: '47 14 * * *'
    - cron: 5 3 * * 1  # bare
    # - cron: "0 0 * * *"
"""
    assert _parse_crons(text) == ["7 1 * * *", "47 14 * * *", "5 3 * * 1"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("track-b-search-timings.yml", ["17 0 * * 1"]),
        ("mfds-item-status-index.yml", ["47 3 * * 0,3"]),
        ("track-b-daily-backfill.yml", ["10 18 * * 0,2,4"]),
        ("mfds-identity-index.yml", ["23 0 * * 0"]),
        ("news-radar-collect.yml", ["7 1-13/2,21,23 * * *", "30 23 * * *"]),
        ("track-b-history-backfill.yml", []),
        ("track-b-supplemental.yml", ["40 17 * * 0"]),
        ("equipment-radar-collect.yml", ["40 19 * * *"]),
        ("award-history-collect.yml", ["20 20 * * 6"]),  # added 2026-12-24 on the owner's request
        ("maintenance-refresh.yml", ["40 18 2-6 * *", "40 18 19-23 1,4,7,10 *"]),
    ],
)
def test_schedule_is_exactly_the_agreed_list(name: str, expected: list[str]) -> None:
    assert _crons(name) == expected


def test_history_backfill_stays_manually_runnable() -> None:
    text = _text("track-b-history-backfill.yml")
    assert re.search(r"^  workflow_dispatch:", text, flags=re.MULTILINE)
    assert not re.search(r"^  schedule:", text, flags=re.MULTILINE)


def test_item_status_cron_days_match_refresh_weekdays() -> None:
    (cron,) = _crons("mfds-item-status-index.yml")
    # cron: Sunday=0, Wednesday=3; Python weekday(): Monday=0 (Wed=2, Sun=6).
    cron_days = {int(day) for day in cron.split()[4].split(",")}
    assert {(day - 1) % 7 for day in cron_days} == set(item_status.REFRESH_WEEKDAYS)
