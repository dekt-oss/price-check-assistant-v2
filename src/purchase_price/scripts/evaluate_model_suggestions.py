"""Offline check of the model suggestions and the 세부품명 fallback on a real Track B index.

Plan docs/plans/2026-12-03-similar-models-and-category-fallback.md (6). Local and manual (not CI):
it needs the downloaded serving SQLite. Seeds are fixed, so a run is reproducible.

    python -m purchase_price.scripts.evaluate_model_suggestions --index <track-b.sqlite>
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

from purchase_price.services.matching import normalize_text
from purchase_price.services.model_suggestions import Suggester, _is_model_code, guess_detail_code
from purchase_price.services.track_b_model_stats import build_rows, read_model_stats

NONSENSE = ("ZZ-9999X", "QWERTY", "가나다라마", "ABCDEFG", "XYZ-0000", "테스트모델", "NOPE-1234", "AAAAAA", "12345", "모델명없음")
ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


def _stats(path: Path) -> list[Any]:
    stats = read_model_stats(path, expected_rows=None)
    if stats:
        return stats
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        groups = connection.execute(
            "SELECT model_key, model_name, manufacturer, detail_code, product_class, COUNT(*) "
            "FROM track_b_delivery_lines AS l WHERE model_key IS NOT NULL AND length(model_key) >= 2 "
            "AND unit_price > 0 AND identity_conflict = 0 AND (quantity IS NULL OR quantity != 0) "
            "AND NOT EXISTS (SELECT 1 FROM track_b_delivery_lines AS n "
            "WHERE n.delivery_request_number = l.delivery_request_number "
            "AND n.product_sequence = l.product_sequence AND n.change_order_number > l.change_order_number) "
            "GROUP BY 1, 2, 3, 4, 5"
        ).fetchall()
    finally:
        connection.close()
    return build_rows(groups)


def _variants(key: str, rng: random.Random):
    i = rng.randrange(1, len(key) - 1)
    yield "drop", key[:i] + key[i + 1 :]
    yield "swap", key[: i - 1] + key[i] + key[i - 1] + key[i + 1 :]
    yield "sub", key[:i] + rng.choice(ALPHABET.replace(key[i], "")) + key[i + 1 :]
    yield "cut_tail", key[: max(4, len(key) - 3)]
    yield "extra_prefix", "sj" + key


def evaluate(path: Path) -> dict[str, Any]:
    started = time.monotonic()
    stats = _stats(path)
    by_key = {s.model_key: s for s in stats}
    suggester = Suggester(stats)
    report: dict[str, Any] = {"models": len(stats), "load_seconds": round(time.monotonic() - started, 1)}

    rng = random.Random(7)
    pool = [s.model_key for s in stats if s.trades >= 3 and re.search(r"\d", s.model_key) and len(s.model_key) >= 5]
    hit, total = Counter(), Counter()
    for key in rng.sample(pool, 300):
        for kind, variant in _variants(key, rng):
            if variant == key or variant in by_key:
                continue
            total[kind] += 1
            hit[kind] += key in {s.model_key for s in suggester.suggest(variant)}
    report["recall_at_5"] = {kind: round(hit[kind] / total[kind], 3) for kind in total}
    report["recall_at_5_all"] = round(sum(hit.values()) / sum(total.values()), 3)
    # "HeartGuardian HR-503" searched as "HR-503": every such code nobody else sells under that name.
    bare = [
        (code, s.model_key)
        for s in stats
        if len(words := s.model_name.split()) > 1
        and _is_model_code(code := normalize_text(words[-1]))
        and code not in by_key
    ]
    found = sum(key in {s.model_key for s in suggester.suggest(code)} for code, key in bare)
    report["bare_code_recall_at_5"] = {"models": len(bare), "recall": round(found / len(bare), 3) if bare else None}
    report["nonsense_with_suggestions"] = {
        q: [(s.model_name, s.similarity, s.trades) for s in got] for q in NONSENSE if (got := suggester.suggest(q))
    }

    def category(keys: list[str]) -> dict[str, Any]:
        outcome = Counter()
        for key in keys:
            guess = guess_detail_code(suggester.suggest(key))  # the model itself is never suggested
            if guess is None:
                outcome["held_back"] += 1
            else:
                outcome["correct" if guess.detail_code == by_key[key].detail_code else "wrong"] += 1
        shown = outcome["correct"] + outcome["wrong"]
        return {**outcome, "shown_share": round(shown / len(keys), 3), "correct_when_shown": round(outcome["correct"] / shown, 3) if shown else None}

    rng = random.Random(11)
    report["category_leave_one_out"] = category(rng.sample(pool, 1000))
    multi_maker = [s.model_key for s in stats if s.makers > 1 and s.trades >= 3]
    multi_code = [s.model_key for s in stats if s.code_share < 1 and s.trades >= 3]
    report["category_multi_maker"] = category(rng.sample(multi_maker, min(50, len(multi_maker))))
    report["category_multi_code"] = category(rng.sample(multi_code, min(50, len(multi_code))))
    report["checks"] = {
        "recall_each_80": all(value >= 0.8 for value in report["recall_at_5"].values()),
        "recall_all_88": report["recall_at_5_all"] >= 0.88,
        "nonsense_none": not report["nonsense_with_suggestions"],
        "category_correct_95": (report["category_leave_one_out"]["correct_when_shown"] or 0) >= 0.95,
    }
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--index", type=Path, required=True)
    args = parser.parse_args(argv)
    report = evaluate(args.index)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(report["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
