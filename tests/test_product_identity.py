from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from purchase_price.ui import product_identity as pi


def _fields(**overrides):
    values = {
        "model": "Flow-c",
        "model_state": pi.model_status(identity_status="success", identity_match="model"),
        "mfds_product": "가스 마취기",
        "companies": ["(주)게팅게메디칼코리아"],
        "permit_numbers": ["수허 21-193 호"],
        "permit_type": "허가",
        "permit_state": pi.permit_status(permit="수허 21-193 호", found=True),
        "grade": "3",
        "detail_name": "가스마취기",
        "detail_code": "4227250101",
    }
    values.update(overrides)
    return pi.product_fields(**values)


def test_every_field_has_its_own_label_in_a_fixed_order():
    fields = _fields()
    assert [field.label for field in fields] == [
        "모델명",
        "품목명(식약처)",
        "제조·수입업체",
        "식약처 허가번호",
        "등급",
        "나라장터 세부품명(코드)",
    ]
    by_key = pi.field_map(fields)
    assert by_key["model"].value == "Flow-c" and by_key["model"].main
    assert by_key["mfds_product"].value == "가스 마취기"
    assert by_key["company"].value == "(주)게팅게메디칼코리아"
    assert by_key["grade"].value == "3등급"
    assert by_key["detail_class"].value == "가스마취기 (4227250101)"
    assert (by_key["model"].status, by_key["permit"].status) == ("식약처 확인", "확인됨")


def test_missing_values_keep_their_cell_and_say_not_checked():
    fields = pi.product_fields(model="ZZ-1")
    assert len(fields) == 6
    html = pi.identity_html(fields, include_css=False)
    assert html.count('class="pi-cell') == 6
    assert html.count("확인 전") >= 4  # model status, 품목명, 업체, 허가번호, 등급
    assert "—" in html  # 세부품명 without trades


def test_search_text_only_when_it_differs_from_the_model():
    assert "search" not in pi.field_map(_fields(search_text="flow-c"))
    fields = _fields(search_text="마취기 flow")
    assert pi.field_map(fields)["search"].value == "마취기 flow"
    # Still two rows of four: 세부품명 gives up its second column to 검색어.
    assert sum(field.span for field in fields) == 8


def test_several_companies_and_permits_show_the_first_and_a_count():
    fields = pi.field_map(
        _fields(companies=["A", "B", "B", "C"], permit_numbers=["제인 1 호", "제인 2 호"], permit_type="인증")
    )
    assert fields["company"].value == "A 외 2곳"
    assert fields["permit"].value == "제인 1 호 외 1건"
    assert fields["permit"].label == "식약처 인증번호"


def test_procurement_maker_fills_in_when_no_mfds_company():
    fields = pi.field_map(_fields(companies=[], procurement_maker="Philips"))
    assert fields["company"].value == "Philips"
    assert fields["company"].note == "나라장터 거래에 적힌 제조사"


def test_status_words():
    assert pi.model_status(direct_count=3) == ("나라장터 거래 확인", "ok")
    assert pi.model_status(identity_status="success", identity_match="model", ambiguous=True)[0] == "허가 여러 건"
    assert pi.model_status(identity_status="success_0")[0] == "식약처 목록에 없음"
    assert pi.model_status()[0] == "확인 전"
    assert pi.permit_status(permit="x", status_label="국내 정상") == ("판매 가능", "ok")
    assert pi.permit_status(permit="x", status_label="취소·취하(품목)")[0] == "취소됨"
    assert pi.permit_status(permit="") == ("확인 전", "muted")


def test_html_escapes_and_keeps_the_hidden_heading():
    html = pi.identity_html(_fields(model="A <b>"), marker_heading="DFM100 거래가격", include_css=False)
    assert '<div class="pi-sr"><h2>DFM100 거래가격</h2></div>' in html
    assert "A &lt;b&gt;" in html
    assert "pc-pill" in html


