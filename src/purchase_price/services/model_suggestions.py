"""'Did you mean' model suggestions and the 세부품명 fallback for a model with no same-model trade.

Plan docs/plans/2026-12-03-similar-models-and-category-fallback.md (3.2, 3.3). Candidates come from
a 3-character inverted index over the traded model keys (track_b_model_stats), re-ranked by
difflib similarity. Measured on the 2026-12-02 index (docs/performance/MODEL_SUGGESTIONS_EVAL_2026-12-03.md):
the true model is in the top 5 for 90.1% of misspelt variants (79.9-100% by kind); the 세부품명 guess
was right for 95.5% of the 73% of cases it was shown. Neither ever feeds the same-product price or
the quote verdict.
"""

from __future__ import annotations

import difflib
import os
import threading
from array import array
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from purchase_price.services.matching import normalize_text
from purchase_price.services.mfds_identity_corroboration import is_weak_model_key
from purchase_price.services.track_b_model_stats import ModelStat, read_model_stats

MODEL_PEERS_V1 = True
# Runtime marker: pages/1_대시보드.py reloads a retained copy that misses "HeartGuardian HR-503" for "HR-503".
BARE_MODEL_SUGGESTIONS_V1 = True
# Runtime marker: a retained copy misses "Efficia DFM100" for "dfm".
PARTIAL_MODEL_SUGGESTIONS_V1 = True
SWITCH_ENV = "PRICE_CHECK_MODEL_SUGGESTIONS"
MEDICAL_SEGMENT = "42"  # 물품분류 앞 두 자리: 의료기기
MIN_SIMILARITY = 0.75
CANDIDATES = 60
CODE_SHARE = 0.6
STRONG_SIMILARITY = 0.9
# A query that is the start of a model name ranks like a close spelling, but below an exact-length
# near match, and never counts as the lone "strong" model of the 세부품명 guess. A model whose name
# starts or ends with the query as whole words always scores this but is listed first, most traded
# first: the code was typed right. Alone it must not pick a 세부품명 either: 75 of the 163 codes that
# end one longer name and are also traded on their own are another product (2026-12-23 index).
PREFIX_MIN = 4
PREFIX_SIMILARITY = 0.85


@dataclass(frozen=True)
class Suggestion:
    model_name: str
    model_key: str
    trades: int
    main_maker: str
    makers: int
    detail_code: str
    product_class: str
    similarity: float


@dataclass(frozen=True)
class CodeGuess:
    detail_code: str
    product_class: str
    supporting: int
    reason: str


def enabled() -> bool:
    return str(os.getenv(SWITCH_ENV, "")).strip().casefold() not in {"0", "false", "no", "off"}


def _trigrams(key: str) -> set[str]:
    return {key[i : i + 3] for i in range(len(key) - 2)}


def _is_model_code(key: str) -> bool:
    return any(char.isdigit() for char in key) and not is_weak_model_key(key)


def _has_edge_words(model_name: str, key: str) -> bool:
    """"HeartGuardian HR-503" ends with "hr503" and "Windows 11 Pro" starts with "windows11";
    "DHR-503" and "HR-503T" do not match "hr503" (whole words only)."""

    words = model_name.split()
    return any(key in {normalize_text(" ".join(words[:cut])), normalize_text(" ".join(words[cut:]))} for cut in range(1, len(words)))


def _starts_a_code(model_name: str, key: str) -> bool:
    """"dfm" starts the code of "Efficia DFM100"; a plain word ("trimmer") or a bare number starts none."""

    if not any(char.isalpha() for char in key):
        return False
    words = model_name.split()
    for cut in range(len(words)):
        rest = normalize_text(" ".join(words[cut:]))
        if rest.startswith(key) and any(char.isdigit() for char in rest[len(key) :]):
            return True
    return False


