from datetime import date
from decimal import Decimal

from purchase_price.domain import ComparisonScope, EvidenceType, MatchGrade, SourceType
from purchase_price.schemas import CollectedPrice
from purchase_price.services.g2b_unmapped_discovery import (
    G2BDiscoveryCandidate,
    G2BUnmappedDiscoveryResult,
)
from purchase_price.ui.widgets import (
    build_observation_groups,
    discovery_candidate_rows,
    evidence_rows,
)


def _evidence(source: str, vat: str, price: str) -> CollectedPrice:
    return CollectedPrice(
        manufacturer="Maker",
        product_name="Printer",
        model_name="M-1",
        specification="A3",
        price=Decimal(price),
        evidence_type=EvidenceType.PUBLIC_SALE_PRICE,
        source_type=SourceType.MANUFACTURER,
        source_name=source,
        source_url="https://example.com",
        collected_at=date(2026, 9, 1),
        quantity=Decimal("1"),
        unit="대",
        vat_status=vat,
        match_grade=MatchGrade.A,
        comparison_scope=ComparisonScope.OBSERVED_ONLY,
    )


def test_observation_groups_do_not_merge_source_or_vat_scope() -> None:
    groups = build_observation_groups(
        [
            _evidence("source-a", "포함", "100"),
            _evidence("source-a", "포함", "110"),
            _evidence("source-a", "별도", "90"),
            _evidence("source-b", "포함", "120"),
        ]
    )
    assert [(group.source_name, group.vat_status, group.count) for group in groups] == [
        ("source-a", "별도", 1),
        ("source-a", "포함", 2),
        ("source-b", "포함", 1),
    ]


def test_discovery_candidate_amount_is_explicitly_unverified() -> None:
    candidate = G2BDiscoveryCandidate(
        title="Printer M-1",
        classification_name="프린터",
        classification_code="123",
        price=Decimal("100"),
        source_record_id="g-1",
        transaction_date=date(2026, 8, 1),
    )
    discovery = G2BUnmappedDiscoveryResult(
        status="success",
        terms=("M-1",),
        candidates=(candidate,),
        request_count=1,
        records_seen=1,
    )
    rows = discovery_candidate_rows(discovery)
    assert rows[0]["표기 금액 (미검증)"] == "100원"
    assert "등급" not in rows[0]
    assert "단가" not in rows[0]


def test_evidence_price_is_comma_formatted() -> None:
    rows = evidence_rows([_evidence("source-a", "포함", "2981000")])

    assert rows[0]["단가"] == "2,981,000원"


# ── C안 PR 2a 공통 부품: 답 칸 · 순위 막대 · 확인할 점 띠 · 순서 띠 ──


def test_board_html_escapes_text_and_keeps_safe_body() -> None:
    from purchase_price.ui.theme import BoardCell, board_html

    html = board_html([BoardCell("<q>", "<b>큰</b>", "작은&", body_html="<ul>ok</ul>", note="<i>")])
    assert "&lt;q&gt;" in html and "&lt;b&gt;큰&lt;/b&gt;" in html and "작은&amp;" in html and "&lt;i&gt;" in html
    assert "<ul>ok</ul>" in html
    assert 'class="pc-board"' in html


def test_rank_html_marks_the_highlighted_row_and_clamps_the_width() -> None:
    from purchase_price.ui.theme import RankRow, rank_html

    html = rank_html(
        [
            RankRow("<가>", 250, "1건", highlight=True),
            RankRow("나", -5, "2건", delta="−3%", delta_down=True),
            RankRow("다", float("nan"), "3건"),
        ]
    )
    assert "&lt;가&gt;" in html
    assert html.count('class="pc-me"') == 1
    assert "width:100.0%" in html and "width:0.0%" in html
    assert "250" not in html and "-5" not in html
    assert 'class="pc-down"' in html


def test_checks_html_escapes_and_is_empty_without_items() -> None:
    from purchase_price.ui.theme import checks_html

    html = checks_html([("warn", "<script>"), ("info", "참고")])
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "pc-warn" in html and "pc-info" in html
    assert checks_html([]) == ""


def test_flow_html_lists_the_steps_with_a_tone_and_is_empty_without_steps() -> None:
    from purchase_price.ui.theme import FlowStep, flow_html

    html = flow_html([FlowStep("넣기", "<x>", "ok"), FlowStep("가격 판정", "확인 필요", "warn"), FlowStep("근거", "")])
    assert "&lt;x&gt;" in html
    assert html.count("<li") == 3
    assert '<li class="pc-ok">' in html and '<li class="pc-warn">' in html
    assert flow_html([]) == "" and "sticky" not in html
