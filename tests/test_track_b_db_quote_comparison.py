from __future__ import annotations

from decimal import Decimal
from time import perf_counter

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from purchase_price.db import Base
from purchase_price.domain import MatchGrade, PriceEvidenceStatus
from purchase_price.models import TrackBDeliveryLine
from purchase_price.schemas import ProductQuery
from purchase_price.scripts.validate_g2b_track_b_db_live import _find_comparison_case
from purchase_price.services.g2b_track_b_normalization import (
    TrackBIdentityConflictError,
    TrackBRawPage,
)
from purchase_price.services.track_b_db_quote_comparison import (
    compare_track_b_models_batch,
    compare_track_b_quote,
    ingest_track_b_page,
    lookup_track_b_quote,
)


def _item(*, change: str = "00", price: str | None = "90", title: str | None = None):
    item = {
        "cntrctDlvrReqNo": "REQ-1",
        "cntrctDlvrReqChgOrd": change,
        "prdctSno": "1",
        "dtilPrdctClsfcNo": "4010190201",
        "prdctIdntNoNm": title or "제습기, 나우이엘, MA-045DT, 45L/d",
        "prdctQty": "1",
        "prdctAmt": price or "90",
        "cntrctDlvrReqDate": "20260901",
        "corpNm": "공급사A",
        "dminsttNm": "구매기관B",
        "prdctUnit": "대",
        "cntrctDlvrDivNm": "일반납품",
        "cntrctDivNm": "단가계약",
        "dlvryCndtnNm": "현장설치도",
    }
    if price is not None:
        item["prdctUprc"] = price
    return item


def _page(items: list[dict[str, str]]) -> TrackBRawPage:
    return TrackBRawPage(
        payload={
            "schema": "g2b-track-b-page-v1",
            "operation": "getSpcifyPrdlstPrcureInfoList",
            "request": {
                "detail_code": "4010190201",
                "begin_date": "2025-09-12",
                "end_date": "2026-09-11",
                "page_no": 1,
                "page_size": 999,
                "final_change_order_filter": "OMITTED",
            },
            "response": {"items": items},
        },
        raw_object_key="raw/v1/getSpcifyPrdlstPrcureInfoList-page/test.json.gz",
        raw_payload_sha256="a" * 64,
    )


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as value:
        yield value
    engine.dispose()


def _query(model: str = "MA-045DT") -> ProductQuery:
    return ProductQuery(
        product_name="제습기",
        manufacturer="나우이엘",
        model_name=model,
        specification="45L/d",
    )


