"""Model suggestions and the 세부품명 fallback (plan docs/plans/2026-12-03-similar-models-and-category-fallback.md)."""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from test_track_b_search_index_sync import (
    FakeArtifactStore,
    FakeStateStore,
    _line,
    _v3_file,
    store_factory,
)

from purchase_price.db import Base
from purchase_price.models import TrackBDeliveryLine
from purchase_price.scripts import sync_g2b_track_b_r2_index as sync_script
from purchase_price.services import model_suggestions as ms
from purchase_price.services.track_b_model_stats import (
    MODEL_STATS_META,
    MODEL_STATS_TABLE,
    ModelStat,
    build_rows,
    ensure_model_stats,
    read_model_stats,
)
from purchase_price.services.track_b_pipeline_state import (
    SERVING_INDEX_STATE_NAME,
    STATE_NAME,
    TrackBPipelineState,
)
from purchase_price.ui.result_layout import model_suggestions_html

ROOT = Path(__file__).resolve().parents[1]


def _stat(key: str, trades: int = 3, code: str = "4321150301", cls: str = "노트북컴퓨터", makers: int = 1) -> ModelStat:
    return ModelStat(key, key.upper(), trades, "삼성전자", makers, code, cls, 1.0)


# ── summary table ──


def test_build_rows_picks_the_main_name_maker_and_code_and_keeps_no_price() -> None:
    groups = [
        ("nt960xjgk72a", "NT960XJG-K72A", "삼성전자(주)", "4321150301", "노트북컴퓨터", 3),
        ("nt960xjgk72a", "NT960XJGK72A", "삼성전자 주식회사", "4321150301", "노트북컴퓨터", 1),
        ("nt960xjgk72a", "NT960XJG-K72A", "엘지전자", "4321150201", "데스크톱컴퓨터", 1),
    ]
    [stat] = build_rows(groups)
    assert stat.model_name == "NT960XJG-K72A" and stat.trades == 5
    assert stat.main_maker == "삼성전자(주)" and stat.makers == 3
    assert (stat.detail_code, stat.product_class, stat.code_share) == ("4321150301", "노트북컴퓨터", 0.8)
    assert not any("price" in field for field in ModelStat.__dataclass_fields__)


def _db(tmp_path: Path) -> Path:
    path = tmp_path / "index.sqlite"
    engine = create_engine(f"sqlite+pysqlite:///{path}")
    Base.metadata.create_all(engine, tables=[TrackBDeliveryLine.__table__])
    from datetime import date

    with Session(engine) as session, session.begin():
        line = _line(1, title="노트북", product_class="노트북컴퓨터", model="NT960XJG-K72A", supplier="삼성전자", when=date(2025, 1, 1))
        cancelled = _line(2, title="노트북", product_class="노트북컴퓨터", model="NT960XJG-K72A", supplier="삼성전자", when=date(2025, 1, 2))
        cancelled.quantity = 0
        conflict = _line(3, title="노트북", product_class="노트북컴퓨터", model="NT960XJG-K72A", supplier="삼성전자", when=date(2025, 1, 3))
        conflict.identity_conflict = True
        # A line delivered (00: +1) and cancelled later (01: 0): neither order is a trade.
        ordered = _line(4, title="노트북", product_class="노트북컴퓨터", model="NT960XJG-K72A", supplier="삼성전자", when=date(2025, 1, 4))
        withdrawn = _line(4, title="노트북", product_class="노트북컴퓨터", model="NT960XJG-K72A", supplier="삼성전자", when=date(2025, 1, 5))
        withdrawn.change_order, withdrawn.change_order_number, withdrawn.quantity = "01", 1, 0
        withdrawn.item_sha256 = "c" * 64
        session.add_all([line, cancelled, conflict, ordered, withdrawn])
    engine.dispose()
    return path