@dataclass
class _Candidate:
    detail_code: str
    product_title: str


def test_detail_class_comes_from_the_most_common_code():
    name, code = pi.detail_class_of(
        [
            _Candidate("4227250101", "가스마취기, 드래거, Fabius"),
            _Candidate("4227250101", "가스마취기, 드래거, Fabius plus"),
            _Candidate("4211999999", "마취기부품, 드래거, 센서"),
        ]
    )
    assert (name, code) == ("가스마취기", "4227250101")
    assert pi.detail_class_of([]) == ("", "")


@dataclass
class _Item:
    product_name: str = "환자감시장치"
    model_name: str = "M40"
    manufacturer: str = ""
    specification: str = ""
    quantity: Decimal | None = Decimal("2")
    unit: str = "대"
    unit_price: Decimal | None = Decimal("6500000")


def test_quote_fields_show_what_the_file_says_and_what_it_left_out():
    fields = pi.field_map(pi.quote_fields(_Item()))
    assert fields["model"].value == "M40"
    assert fields["product"].value == "환자감시장치"
    assert fields["quantity"].value == "2 대" and fields["quantity"].note == ""
    assert fields["price"].value == "6,500,000원"
    assert fields["maker"].value == "" and fields["maker"].empty_text == "견적서에 없음"
    assert pi.field_map(pi.quote_fields(_Item(unit="")))["quantity"].note == "단위 없음"
    assert len(pi.quote_fields(_Item())) == 6  # three rows of two in the narrow card


@dataclass
class _Record:
    model_name: str
    product_name: str = "환자감시장치"
    permit_number: str = "제인 20-5001 호"
    registered_company: str = "(주)메디아나"
    grade: str = "2"


@dataclass
class _Identity:
    status: str
    match_type: str | None
    records: tuple


@dataclass
class _Trade:
    detail_code: str = "4227160701"
    product_title: str = "환자감시장치, 메디아나, M40"
    manufacturer: str = "메디아나"


def test_matched_fields_use_a_model_level_identity_and_the_trades():
    fields = pi.field_map(
        pi.matched_product_fields(
            identity=_Identity("success", "model", (_Record("M40"),)),
            candidates=[_Trade(), _Trade()],
            fallback_model="m40",
            status_labels={"제인20-5001호": "국내 정상"},
        )
    )
    assert fields["model"].value == "M40" and fields["model"].status == "식약처 확인"
    assert fields["company"].value == "(주)메디아나"
    assert fields["permit"].label == "식약처 인증번호" and fields["permit"].status == "판매 가능"
    assert fields["grade"].value == "2등급"
    assert fields["detail_class"].value == "환자감시장치 (4227160701)"
    assert fields["detail_class"].note == "같은 제품 거래 2건 기준"


def _two_makers():
    return (
        _Record("M40"),
        _Record("M40", permit_number="제허 11-100 호", registered_company="비스툴 실리콘", product_name="수술용 전극", grade="3"),
    )


def test_a_bare_model_shared_by_two_makers_keeps_the_quote_makers_permit():
    fields = pi.field_map(
        pi.matched_product_fields(
            identity=_Identity("success", "model", _two_makers()),
            candidates=[_Trade()],
            fallback_model="M40",
            prefer_makers=("메디아나",),
        )
    )

    assert fields["company"].value == "(주)메디아나"
    assert fields["permit"].value == "제인 20-5001 호"
    assert fields["grade"].value == "2등급"
    assert fields["model"].status == "식약처 확인"
    assert "업체와 같은 허가만" in fields["permit"].note


def test_trade_maker_picks_the_permit_when_the_quote_names_no_maker():
    fields = pi.field_map(
        pi.matched_product_fields(
            identity=_Identity("success", "model", _two_makers()),
            candidates=[_Trade(), _Trade()],
            fallback_model="M40",
        )
    )

    assert fields["permit"].value == "제인 20-5001 호"
    assert "비스툴" not in fields["company"].value