def test_upload_comparison_uses_only_latest_explicit_unit_price(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(change="00", price="80")]))
    ingest_track_b_page(session, _page([_item(change="01", price="90")]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.status == "success"
    assert result.evidence_status == PriceEvidenceStatus.FOUND
    assert len(result.candidates) == 1
    assert result.candidates[0].price == Decimal("90")
    assert result.candidates[0].delta_percent == Decimal("11.1")
    assert result.candidates[0].source_record_id == "delivery:REQ-1|change:01|line:1"
    assert result.candidates[0].raw_object_key.endswith("test.json.gz")
    assert result.candidates[0].supplier == "공급사A"
    assert result.candidates[0].demand_institution == "구매기관B"
    assert result.candidates[0].unit == "대"
    assert result.candidates[0].contract_delivery_type == "일반납품"
    assert result.candidates[0].contract_type == "단가계약"
    assert result.candidates[0].delivery_condition == "현장설치도"
    assert len(session.scalars(select(TrackBDeliveryLine)).all()) == 2


def test_replay_is_idempotent_and_divergent_identity_is_quarantined(session: Session) -> None:
    first = _page([_item()])
    assert ingest_track_b_page(session, first).inserted == 1
    assert ingest_track_b_page(session, first).replayed == 1
    changed = _item()
    changed["prdctUprc"] = "91"
    conflict = ingest_track_b_page(session, _page([changed]))
    session.commit()

    assert conflict.conflicts == 1
    assert len(session.scalars(select(TrackBDeliveryLine)).all()) == 1
    stored = session.scalar(select(TrackBDeliveryLine))
    assert stored is not None
    assert stored.identity_conflict is True
    assert stored.identity_conflict_count == 1
    assert compare_track_b_quote(
        session, _query(), quote_unit_price=Decimal("100")
    ).candidates == ()


def test_cross_page_non_serving_field_change_is_semantic_replay(session: Session) -> None:
    first = _item()
    first["dlvrTmlmtDate"] = "20260910"
    changed_deadline = _item()
    changed_deadline["dlvrTmlmtDate"] = "20260911"

    assert ingest_track_b_page(session, _page([first])).inserted == 1
    replay = ingest_track_b_page(session, _page([changed_deadline]))

    assert replay.inserted == 0
    assert replay.replayed == 1


def test_missing_source_unit_price_uses_labeled_calculation_and_caps_grade(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(price=None)]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.status == "success"
    assert result.evidence_status == PriceEvidenceStatus.FOUND
    assert len(result.candidates) == 1
    candidate = result.candidates[0]
    assert candidate.price == Decimal("90")
    assert candidate.unit_price_basis.value == "calculated_unit_price"
    assert candidate.match_grade == MatchGrade.B
    assert "calculated_unit_price_caps_grade_at_b" in candidate.match_note


def test_missing_or_zero_unit_price_without_calculation_evidence_is_not_displayed(
    session: Session,
) -> None:
    missing = _item(price=None)
    missing["prdctAmt"] = ""
    zero = _item(change="01", price="0")
    ingest_track_b_page(session, _page([missing, zero]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.status == "success_0"
    assert result.evidence_status == PriceEvidenceStatus.ZERO
    assert result.candidates == ()


def test_multi_model_shell_batches_50_models_in_one_select(session: Session) -> None:
    items: list[dict[str, str]] = []
    queries: list[ProductQuery] = []
    for sequence in range(1, 51):
        model = f"MA-{sequence:04d}"
        item = _item(title=f"제습기, 나우이엘, {model}, 45L/d")
        item["prdctSno"] = str(sequence)
        items.append(item)
        queries.append(
            ProductQuery(
                product_name="제습기",
                manufacturer="나우이엘",
                model_name=model,
                specification="45L/d",
            )
        )
    ingest_track_b_page(session, _page(items))
    session.commit()

    selects = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        nonlocal selects
        if statement.lstrip().upper().startswith("SELECT"):
            selects += 1

    event.listen(session.bind, "before_cursor_execute", count_selects)
    started = perf_counter()
    try:
        results = compare_track_b_models_batch(session, tuple(queries))
    finally:
        elapsed = perf_counter() - started
        event.remove(session.bind, "before_cursor_execute", count_selects)

    assert elapsed < 5.0
    assert len(results) == 50
    assert all(result.evidence_status == PriceEvidenceStatus.FOUND for result in results)
    assert all(len(result.candidates) == 1 for result in results)
    assert selects == 1


def test_model_prefix_is_not_promoted_to_price_comparison(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(title="제습기, 나우이엘, MA-045DTX, 45L/d")]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.status == "success_0"
    assert result.candidates == ()
    assert result.reference_candidates
    assert result.reference_candidates[0].price == Decimal("90")
    assert not hasattr(result.reference_candidates[0], "delta_percent")


def test_one_character_model_typo_is_only_an_identity_suggestion(session: Session) -> None:
    ingest_track_b_page(session, _page([_item()]))
    session.commit()

    result = compare_track_b_quote(
        session,
        _query(model="MA-045DX"),
        quote_unit_price=Decimal("100"),
    )

    assert result.status == "success_0"
    assert result.candidates == ()
    assert len(result.suggestions) == 1
    assert result.suggestions[0].model_name == "MA-045DT"
    assert not hasattr(result.suggestions[0], "price")


def test_ingest_batches_existing_identity_queries(session: Session) -> None:
    items = []
    for sequence in range(1, 101):
        item = _item(title=f"제습기, 나우이엘, MA-{sequence:04d}, 45L/d")
        item["prdctSno"] = str(sequence)
        items.append(item)
    selects = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        nonlocal selects
        if statement.lstrip().upper().startswith("SELECT"):
            selects += 1

    event.listen(session.bind, "before_cursor_execute", count_selects)
    try:
        result = ingest_track_b_page(session, _page(items))
    finally:
        event.remove(session.bind, "before_cursor_execute", count_selects)

    assert result.inserted == 100
    assert selects <= 2


def test_latest_change_without_source_price_uses_latest_calculation_not_older_price(
    session: Session,
) -> None:
    ingest_track_b_page(session, _page([_item(change="00", price="80")]))
    ingest_track_b_page(session, _page([_item(change="01", price=None)]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.status == "success"
    assert len(result.candidates) == 1
    assert result.candidates[0].price == Decimal("90")
    assert result.candidates[0].unit_price_basis.value == "calculated_unit_price"


def test_numeric_change_order_collision_is_explicit(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(change="00")]))
    with pytest.raises(TrackBIdentityConflictError):
        ingest_track_b_page(session, _page([_item(change="0")]))


def test_missing_db_is_unavailable_not_zero_results(monkeypatch) -> None:
    from purchase_price import db

    engine = create_engine("sqlite+pysqlite:///:memory:")
    monkeypatch.setattr(db, "SessionLocal", lambda: Session(engine))
    result = lookup_track_b_quote(_query(), quote_unit_price=Decimal("100"))
    assert result.status == "unavailable"
    assert result.evidence_status == PriceEvidenceStatus.UNAVAILABLE
    engine.dispose()


def test_empty_db_is_not_reported_as_successful_zero_match(session: Session) -> None:
    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))
    assert result.status == "not_ingested"


def test_unverified_model_qualifier_does_not_become_same_model_price(session: Session) -> None:
    ingest_track_b_page(
        session, _page([_item(title="제습기, 나우이엘, (임의접두어)MA-045DT, 45L/d")])
    )
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))
    assert result.status == "success_0"


