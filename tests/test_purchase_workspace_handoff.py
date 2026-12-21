from decimal import Decimal
from pathlib import Path

from purchase_price.services.purchase_workspace_handoff import (
    build_purchase_workspace_handoff,
    parse_purchase_workspace_handoff,
)


def test_quote_item_handoff_keeps_identity_and_quote_price_only() -> None:
    handoff = build_purchase_workspace_handoff(
        product_name=" 심장충격기 ",
        manufacturer=" Philips ",
        model_name=" Efficia DFM100 ",
        specification=" 200J ",
        quote_unit_price="12,500,000",
    )

    assert handoff is not None
    assert handoff.product_name == "심장충격기"
    assert handoff.manufacturer == "Philips"
    assert handoff.model_name == "Efficia DFM100"
    assert handoff.specification == "200J"
    assert handoff.quote_unit_price == Decimal("12500000")
    assert handoff.to_session_payload() == {
        "product_name": "심장충격기",
        "manufacturer": "Philips",
        "model_name": "Efficia DFM100",
        "specification": "200J",
        "quote_unit_price": "12500000",
    }


def test_handoff_rejects_price_without_identity() -> None:
    assert build_purchase_workspace_handoff(quote_unit_price="1000") is None


def test_handoff_parser_fail_closes_on_unrelated_payload() -> None:
    assert parse_purchase_workspace_handoff({"file_name": "private.pdf", "total": "1000"}) is None


def test_quote_and_home_pages_share_purchase_workspace_handoff_contract() -> None:
    quote_source = Path("src/purchase_price/ui/quote_market_research.py").read_text(
        encoding="utf-8"
    )
    home_source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")

    assert "가격 조사에서 이 품목 자세히 보기" in quote_source
    assert "PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY" in quote_source
    assert 'st.switch_page("pages/1_대시보드.py")' in quote_source

    assert "PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY" in home_source
    assert "parse_purchase_workspace_handoff" in home_source
    # Opened from 견적서 검토: a strip naming the item and a link back, not a second item table.
    assert 'search_state["origin"] = "quote_review"' in home_source
    assert "_render_quote_review_strip(search_state)" in home_source
    assert 'search_text=(handoff.model_name or handoff.product_name)' in home_source


def test_home_quote_upload_opens_the_quote_review_with_every_item() -> None:
    """2026-12-21 소유자 결정: 견적서는 견적서 검토 한 곳에서 본다. 가격 조사에서 올려도 읽은 뒤 그 화면으로 간다."""
    home_source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    upload_flow = home_source.split("if uploaded is not None:", 1)[1].split("\nif submitted:", 1)[0]

    assert "_store_extraction(uploaded, fresh)" in upload_flow  # 새 상태에 읽어, 실패해도 보던 견적서는 그대로
    assert "if fresh.extraction is not None:" in upload_flow
    assert "and not needs_extraction(uploaded, quote_state):" in upload_flow  # 지금 올린 파일을 읽었을 때만 넘어간다
    assert 'st.switch_page("pages/2_견적_검토.py")' in upload_flow
    assert "_execute_search(" not in upload_flow  # 1번 품목만 따로 검색하지 않는다
    assert "_render_quote_items" not in home_source

def test_quote_batch_page_is_explicitly_summary_not_second_search_engine() -> None:
    quote_source = Path("src/purchase_price/ui/quote_market_research.py").read_text(
        encoding="utf-8"
    )

    assert "each item's full research opens in the 가격 조사" in quote_source
    assert "the same search as a typed model name" in quote_source


def test_home_structured_quote_fields_use_identity_canonicalization() -> None:
    home_source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")

    assert "lookup_key = raw_search or model_name.strip() or product_name.strip()" in home_source
    assert "canonicalize_product_query(base_query, identity)" in home_source
    assert "canonical.query.model_name" in home_source


def test_handoff_remembers_where_it_came_from() -> None:
    device = parse_purchase_workspace_handoff({"model_name": "HeartOn A16-DS", "source": "device"})
    assert device is not None and device.source == "device"
    assert device.to_session_payload()["source"] == "device"
    unknown = parse_purchase_workspace_handoff({"model_name": "M40", "source": "somewhere"})
    assert unknown is not None and unknown.source == "" and "source" not in unknown.to_session_payload()


def test_only_a_real_quote_review_handoff_shows_the_quote_strip() -> None:
    home = Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    device_page = Path("pages/4_의료기기_조회.py").read_text(encoding="utf-8")
    quote = Path("src/purchase_price/ui/quote_market_research.py").read_text(encoding="utf-8")
    assert '"source": "device"' in device_page
    assert '"source": "quote_review"' in quote
    branch = home[home.index('if handoff_source == "device":') :]
    # Device: its own back link; the quote strip only with a loaded quote (file and items).
    assert (
        branch.index('search_state["origin"] = "device"')
        < branch.index("elif isinstance(review_state, QuoteReviewState) and review_state.items:")
        < branch.index('search_state["origin"] = "quote_review"')
    )
    assert '"의료기기 허가·안전에서 연 제품입니다", "pages/4_의료기기_조회.py"' in home


def _price_page_with(session: dict) -> str:
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "Home.py"), default_timeout=60)
    for key, value in session.items():
        app.session_state[key] = value
    app.run()
    assert not app.exception
    return " ".join(str(m.value) for m in app.markdown)


def test_price_page_links_back_to_a_loaded_quote_since_the_menu_has_no_quote_entry() -> None:
    """2026-12-21 소유자 결정: 메뉴는 「가격 조사」 하나. 견적서를 읽어 둔 동안 가격 조사가 그 품목표로 가는 띠를 보인다."""
    from purchase_price.services.quote_extraction import QuoteExtractionResult, QuoteItem
    from purchase_price.ui.quote_review_state import (
        QUOTE_REVIEW_STATE_SESSION_KEY,
        QuoteReviewState,
    )

    items = tuple(QuoteItem(source_sheet="표1", source_row=i, product_name=f"품목{i}", unit_price=1000) for i in range(3))
    state = QuoteReviewState(file_name="견적서A.pdf", extraction=QuoteExtractionResult(items=items, warnings=()))

    assert "보던 견적서" not in _price_page_with({})
    shown = _price_page_with({QUOTE_REVIEW_STATE_SESSION_KEY: state})
    assert "보던 견적서" in shown and "견적서A.pdf" in shown and "3개 품목" in shown


def test_loaded_quote_strip_never_stacks_with_another_back_strip() -> None:
    source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    strips = source.split("\nif isinstance(search_state, dict):", 1)[1].split("    if search_state.get(\"route\")", 1)[0]
    # 견적서 검토·허가 조회에서 연 결과는 그 띠만, 그 밖의 결과에만 보던 견적서 띠
    assert strips.index("_render_quote_review_strip") < strips.index('== "device"') < strips.index("else:")
    assert strips.index("else:") < strips.index("_render_loaded_quote_strip()")