def test_an_unresolved_shared_model_says_check_needed_and_merges_nothing():
    fields = pi.field_map(
        pi.matched_product_fields(
            identity=_Identity("success", "model", _two_makers()),
            candidates=[],
            fallback_model="M40",
            prefer_makers=("제3의 회사",),
        )
    )

    assert fields["model"].status == "허가 여러 건"
    assert fields["permit"].value == "같은 모델명 허가 2건 — 확인 필요"
    assert "제인 20-5001 호" in fields["permit"].note and "제허 11-100 호" in fields["permit"].note
    assert fields["company"].value == "업체 2곳 — 확인 필요"
    assert fields["mfds_product"].value == "" and fields["grade"].value == ""
    assert "외 1곳" not in fields["company"].value and "외 1건" not in fields["permit"].value


def test_company_names_match_without_the_company_form_or_spacing():
    assert pi._maker_matches("(주)메디아나", ["메디아나"])
    assert pi._maker_matches("메디아나 주식회사", ["(주) 메디아나"])
    assert not pi._maker_matches("비스툴 실리콘", ["메디아나"])
    assert not pi._maker_matches("", ["메디아나"])


def test_matched_fields_ignore_a_product_level_hit():
    fields = pi.field_map(
        pi.matched_product_fields(
            identity=_Identity("success", "product", (_Record("다른모델"),)), fallback_model="ZZ-9"
        )
    )
    assert fields["model"].value == "ZZ-9" and fields["model"].status == "확인 전"
    assert fields["company"].value == "" and fields["permit"].value == ""


def test_result_header_uses_the_grid_and_keeps_the_smoke_heading():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    # 2026-11: one row per official name, each a search link with its own price or count.
    assert "product_identity_ui.titled_rows_html(" in source
    assert 'marker_heading=f"{search_text or heading} 거래가격"' in source
    # The 같은 품목 시장 follows the result's 거래 기간.
    assert "category_market_service.within_period(" in source


def test_pair_puts_quote_values_next_to_the_matched_product():
    html = pi.pair_html(pi.quote_fields(_Item()), _fields(), include_css=False)
    assert html.index("견적서에 적힌 값") < html.index("확인된 제품")
    assert "6,500,000원" in html and "Flow-c" in html


def test_official_rows_link_names_and_escape_values() -> None:
    from purchase_price.ui import product_identity as pi

    html = pi.official_rows_html(
        [
            pi.OfficialRow("model", "모델명", "Efficia DFM100", main=True, line="<b>10,340,000원</b>"),
            pi.OfficialRow("mfds_product", "식약처 품목명", "저출력 <심장> 충격기", href="https://app/?q=a&b=1"),
            pi.OfficialRow("permit", "식약처 허가번호", "", empty_text="확인 전"),
        ],
        marker_heading="DFM100 거래가격",
    )

    assert 'href="https://app/?q=a&amp;b=1" target="_blank"' in html
    assert "저출력 &lt;심장&gt; 충격기 ›" in html
    assert "<b>10,340,000원</b>" in html  # the line is caller-built HTML
    assert "pi-row-main" in html and "확인 전" in html and "<h2>DFM100 거래가격</h2>" in html


def test_titled_rows_show_one_title_line_and_fold_the_official_names() -> None:
    rows = [
        pi.OfficialRow("model", "모델명", "M40 <b>", main=True),
        pi.OfficialRow("detail_class", "세부품명", "환자감시장치 (4218190401)"),
        pi.OfficialRow("company", "업체", "가업체"),
    ]
    closed = pi.titled_rows_html(rows, marker_heading="M40 거래가격")
    assert '<div class="pi-title">M40 &lt;b&gt;</div><div class="pi-product">환자감시장치</div>' in closed  # 품명번호는 제목에서 뺀다
    assert "<span>가업체</span>" in closed and "M40 거래가격" in closed
    assert '<details class="pi-fold"><summary>' in closed and "(4218190401)" in closed.split("<details", 1)[1]


