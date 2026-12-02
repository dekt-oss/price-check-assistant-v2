"""One-off gzip index cleanup after the zstd switch (plan 2026-12-02, owner 2026-12-03)."""

from __future__ import annotations

from datetime import date

from purchase_price.scripts import cleanup_r2_gzip_indexes as c

ZST = {"key": "derived/v1/track-b-serving/f6/f6.sqlite.zst", "previous_key": "derived/v1/track-b-serving/f6/f6.sqlite.gz"}


def test_deletes_only_gzip_copies_no_pointer_names() -> None:
    pointers = {"track-b": ZST, "mfds-identity": {"key": "derived/v1/mfds-identity/53/53.sqlite.zst"}}
    listed = {
        "track-b": [(ZST["key"], 687), (ZST["previous_key"], 899), ("derived/v1/track-b-serving/x/x.json", 1)],
        "mfds-identity": [("derived/v1/mfds-identity/53/53.sqlite.zst", 145), ("derived/v1/mfds-identity/19/19.sqlite.gz", 204)],
    }
    report = c.plan_cleanup(pointers, listed)
    assert report["action"] == "delete"
    assert [item["key"] for item in report["delete"]] == [
        ZST["previous_key"],
        "derived/v1/mfds-identity/19/19.sqlite.gz",
    ]
    assert report["bytes"] == 899 + 204


def test_a_pointer_back_on_gzip_stops_everything() -> None:
    pointers = {"track-b": ZST, "mfds-item-status": {"key": "derived/v1/mfds-item-status/db/db.sqlite.gz"}}
    listed = {"track-b": [(ZST["previous_key"], 899)], "mfds-item-status": [("derived/v1/mfds-item-status/db/db.sqlite.gz", 7)]}
    report = c.plan_cleanup(pointers, listed)
    assert report["action"].startswith("stop") and report["delete"] == []


def test_outside_the_window_nothing_is_read_or_deleted() -> None:
    for today in (date(2026, 12, 8), date(2027, 12, 9)):
        report = c.run(apply=True, today=today, not_before=date(2026, 12, 9), not_after=date(2026, 12, 31))
        assert report["action"].startswith("skip") and report["delete"] == []