class Suggester:
    def __init__(self, stats: Sequence[ModelStat]) -> None:
        self._stats = list(stats)
        self._posting: dict[str, array] = {}
        self._by_key: dict[str, int] = {}
        self._by_code: dict[str, array] = {}
        for index, stat in enumerate(self._stats):
            for gram in _trigrams(stat.model_key):
                self._posting.setdefault(gram, array("I")).append(index)
            self._by_key[stat.model_key] = index
            if stat.detail_code:
                self._by_code.setdefault(stat.detail_code, array("I")).append(index)

    def peers(self, query: str, *, limit: int = 5) -> list[Suggestion]:
        """같은 분류 다른 제조사 모델 (plan 2026-12-03 A2): same main 세부품명, different main maker,
        most trades first. No price is used or returned; only a model with its own trades has peers."""

        index = self._by_key.get(normalize_text(query))
        if index is None:
            return []
        own = self._stats[index]
        own_maker = normalize_text(own.main_maker)
        if not own.detail_code or not own_maker:
            return []
        found = [
            stat
            for stat in (self._stats[i] for i in self._by_code.get(own.detail_code, ()))
            if normalize_text(stat.main_maker) not in {"", own_maker}
        ]
        found.sort(key=lambda stat: (-stat.trades, stat.model_key))
        # One model per maker (its most traded): five models of one maker are not five alternatives.
        seen: set[str] = set()
        found = [stat for stat in found if not (normalize_text(stat.main_maker) in seen or seen.add(normalize_text(stat.main_maker)))]
        return [
            Suggestion(stat.model_name, stat.model_key, stat.trades, stat.main_maker, stat.makers,
                       stat.detail_code, stat.product_class, 0.0)
            for stat in found[:limit]
        ]

    def suggest(self, query: str, *, limit: int = 5) -> list[Suggestion]:
        key = normalize_text(query)
        grams = _trigrams(key)
        if not grams:
            return []
        # Every model holding the whole query holds all its trigrams, so the rarest one lists them all.
        rarest = min((self._posting.get(gram, ()) for gram in grams), key=len)
        # Typed only the start of a medical model code: those models come first.
        started = {
            i
            for i in rarest
            if self._stats[i].model_key != key
            and str(self._stats[i].detail_code or "").startswith(MEDICAL_SEGMENT)
            and _starts_a_code(self._stats[i].model_name, key)
        }
        named: set[int] = set()
        if _is_model_code(key):
            named = {i for i in rarest if self._stats[i].model_key != key and _has_edge_words(self._stats[i].model_name, key)}
        shared: Counter[int] = Counter()
        for gram in grams:
            shared.update(self._posting.get(gram, ()))
        scored: list[tuple[int, float, ModelStat]] = []
        for index in (named | started).union(index for index, _count in shared.most_common(CANDIDATES)):
            stat = self._stats[index]
            if stat.model_key == key:
                continue  # the searched model itself: the exact lookup already has it
            ratio = difflib.SequenceMatcher(None, key, stat.model_key).ratio()
            if index in named:
                ratio = PREFIX_SIMILARITY
            elif index in started:
                ratio = max(ratio, PREFIX_SIMILARITY)
            elif len(key) >= PREFIX_MIN and stat.model_key.startswith(key):
                # The start of a longer model name ("pnb70" -> "pnb704"): typed short, not a typo.
                ratio = max(ratio, PREFIX_SIMILARITY)
            if ratio >= MIN_SIMILARITY:
                scored.append((0 if index in named else 1 if index in started else 2, ratio, stat))
        # A started code is a choice, not a spelling: its models go by trades alone.
        scored.sort(key=lambda item: (item[0], 0 if item[0] == 1 else -round(item[1], 2), -item[2].trades, item[2].model_key))
        shown = scored[:limit]
        if started:  # "ipad" is a defibrillator and a tablet: keep room for the two closest other goods
            others = [item for item in scored if item[0] == 2]
            shown = [item for item in scored if item[0] < 2][:limit] + others[:2]
        return [
            Suggestion(
                model_name=stat.model_name,
                model_key=stat.model_key,
                trades=stat.trades,
                main_maker=stat.main_maker,
                makers=stat.makers,
                detail_code=stat.detail_code,
                product_class=stat.product_class,
                similarity=round(ratio, 3),
            )
            for _tier, ratio, stat in shown
        ]