def test_verified_origin_qualifier_remains_eligible(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(title="제습기, 나우이엘, (VN)MA-045DT, 45L/d")]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))
    assert len(result.candidates) == 1
    assert result.candidates[0].delta_percent == Decimal("11.1")


def test_live_validation_selects_searchable_current_row_not_superseded_row(
    session: Session,
) -> None:
    ingest_track_b_page(
        session, _page([_item(change="00", title="제습기, 나우이엘, OLD-MODEL, 45L/d")])
    )
    ingest_track_b_page(
        session, _page([_item(change="01", title="제습기, 나우이엘, NEW-MODEL, 45L/d")])
    )
    session.commit()

    sample, _, comparison = _find_comparison_case(session)
    assert sample.model_name == "NEW-MODEL"
    assert comparison.candidates


def test_verified_ft10_order_code_alias_is_retrieved_as_direct_b(session: Session) -> None:
    ingest_track_b_page(
        session,
        _page(
            [
                _item(
                    price="18900000",
                    title="전기수술기, Covidien, (US)VLFT10GEN, 범용",
                ),
                {
                    **_item(
                        change="01",
                        price="33250",
                        title="방독면누출시험기, 3M, FT-10, 호흡보호구 fit test 기기",
                    ),
                    "prdctSno": "2",
                },
            ]
        ),
    )
    session.commit()

    result = compare_track_b_quote(
        session,
        ProductQuery(
            product_name="전기수술기(소작기)",
            manufacturer="Medtronic",
            model_name="FT10",
            specification="FT10",
        ),
        quote_unit_price=None,
    )

    assert result.status == "success"
    assert len(result.candidates) == 1
    assert result.candidates[0].price == Decimal("18900000")
    assert result.candidates[0].match_grade.value == "B"
    assert "verified_alias_with_verified_origin" in result.candidates[0].match_note
    assert "Covidien" in result.candidates[0].product_title



def test_unit_unknown_caps_direct_match_at_b(session: Session) -> None:
    item = _item()
    item.pop("prdctUnit", None)
    ingest_track_b_page(session, _page([item]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))

    assert result.evidence_status == PriceEvidenceStatus.FOUND
    assert len(result.candidates) == 1
    assert result.candidates[0].match_grade == MatchGrade.B
    assert "unit_unknown_caps_grade_at_b" in result.candidates[0].match_note


def test_comparison_exposes_search_keys_used_for_zero_decision(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(title="제습기, 나우이엘, OTHER-MODEL, 45L/d")]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=None)

    assert result.evidence_status == PriceEvidenceStatus.ZERO
    assert "모델: MA-045DT" in result.search_keys
    assert "품목: 제습기" in result.search_keys