def test_titled_rows_keep_an_unchecked_permit_and_the_alias_note_outside_the_fold() -> None:
    rows = [
        pi.OfficialRow("model", "모델명", "ABC-1", status="나라장터 거래 확인", tone=pi.TONE_OK, main=True),
        pi.OfficialRow("permit", "식약처 허가번호", "", empty_text=pi.NOT_CHECKED, line="3등급 · 허가 메모 · 심평원 신고 3곳", title_line="3등급 · 허가 메모"),
    ]
    head, fold = pi.titled_rows_html(rows, note="검색어를 정식 이름으로 찾았습니다").split("<details", 1)
    assert "이름을 누르면" in fold and "이름을 누르면" not in head
    assert f"식약처 허가번호 {pi.NOT_CHECKED}" in head and "심평원 신고 3곳" not in head
    assert "심평원 신고 3곳" in fold and "3등급 · 허가 메모" in head
    assert "검색어를 정식 이름으로 찾았습니다" in head


def test_safety_details_escape_records_limit_newest_twenty_and_keep_red_warning_closed() -> None:
    from types import SimpleNamespace

    records = [SimpleNamespace(model_name=f"<모델 {i}>", product_name="제품 & 이름", reason='회수 <script>',
                               report_submit_date=f"2026-12-{i:02d}",
                               manufacturer_name="제조원" if i == 23 else None) for i in range(1, 24)]
    kwargs = dict(value="회수·판매중지", message="일치 회수 <확인> & 주의", records=records,
                  recall_url="https://example.test/?a=1&b=2")
    amber = pi.safety_details_html(status="AMBER", **kwargs)
    assert "<summary>관련 안전정보 23건</summary>" in amber
    assert amber.count("<tr>") == 21 and "받은 기록 23건 중 최근 20건" in amber
    assert "&lt;모델 23&gt;" in amber and "&lt;모델 3&gt;" not in amber
    assert amber.index("&lt;모델 23&gt;") < amber.index("&lt;모델 22&gt;")
    assert "제품 &amp; 이름" in amber and "회수 &lt;script&gt;" in amber and "<script>" not in amber
    assert '<td>—</td>' in amber and "2026-12-23" in amber
    assert 'target="_blank" rel="noopener noreferrer"' in amber and "a=1&amp;b=2" in amber
    assert "회수 기록에는 허가번호가 없어 살 제품이 해당하는지는 식약처 원문에서 확인하세요" in amber
    assert "<th>회수 구분</th>" not in amber and "회수 사유는 받은 자료에 없습니다" not in amber  # 모두 빈 칸은 뺀다
    for record in records:
        record.reason = None
    no_reason = pi.safety_details_html(status="AMBER", **kwargs)
    assert "<th>사유</th>" not in no_reason and "회수 사유는 받은 자료에 없습니다" in no_reason
    red = pi.safety_details_html(status="RED", **kwargs)
    summary = red.split("<summary>", 1)[1].split("</summary>", 1)[0]
    assert summary == "회수·판매중지 · 일치 회수 &lt;확인&gt; &amp; 주의"
    assert "pi-danger" in red and " open" not in red
    assert pi.safety_details_html(status="CHECK_FAILED", **kwargs) == ""
    assert "관련 안전정보 있음" in pi.safety_details_html(status="AMBER", **{**kwargs, "records": None})


def test_title_falls_back_to_product_and_statuses_share_one_line() -> None:
    rows = [pi.OfficialRow("mfds_product", "품목명", "품목 <이름>"),
            pi.OfficialRow("permit", "허가번호", "허가 1", status="허가 확인")]
    html = pi.titled_rows_html(rows, safety_html="<details>안전</details>")
    assert '<div class="pi-title">품목 &lt;이름&gt;</div>' in html
    assert '<div class="pi-product">' not in html
    assert '<div class="pi-status"><span class="pc-pill' in html
    assert '허가 확인</span><details>안전</details></div>' in html