def guess_detail_code(suggestions: Sequence[Suggestion]) -> CodeGuess | None:
    """The 세부품명 most similar models share, or None when the evidence is weak (pure)."""

    weights: Counter[tuple[str, str]] = Counter()
    for suggestion in suggestions:
        if suggestion.detail_code:
            weights[(suggestion.detail_code, suggestion.product_class)] += suggestion.similarity
    if not weights:
        return None
    (code, product_class), weight = weights.most_common(1)[0]
    backing = [s for s in suggestions if s.detail_code == code]
    if weight / sum(weights.values()) < CODE_SHARE:
        return None
    if len(backing) < 2 and max(s.similarity for s in backing) < STRONG_SIMILARITY:
        return None
    reason = (
        f"비슷한 모델 {len(backing)}개가 모두 {product_class}"
        if len(backing) == len(suggestions)
        else f"비슷한 모델 {len(suggestions)}개 중 {len(backing)}개가 {product_class}"
    )
    return CodeGuess(code, product_class, len(backing), reason)


def alternatives(query_text: str, *, has_direct: bool, suggester: Suggester | None) -> dict[str, object]:
    """Suggestions and the 세부품명 guess for a search; empty whenever the model has its own trade.

    A search with same-model trades never gets either, so its price and verdict cannot change.
    """

    result: dict[str, object] = {"suggestions": [], "fallback_reason": "", "fallback_code": "", "fallback_class": ""}
    if has_direct or suggester is None or not str(query_text or "").strip():
        return result
    suggestions = suggester.suggest(query_text)
    result["suggestions"] = [asdict(item) for item in suggestions]
    # Three letters are the start of many products: offer the models, guess no 세부품명 market.
    guess = guess_detail_code(suggestions) if len(normalize_text(query_text)) >= PREFIX_MIN else None
    if guess is not None:
        result.update(fallback_reason=guess.reason, fallback_code=guess.detail_code, fallback_class=guess.product_class)
    return result


_LOCK = threading.Lock()
_CACHE: dict[str, Suggester | None] = {}


def warm(path: Path, *, expected_rows: int | None) -> Suggester | None:
    """Build (once per index file) the suggester; None when the file has no usable stats table."""

    cache_key = f"{path}:{expected_rows}"
    with _LOCK:
        if cache_key in _CACHE:
            return _CACHE[cache_key]
    stats = read_model_stats(path, expected_rows=expected_rows)
    suggester = Suggester(stats) if stats else None
    with _LOCK:
        _CACHE.clear()  # one index file at a time: a refresh replaces the previous one
        _CACHE[cache_key] = suggester
    return suggester


_BUILDING: set[str] = set()


def ready(path: Path, *, expected_rows: int | None) -> Suggester | None:
    """The suggester if already built for this file. Never builds on the caller's thread (a search
    must not wait ~2 s): the first miss starts a background build and answers None this time."""

    cache_key = f"{path}:{expected_rows}"
    with _LOCK:
        if cache_key in _CACHE:
            return _CACHE[cache_key]
        if cache_key in _BUILDING:
            return None
        _BUILDING.add(cache_key)

    def build() -> None:
        try:
            warm(path, expected_rows=expected_rows)
        except Exception:  # noqa: BLE001 - suggestions are optional; the next search retries
            pass
        finally:
            with _LOCK:
                _BUILDING.discard(cache_key)

    threading.Thread(target=build, name="model-suggestions-warm", daemon=True).start()
    return None


def for_current_index() -> Suggester | None:
    """The suggester for the Track B index the search reads; None if off, missing or not built yet."""

    if not enabled():
        return None
    from purchase_price.config import get_settings
    from purchase_price.services import track_b_r2_quote_index

    path, pointer = track_b_r2_quote_index._local_index_snapshot(get_settings())
    if path is None:
        return None
    rows = int((pointer or {}).get("row_count") or 0) or None
    return ready(path, expected_rows=rows)


def reset_for_tests() -> None:
    with _LOCK:
        _CACHE.clear()
        _BUILDING.clear()