def test_change_order_that_cancels_the_line_removes_it_from_direct_trades(session: Session) -> None:
    # Real case 2026-10-01: 00 ordered 1 unit, 01 changed it by -1 -> prdctQty 0, prdctAmt 0,
    # while prdctUprc still carries the unit price.
    ingest_track_b_page(session, _page([_item(change="00", price="90")]))
    cancelled = _item(change="01", price="90")
    cancelled["prdctQty"] = "0"
    cancelled["prdctAmt"] = "0"
    ingest_track_b_page(session, _page([cancelled]))
    session.commit()

    result = compare_track_b_quote(session, _query(), quote_unit_price=None)
    batch = compare_track_b_models_batch(session, (_query(),))

    assert result.candidates == ()
    assert batch[0].candidates == ()


def test_workspace_lookup_reads_beyond_the_old_50_row_default() -> None:
    from pathlib import Path as _Path

    from purchase_price.services import track_b_serving_snapshot as snapshot

    assert snapshot.WORKSPACE_LOOKUP_LIMIT == 5_000
    source = _Path("src/purchase_price/services/track_b_serving_snapshot.py").read_text(encoding="utf-8")
    assert "limit=WORKSPACE_LOOKUP_LIMIT" in source
    dashboard = _Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    assert '건 기준 (더 오래된 거래 있음)' in dashboard


def test_lookup_limit_covers_models_with_over_a_thousand_trades() -> None:
    from purchase_price.services import track_b_db_quote_comparison as comparison

    # NT-381.B had 1,108 trades after the 2021-2025 history; 500 dropped the oldest 600.
    assert comparison.MAX_LOOKUP_LIMIT >= 5_000
    with pytest.raises(ValueError):
        comparison.compare_track_b_quote(None, ProductQuery(model_name="X"), quote_unit_price=None, limit=5_001)


def test_lookup_reads_conditions_without_one_select_per_row(session: Session) -> None:
    """UX v1.1 P2b: deferred condition columns used to cost 4 lazy SELECTs per row."""

    items = []
    for sequence in range(1, 31):
        item = _item()
        item["prdctSno"] = str(sequence)
        items.append(item)
    ingest_track_b_page(session, _page(items))
    session.commit()
    session.expunge_all()

    selects = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        nonlocal selects
        if statement.lstrip().upper().startswith("SELECT"):
            selects += 1

    event.listen(session.bind, "before_cursor_execute", count_selects)
    try:
        result = compare_track_b_quote(session, _query(), quote_unit_price=None, limit=500)
    finally:
        event.remove(session.bind, "before_cursor_execute", count_selects)

    assert len(result.candidates) == 30
    assert selects <= 2


def _reference_lookup_selects(session: Session, rows: int) -> tuple[int, int]:
    items = []
    for sequence in range(1, rows + 1):
        item = _item(title=f"제습기, 나우이엘, MA-045DTX{sequence:03d}, 45L/d")
        item["prdctSno"] = str(sequence)
        items.append(item)
    ingest_track_b_page(session, _page(items))
    session.commit()
    session.expire_all()
    selects = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        nonlocal selects
        if statement.lstrip().upper().startswith("SELECT"):
            selects += 1

    event.listen(session.bind, "before_cursor_execute", count_selects)
    try:
        result = compare_track_b_quote(session, _query(), quote_unit_price=Decimal("100"))
    finally:
        event.remove(session.bind, "before_cursor_execute", count_selects)
    assert result.status == "success_0"
    return selects, len(result.reference_candidates)


def test_reference_lookup_reads_conditions_without_one_select_per_row() -> None:
    counts = []
    for rows in (1, 25):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as fresh:
            selects, references = _reference_lookup_selects(fresh, rows)
            assert references == rows
            counts.append(selects)

    # Review D-01: 25 references used to add 100 lazy SELECTs (4 condition columns per row).
    assert counts[1] == counts[0]