def test_table_skips_cancelled_and_conflicting_lines_and_rebuilds_only_when_rows_change(tmp_path: Path) -> None:
    path = _db(tmp_path)
    engine = create_engine(f"sqlite+pysqlite:///{path}")
    with engine.begin() as connection:
        first = ensure_model_stats(connection, trade_rows=3)
    with engine.begin() as connection:
        second = ensure_model_stats(connection, trade_rows=3)
    with engine.begin() as connection:
        third = ensure_model_stats(connection, trade_rows=4)
    engine.dispose()
    assert first["built"] and not second["built"] and third["built"]
    [stat] = read_model_stats(path, expected_rows=4)
    # Not counted: quantity-0 cancellation, identity conflict, and the older order of a line cancelled later.
    assert stat.trades == 1
    assert read_model_stats(path, expected_rows=999) is None  # a stale table is not used
    with engine.begin() as connection:
        ensure_model_stats(connection, trade_rows=1000)
        assert ensure_model_stats(connection, trade_rows=1005)["built"] is False  # within 1%: kept
        assert ensure_model_stats(connection, trade_rows=1011)["built"] is True  # over 1%: rebuilt
    engine.dispose()
    assert read_model_stats(path, expected_rows=1016) is not None and read_model_stats(path, expected_rows=1030) is None
    (tmp_path / "old").mkdir()
    assert read_model_stats(_db(tmp_path / "old"), expected_rows=None) is None  # an index without the table


def test_a_table_built_by_an_older_version_is_rebuilt_and_never_read(tmp_path: Path) -> None:
    """Codex review: same trade rows, older rules -> rebuild, and the app ignores it meanwhile."""

    path = _db(tmp_path)
    engine = create_engine(f"sqlite+pysqlite:///{path}")
    with engine.begin() as connection:
        ensure_model_stats(connection, trade_rows=5)
        connection.exec_driver_sql(f"UPDATE {MODEL_STATS_META} SET value = 'track-b-model-stats-v1' WHERE key = 'version'")
    assert read_model_stats(path, expected_rows=5) is None
    assert read_model_stats(path, expected_rows=None) is None
    with engine.begin() as connection:
        assert ensure_model_stats(connection, trade_rows=5)["built"] is True
    engine.dispose()
    assert read_model_stats(path, expected_rows=5) is not None


def test_publisher_publishes_a_file_that_only_gained_the_model_table(tmp_path: Path, monkeypatch) -> None:
    previous_key = "derived/v1/track-b-serving/aa/previous.sqlite.gz"
    files = {previous_key: _v3_file(tmp_path / "previous.sqlite")}
    state = FakeStateStore(
        {
            STATE_NAME: TrackBPipelineState.bootstrap().to_payload(),
            SERVING_INDEX_STATE_NAME: {"schema": sync_script.POINTER_SCHEMA, "key": previous_key, "sha256": "a" * 64, "stored_bytes": 1, "uncompressed_bytes": 1},
        }
    )
    artifacts = FakeArtifactStore(files, tmp_path)
    monkeypatch.setattr(sync_script, "Settings", lambda: SimpleNamespace(r2_configured=True))
    monkeypatch.setattr(sync_script.R2OperationalStateStore, "from_settings", lambda _s: state)
    monkeypatch.setattr(sync_script.R2RawEvidenceReader, "from_settings", lambda _s: object())
    monkeypatch.setattr(sync_script.R2ServingIndexStore, "from_settings", store_factory(artifacts, tmp_path))
    assert sync_script.sync(max_bootstrap_objects=10, output=tmp_path / "1.json") == 0

    # A file published before this change: side index already there, model table not yet.
    older = tmp_path / "older.sqlite"
    shutil.copyfile(artifacts.uploads[0], older)
    with sqlite3.connect(older) as connection:
        rows_before = connection.execute("SELECT COUNT(*), SUM(unit_price) FROM track_b_delivery_lines").fetchone()
        connection.execute(f"DROP TABLE {MODEL_STATS_TABLE}")
        connection.execute(f"DROP TABLE {MODEL_STATS_META}")
    files["derived/v1/track-b-serving/bb/older.sqlite.gz"] = older
    state.payloads[SERVING_INDEX_STATE_NAME] = {**state.payloads[SERVING_INDEX_STATE_NAME], "key": "derived/v1/track-b-serving/bb/older.sqlite.gz"}

    assert sync_script.sync(max_bootstrap_objects=10, output=tmp_path / "2.json") == 0
    report = json.loads((tmp_path / "2.json").read_text(encoding="utf-8"))
    assert report["status"] == "SUCCESS" and report["model_stats"]["built"] is True
    assert report["search_index"]["added"] == 0 and len(artifacts.uploads) == 2
    with sqlite3.connect(artifacts.uploads[1]) as connection:
        assert connection.execute(f"SELECT COUNT(*) FROM {MODEL_STATS_TABLE}").fetchone()[0] >= 1
        # The trade rows themselves are untouched; the table only reads them.
        assert connection.execute("SELECT COUNT(*), SUM(unit_price) FROM track_b_delivery_lines").fetchone() == rows_before