def test_batch_reads_model_chunks_in_parallel_on_an_index_file(tmp_path) -> None:
    """Same-품목 speed: an index file is read in model-key chunks at once, with the same result."""

    import threading

    from purchase_price.services import track_b_db_quote_comparison as module

    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'index.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    items, queries = [], []
    for sequence in range(1, 21):
        model = f"MA-{sequence:03d}DT"
        for change, price in (("00", "80"), ("01", "90")):  # only the newest change order counts
            item = _item(change=change, price=price, title=f"제습기, 나우이엘, {model}, 45L/d")
            item["prdctSno"] = str(sequence)
            items.append(item)
        queries.append(
            ProductQuery(product_name="제습기", manufacturer="나우이엘", model_name=model, specification="45L/d")
        )
    with Session(engine) as session:
        ingest_track_b_page(session, _page(items))
        session.commit()

    threads: set[str] = set()
    second_worker = threading.Event()

    def note_thread(*_args) -> None:
        name = threading.current_thread().name
        threads.add(name)
        if sum(n.startswith("track-b-batch") for n in threads) >= 2:
            second_worker.set()
        elif name.startswith("track-b-batch"):
            # 첫 묶음을 잡아 둬야 다음 묶음이 새 스레드에서 시작한다(작은 DB 라 금방 끝나면 스레드 하나가 전부 처리함)
            second_worker.wait(timeout=5)

    event.listen(engine, "before_cursor_execute", note_thread)
    with Session(engine) as session:
        parallel = compare_track_b_models_batch(session, tuple(queries))
    event.remove(engine, "before_cursor_execute", note_thread)

    original = module.BATCH_PARALLEL_MIN_KEYS
    module.BATCH_PARALLEL_MIN_KEYS = 10**9
    try:
        with Session(engine) as session:
            serial = compare_track_b_models_batch(session, tuple(queries))
    finally:
        module.BATCH_PARALLEL_MIN_KEYS = original
    engine.dispose()

    assert sum(name.startswith("track-b-batch") for name in threads) >= 2
    assert parallel == serial
    assert [len(result.candidates) for result in parallel] == [1] * 20
    assert {result.candidates[0].price for result in parallel} == {Decimal("90")}


def _shared_model_items() -> list[dict[str, str]]:
    # G5: 두 회사의 다른 품목이 같은 모델명을 쓴다(실제 나라장터 사례). 표시 없는 G5 는 전부터 세던 거래.
    titles = [
        "아네로이드식혈압계, Heine, (DE)G5, 팔뚝형",
        "인공호흡기, Hamilton medical AG, (CH)G5",
        "진공증착기, 지에스이엠, G5",
    ]
    return [{**_item(title=title), "cntrctDlvrReqNo": f"REQ-G5-{n}"} for n, title in enumerate(titles)]


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        ("인공호흡기", {"Hamilton medical AG"}),  # 물어본 품목만
        ("중환자용 호흡기", {"지에스이엠"}),  # 어느 쪽인지 모르면 새로 풀린 표시는 넣지 않는다
        ("진공증착기", {"지에스이엠"}),
        ("", {"지에스이엠"}),
    ],
)
def test_shared_model_name_does_not_mix_products_of_other_origins(
    session: Session, asked: str, expected: set[str]
) -> None:
    ingest_track_b_page(session, _page(_shared_model_items()))
    session.commit()
    query = ProductQuery(product_name=asked, model_name="G5")

    single = compare_track_b_quote(session, query, quote_unit_price=None)
    (batch,) = compare_track_b_models_batch(session, (query,))

    assert {candidate.manufacturer for candidate in single.candidates} == expected
    assert {candidate.manufacturer for candidate in batch.candidates} == expected


def test_weak_model_name_needs_the_asked_product_to_count_a_foreign_origin(session: Session) -> None:
    # 실제 사례: 인공신장기 SQ-2 를 물었는데 HFK 체온계 SQ-2 의 가격이 나오면 안 된다.
    ingest_track_b_page(session, _page([_item(title="전자체온계, HFK, (JP)SQ-2, 겨드랑이용")]))
    session.commit()

    counts = {
        asked: len(
            compare_track_b_quote(
                session, ProductQuery(product_name=asked, model_name="SQ-2"), quote_unit_price=None
            ).candidates
        )
        for asked in ("전자체온계", "인공신장기", "")
    }
    assert counts == {"전자체온계": 1, "인공신장기": 0, "": 0}


def test_one_maker_with_two_products_under_one_model_name_is_not_mixed(session: Session) -> None:
    # 실제 사례: Heine BETA 200 은 검안경이면서 이경이다. 전부터 세던 같은 제조사 거래(CN)는 그대로 둔다.
    titles = ["검안경, Heine, (DE)BETA 200", "이경, Heine, (DE)BETA 200", "검안기부품, Heine, (CN)BETA 200", "선반, 다른회사, BETA 200"]
    items = [{**_item(title=title), "cntrctDlvrReqNo": f"REQ-H-{n}"} for n, title in enumerate(titles)]
    ingest_track_b_page(session, _page(items))
    session.commit()

    def titles_for(asked: str) -> set[str]:
        query = ProductQuery(product_name=asked, model_name="BETA 200")
        return {c.product_title for c in compare_track_b_quote(session, query, quote_unit_price=None).candidates}

    assert titles_for("검안경") == {titles[0], titles[2]}
    assert titles_for("진료기구") == {titles[2], titles[3]}


def test_one_product_with_a_foreign_origin_counts_whatever_the_quote_calls_it(session: Session) -> None:
    ingest_track_b_page(session, _page([_item(title="저출력심장충격기, Nihon kohden, (JP)EMS-1052, 2~270J")]))
    session.commit()

    for asked in ("저출력심장충격기", "제세동기", ""):
        query = ProductQuery(product_name=asked, model_name="EMS-1052")
        assert len(compare_track_b_quote(session, query, quote_unit_price=None).candidates) == 1


@pytest.mark.parametrize("product, expected", [
    ("환자감시장치", {"메디아나", "메디아나 SET", "메디아나 다른 품목"}),
    ("없는 품목", {"메디아나", "메디아나 SET", "메디아나 다른 품목", "ISC", "태블릿"}),
    ("", {"메디아나", "메디아나 SET", "메디아나 다른 품목", "ISC", "태블릿"}),
])
def test_m40_product_class_filters_single_batch_and_live_codes(session, product, expected):
    from purchase_price.services.track_b_live_gap_fill import indexed_detail_codes

    entries = [
        ("메디아나", "환자감시장치, 메디아나, M40", "대", "4218190101"),
        ("메디아나 SET", "환자감시장치, 메디아나, M40", "SET", "4218190102"),
        ("메디아나 다른 품목", "의료용감시장치, 메디아나, M40", "대", "4218190103"),
        ("ISC", "가스분석기, ISC, M40", "대", "4111310101"),
        ("태블릿", "태블릿컴퓨터, 태블릿회사, M40", "대", "4321150901"),
    ]
    for i, (name, title, unit, code) in enumerate(entries):
        item = _item(title=title, price="79893000" if name == "ISC" else "4400000")
        item.update(cntrctDlvrReqNo=str(i), prdctUnit=unit, dtilPrdctClsfcNo=code)
        page = _page([item])
        page.payload["request"]["detail_code"] = code
        ingest_track_b_page(session, page)
    session.commit()
    query = ProductQuery(product_name=product, model_name="M40")
    single = compare_track_b_quote(session, query, quote_unit_price=None)
    batch = compare_track_b_models_batch(session, (query,))[0]
    expected_ids = {f"delivery:{i}|change:00|line:1" for i, (name, *_rest) in enumerate(entries) if name in expected}
    assert {c.source_record_id for c in single.candidates} == expected_ids
    assert {c.source_record_id for c in batch.candidates} == expected_ids
    codes = sorted(code for name, _title, _unit, code in entries if name in expected)
    assert indexed_detail_codes(session, query, limit=10) == tuple(codes)
    assert indexed_detail_codes(session, query, limit=2) == tuple(codes[:2])


@pytest.mark.parametrize(("left", "right", "same"), [
    ("대경", "대경메디피아", True), ("Laerdal medical", "Laerdal AS", True),
    ("AB medical", "AB AS", False), ("", "", False), (None, "ISC", False),
    ("메디아나", "ISC", False),
])
def test_product_class_manufacturer_names(left, right, same):
    from purchase_price.services.track_b_db_quote_comparison import _same_manufacturer
    assert _same_manufacturer(left, right) is same


def test_asked_manufacturer_is_kept_when_only_another_maker_has_the_asked_class(session: Session) -> None:
    for i, title in enumerate(("환자감시장치, 다른회사, M40", "의료용감시장치, 메디아나, M40")):
        item = _item(title=title, price="4400000")
        item["cntrctDlvrReqNo"] = str(i)
        ingest_track_b_page(session, _page([item]))
    session.commit()
    query = ProductQuery(product_name="환자감시장치", manufacturer="메디아나", model_name="M40")
    found = compare_track_b_quote(session, query, quote_unit_price=None)
    assert "delivery:1|change:00|line:1" in {c.source_record_id for c in found.candidates}