# ── suggestions ──


def test_suggestions_find_close_spellings_skip_the_model_itself_and_unrelated_names() -> None:
    suggester = ms.Suggester([_stat("nt960xjgk72a", 1), _stat("nt960xjgkl72g", 4), _stat("benefact"), _stat("nt960xjgk72ag", 9)])
    got = suggester.suggest("NT960XJG-K72AG")
    assert [s.model_key for s in got] == ["nt960xjgk72a", "nt960xjgkl72g"]  # itself excluded, closest first
    assert suggester.suggest("BeneHeart D3") == []  # below the similarity floor
    assert suggester.suggest("ab") == []  # too short for a trigram


def test_same_similarity_prefers_the_model_with_more_trades() -> None:
    suggester = ms.Suggester([_stat("pnb703", 24), _stat("pnb705", 60)])
    assert [s.model_key for s in suggester.suggest("PNB704")] == ["pnb705", "pnb703"]


def _named(name: str, trades: int, code: str = "4217210101", cls: str = "저출력심장충격기") -> ModelStat:
    return ModelStat(ms.normalize_text(name), name, trades, "제조사", 1, code, cls, 1.0)


def test_a_model_code_typed_without_the_leading_name_is_suggested_first() -> None:
    """2026-12-23: "HR-503" (0 trades) only suggested HR-503T, R-503 and DHR-50."""

    suggester = ms.Suggester([_named("HR-503T", 900), _named("DHR-503", 900), _named("HeartGuardian HR-503", 684)])
    got = suggester.suggest("HR-503")
    assert got[0].model_name == "HeartGuardian HR-503"
    assert {s.model_name for s in got[1:]} == {"HR-503T", "DHR-503"}  # still offered, by spelling only
    assert suggester.suggest("hr 503")[0].model_name == "HeartGuardian HR-503"
    assert suggester.suggest("HeartGuardian HR-503") == []  # the model itself


def test_only_a_specific_model_code_matches_the_end_of_a_name() -> None:
    suggester = ms.Suggester([_named("Carestation 620", 4), _named("BiCast v6.0", 257), _named("Rescue Trimmer", 1), _named("UltraClinicDHR-503", 9)])
    for query in ("620", "v6.0", "Trimmer"):  # a bare number, a version, a plain word
        assert suggester.suggest(query) == []
    assert suggester.suggest("HR-503") == []  # part of a word is no match


def test_a_bare_model_code_is_found_among_many_similar_ones_and_never_picks_a_category_alone() -> None:
    crowd = [_named(f"HR-503{i:03d}XYZ", 5) for i in range(ms.CANDIDATES * 2)]
    suggester = ms.Suggester([*crowd, _named("HeartGuardian HR-503", 684)])
    assert suggester.suggest("HR-503")[0].model_name == "HeartGuardian HR-503"
    alone = ms.Suggester([_named("HeartGuardian HR-503", 684)]).suggest("HR-503")
    assert len(alone) == 1 and ms.guess_detail_code(alone) is None
    # A short leading name reads as a 0.92 spelling match; it is still one longer name, not proof.
    alone = ms.Suggester([_named("DR DTCI7-14900KF", 5)]).suggest("DTCI7-14900KF")
    assert len(alone) == 1 and ms.guess_detail_code(alone) is None


def test_the_first_letters_of_a_medical_model_find_it_behind_a_brand_name() -> None:
    """2026-12-26: "dfm" offered only patch panels and weather gear, never "Efficia DFM100"."""

    suggester = ms.Suggester([_named("Efficia DFM100", 25), _named("DFM-S", 258, "4322281805", "통합배선반"),
                              _named("DFM-06", 1, "4111441001", "자동기상관측장비"), _named("ADFM-1", 900)])
    for query in ("dfm", "DFM1", "dfm-10"):
        got = [s.model_name for s in suggester.suggest(query)]
        assert got[0] == "Efficia DFM100", query
    assert ms.alternatives("dfm", has_direct=False, suggester=suggester)["fallback_code"] == ""
    # Most traded first; without a medical match the other goods are still offered.
    beds = ms.Suggester([_named("LUCAS 2", 6), _named("LUCAS3 Chest compression system", 38)])
    assert [s.trades for s in beds.suggest("lucas")] == [38, 6]
    assert ms.Suggester([_named("DFM-S", 258, "4322281805", "통합배선반")]).suggest("dfm")[0].model_name == "DFM-S"


def test_a_medical_match_leaves_room_for_other_goods_of_the_same_name() -> None:
    pads = [_named(f"i-PAD CU-SP{n}", 100 + n) for n in range(1, 8)]
    got = ms.Suggester([*pads, _named("iPad Pro 11", 900, "4321150901", "태블릿컴퓨터")]).suggest("ipad")
    assert got[0].model_name == "i-PAD CU-SP7" and got[-1].model_name == "iPad Pro 11"


def test_with_models_to_offer_the_empty_state_is_one_line_not_a_nothing_found_card() -> None:
    from purchase_price.ui.result_layout import not_found_html

    assert "찾지 못했습니다" in not_found_html("dfm") and "rl-headline" not in not_found_html("<dfm>", has_suggestions=True)
    assert "&lt;dfm&gt;" in not_found_html("<dfm>", has_suggestions=True)
    source = (ROOT / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    assert '("purchase_price.services.model_suggestions", "PARTIAL_MODEL_SUGGESTIONS_V1"),' in source


def test_whole_words_at_either_end_rank_by_trades() -> None:
    """Review 2026-12-24: "... for Windows 11" (22) must not push "Windows 11 Pro" (39,882) down."""

    suggester = ms.Suggester([_named("Endpoint Security for Windows 11", 22), _named("Windows 11 Pro", 39882)])
    assert [s.model_name for s in suggester.suggest("Windows 11")] == ["Windows 11 Pro", "Endpoint Security for Windows 11"]


def test_detail_code_guess_needs_agreement_and_holds_back_otherwise() -> None:
    a, b = _stat("nt960xjgk72a"), _stat("nt960xjgkl72g")
    s = ms.Suggester([a, b]).suggest("nt960xjgk72ag")
    guess = ms.guess_detail_code(s)
    assert guess is not None and guess.detail_code == "4321150301" and "모두 노트북컴퓨터" in guess.reason

    split = [
        ms.Suggestion("A", "a", 3, "", 1, "111", "가", 0.8),
        ms.Suggestion("B", "b", 3, "", 1, "222", "나", 0.8),
    ]
    assert ms.guess_detail_code(split) is None  # 50% share
    lone = [ms.Suggestion("A", "a", 3, "", 1, "111", "가", 0.8)]
    assert ms.guess_detail_code(lone) is None  # one model, not similar enough on its own
    strong = [ms.Suggestion("A", "a", 3, "", 1, "111", "가", 0.93)]
    assert ms.guess_detail_code(strong).detail_code == "111"
    assert ms.guess_detail_code([]) is None


def test_a_search_with_its_own_trades_gets_no_suggestion_and_no_fallback() -> None:
    """Codex review: same-product price and verdict cannot change because nothing is computed."""

    suggester = ms.Suggester([_stat("nt960xjgk72a"), _stat("nt960xjgkl72g")])
    with_trades = ms.alternatives("NT960XJG-K72AG", has_direct=True, suggester=suggester)
    assert with_trades["suggestions"] == [] and with_trades["fallback_code"] == ""
    assert ms.alternatives("NT960XJG-K72AG", has_direct=False, suggester=None)["suggestions"] == []
    without = ms.alternatives("NT960XJG-K72AG", has_direct=False, suggester=suggester)
    assert [row["model_key"] for row in without["suggestions"]] == ["nt960xjgk72a", "nt960xjgkl72g"]
    assert without["fallback_code"] == "4321150301" and without["fallback_class"] == "노트북컴퓨터"


def test_switch_and_background_build_never_make_a_search_wait(tmp_path: Path, monkeypatch) -> None:
    ms.reset_for_tests()
    path = _db(tmp_path)
    engine = create_engine(f"sqlite+pysqlite:///{path}")
    with engine.begin() as connection:
        ensure_model_stats(connection, trade_rows=3)
    engine.dispose()
    assert ms.ready(path, expected_rows=3) is None  # first call starts the build, answers at once
    deadline = time.monotonic() + 10
    while ms.ready(path, expected_rows=3) is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ms.ready(path, expected_rows=3) is not None
    monkeypatch.setenv(ms.SWITCH_ENV, "0")
    assert ms.for_current_index() is None
    ms.reset_for_tests()


# ── screen ──


def test_suggestion_rows_link_to_a_new_tab_search_and_show_no_price() -> None:
    rows = [ms.Suggestion("NT960XJG-K72A", "nt960xjgk72a", 1, "삼성전자", 2, "4321150301", "노트북컴퓨터", 0.96)]
    html = model_suggestions_html(rows, url=lambda name: f"https://app/?q={name}")
    assert 'id="purchase-model-suggestions-v1"' in html and 'data-count="1"' in html
    assert 'href="https://app/?q=NT960XJG-K72A" target="_blank"' in html
    assert "삼성전자 외 1곳" in html and "거래 약 1건" in html
    assert "원" not in html.replace("원래", "")  # no won amount anywhere
    assert "견적 판정에는 쓰지 않습니다" in html
    assert model_suggestions_html([], url=lambda name: "") == ""


def test_dashboard_falls_back_after_the_item_market_and_also_on_the_empty_state() -> None:
    """Codex review: a pending 품목 market that ends up empty must not block the fallback, and the
    "nothing found" state must show it too."""

    source = (ROOT / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    assert "has_item_market" not in source
    assert '_model_alternatives(str(query.model_name or raw_search or ""), has_direct=bool(direct_rows))' in source
    # After _ensure_same_item_market: only when no 품목 market came out of it.
    zero_trade = source.index("        fallback = _fallback_market(state)\n        if fallback is not None:")
    assert source.index('same_item_when = "before-card"\n        _ensure_same_item_market(state)') < zero_trade
    assert "not isinstance(category_market, category_market_service.CategoryMarket)\n        and not any_direct\n" in source
    # The empty state draws it under the suggestions.
    assert "empty_fallback = _fallback_market(state)" in source
    assert 'id="purchase-category-fallback-v1"' in source
    assert "모델명이 적힌 나라장터 거래가 없어" in source and "이 모델의 나라장터 거래가 없어" not in source
    assert "len(market.equipment) * 2 < len(market.trades)" in source
    # The guessed code is loaded alone and never shown as this product's official 세부품명.
    assert "load_category_trades(snapshot.session, [code])" in source
    assert "category_market=None if fallback_used else category_market," in source
    assert "draw_head(None if fallback_used else category_market," in source


def test_a_failing_model_table_never_blocks_publishing_the_trade_index(tmp_path: Path, monkeypatch) -> None:
    previous_key = "derived/v1/track-b-serving/aa/previous.sqlite.gz"
    files = {previous_key: _v3_file(tmp_path / "previous.sqlite")}
    state = FakeStateStore(
        {
            STATE_NAME: TrackBPipelineState.bootstrap().to_payload(),
            SERVING_INDEX_STATE_NAME: {"schema": sync_script.POINTER_SCHEMA, "key": previous_key, "sha256": "a" * 64, "stored_bytes": 1, "uncompressed_bytes": 1},
        }
    )
    artifacts = FakeArtifactStore(files, tmp_path)
    monkeypatch.setattr(sync_script, "Settings", lambda: SimpleNamespace(r2_configured=True))
    monkeypatch.setattr(sync_script.R2OperationalStateStore, "from_settings", lambda _s: state)
    monkeypatch.setattr(sync_script.R2RawEvidenceReader, "from_settings", lambda _s: object())
    monkeypatch.setattr(sync_script.R2ServingIndexStore, "from_settings", store_factory(artifacts, tmp_path))

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(sync_script, "ensure_model_stats", broken)
    assert sync_script.sync(max_bootstrap_objects=10, output=tmp_path / "out.json") == 0
    report = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert report["status"] == "SUCCESS" and len(artifacts.uploads) == 1  # the side index still went out
    assert report["model_stats"] == {"built": False, "error": "OperationalError"}


def test_a_retained_result_layout_is_reloaded_before_suggestions_are_drawn() -> None:
    """Fable review ❌: a process kept from before the deploy has no model_suggestions_html."""

    from purchase_price.ui import result_layout

    source = (ROOT / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    assert result_layout.RESULT_LAYOUT_SUGGESTIONS_V1 is True
    assert '("purchase_price.ui.result_layout", "RESULT_LAYOUT_SUGGESTIONS_V1"),' in source
    markers = source[source.index("_UI_RUNTIME_MARKERS = (") : source.index("\n)\n", source.index("_UI_RUNTIME_MARKERS = ("))]
    assert "RESULT_LAYOUT_SUGGESTIONS_V1" in markers
    # A copy kept from before 2026-12-23 does not know bare model codes.
    assert ms.BARE_MODEL_SUGGESTIONS_V1 is True and result_layout.RESULT_LAYOUT_BARE_MODEL_V1 is True
    assert '("purchase_price.services.model_suggestions", "BARE_MODEL_SUGGESTIONS_V1"),' in markers
    assert '("purchase_price.ui.result_layout", "RESULT_LAYOUT_BARE_MODEL_V1"),' in markers
    # A confirmed 식약처 품목 is never replaced by a guessed 세부품명, and an unreadable index shows none.
    assert "and (not confirmed_item or confirmed_item == guessed_class)" in source
    assert "and not track_b_unavailable\n" in source


def test_peers_are_other_makers_in_the_same_detail_code_most_traded_first() -> None:
    from purchase_price.services.model_suggestions import Suggester
    from purchase_price.services.track_b_model_stats import ModelStat

    def stat(name, maker, code, trades):
        return ModelStat(model_name=name, model_key=name.casefold(), trades=trades, main_maker=maker, makers=1,
                         detail_code=code, product_class="x", code_share=1.0)

    s = Suggester([stat("A1", "GE", "1", 30), stat("A2", "GE", "1", 99), stat("B1", "Philips", "1", 50),
                   stat("C1", "Samsung", "1", 70), stat("C2", "Samsung", "1", 60), stat("D1", "Mindray", "2", 500)])
    assert [p.model_name for p in s.peers("A1")] == ["C1", "B1"]
    assert s.peers("unknown") == []


def test_a_retained_device_page_is_reloaded_for_the_handoff_wording() -> None:
    """Production kept the old device_page after #10 and still said "확인한" until a manual reboot."""

    from purchase_price.ui import device_page

    source = (ROOT / "pages" / "4_의료기기_조회.py").read_text(encoding="utf-8")
    assert device_page.DEVICE_PAGE_HANDOFF_WORDING_V1 is True
    assert '("purchase_price.ui.device_page", "DEVICE_PAGE_HANDOFF_WORDING_V1"),' in source
    assert device_page.handoff_caption_text("신의료기술 고시") == "신의료기술 화면에서 가져온 제품입니다."
