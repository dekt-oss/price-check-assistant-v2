"""고시 파서 시험. 원문은 tests/fixtures/medtech/ (시제품 변환 결과), 정답은 expected.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from purchase_price.scripts import build_medtech_notices as build
from purchase_price.services.medtech import NoticeParseError

FIXTURES = Path(__file__).parent / "fixtures" / "medtech"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
INNO = (FIXTURES / "innovative_tech.txt").read_text(encoding="utf-8")
DEFER = (FIXTURES / "deferred.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def items():
    inno, inno_notes = build.parse_notice_with_notes(INNO, track="innovative_tech")
    defer, defer_notes = build.parse_notice_with_notes(DEFER, track="deferred")
    return {i.tech_id: i for i in (*inno, *defer)}, [*inno_notes, *defer_notes]


def _permit_key(permit: str) -> str:
    return permit.replace(" ", "").removesuffix("호")


# ---------------------------------------------------------------- AC1


def test_fixture_items_match_expected(items):
    parsed, _ = items
    expected = {row["tech_id"]: row for row in EXPECTED["items"]}
    assert len([i for i in parsed.values() if i.track == "innovative_tech"]) == 43
    assert len([i for i in parsed.values() if i.track == "deferred"]) == 51
    assert set(parsed) == set(expected)
    for tech_id, item in parsed.items():
        want = expected[tech_id]
        assert item.start.isoformat() == want["start"], tech_id
        assert item.end.isoformat() == want["end"], tech_id
        assert len(item.products) == want["products"], tech_id
        assert [_permit_key(p.permit_number) for p in item.products] == want["permits"], tech_id


def test_innovative_items_have_no_products_and_every_field_is_filled(items):
    for item in items[0].values():
        assert item.title and item.purpose and item.target and item.institution
        assert (item.products == ()) == (item.track == "innovative_tech")


def test_permit_numbers_are_written_in_one_form(items):
    permits = [p.permit_number for i in items[0].values() for p in i.products]
    assert len(permits) == 79
    assert all(re.fullmatch(r"(체외 )?(D )?[가-힣]{2} \d{2}-\d+호", p) for p in permits)
    assert "D 제허 25-9호" in permits and "체외 제허 26-91호" in permits
    assert "체외 체신 23-1060호" in permits  # 원문 오타를 고치지 않는다


def test_model_name_is_filled_only_when_it_is_certain(items):
    products = [p for i in items[0].values() for p in i.products]
    assert len(products) == 79

    def model_of(fragment: str) -> str:
        (found,) = [p for p in products if fragment in p.raw_text]
        return found.model_name

    assert model_of("VN-C-12(") == "VN-C-12"
    assert model_of("ECG Buddy-01") == "ECG Buddy-01"
    assert model_of("EBC-01") == "EBC-01"
    assert model_of("생체신호분석소프트웨어(AITRICS-VC)(제허 22-723호(2022") == "AITRICS-VC"
    assert model_of("451580305") == "451580305"
    assert model_of("Alinity i system") == "Alinity i system"
    # 틀린 값보다 빈 값이 낫다: 외 N건, 모델 여럿, 품목명만, 제품명뿐, 괄호가 남는 경우
    for fragment in ("61-0905(A,B,F)외 5건", "KE001외 2건", "V10 외 1건", "PSCS1외 1건",
                     "MC004V2, MC005", "GT-CRC-1/GT-CRC-2", "SA-85, SG-64",
                     "종양관련유전자검사시약 (체외 제허 26-91호", "체인지튜브(제신",
                     "dBest H.pylori", "Onknee-U(TKR) 외 1건", "JLK-CTP, JLK-CTP",
                     "TSU-1123", "Bluekare-T(블루케어-티)(D제허"):
        assert model_of(fragment) == "", fragment
    for product in products:
        assert not re.search(r"[()/,]|외\s*\d+\s*건", product.model_name)
    assert 0 < sum(bool(p.model_name) for p in products) < 79


def test_product_line_drops_trailing_notes_and_joins_line_breaks(items):
    products = {p.permit_number: p for i in items[0].values() for p in i.products}
    assert products["수허 06-131호"].raw_text == "㈜박스터, 인공신장기 (PRISMAFLEX)(수허 06-131호, 2006.2.7.)"
    assert products["제허 24-281호"].raw_text.endswith("SYM-MAC(제허 24-281호, 2024. 4. 23.)")


# ---------------------------------------------------------------- 함정


def test_wrapped_dates_and_page_marks_are_not_items(items):
    parsed, _ = items
    # defer-40 본문의 줄 머리 「4. 23.)」, 쪽 번호 줄, 머리말의 개정 이력은 항목이 아니다
    assert "defer-40" in parsed and len(parsed) == 94
    assert parsed["defer-58"].number == 58
    assert parsed["defer-58"].start.isoformat() == "2026-04-01"  # 번호가 쪽을 넘어 나뉜 항목


def test_title_follows_korean_name_line_and_reports_differences(items):
    parsed, notes = items
    assert parsed["inno-30"].title == "전산화단층촬영 조영 영상을 활용한 인공지능기반 폐색전증 진단 보조"
    assert any(n.startswith("inno-30:") and "제목 줄" in n for n in notes)
    assert parsed["defer-61"].title.endswith("인공지능 기반 컴퓨터단층촬영 관류영상 정량 분석")
    assert parsed["inno-3"].title == "유전자 발현을 통한 알고리즘 기반의 조기 유방암 환자의 예후검사"
    assert not [n for n in notes if "확신하지 못함" in n]


def test_label_names_vary_and_inline_period_is_read():
    methods = {"사용방법", "검사방법", "시술방법"}
    assert methods <= set(re.findall(r"^라\. (\S+)", DEFER + INNO, re.M))
    inline = re.findall(r"^바\. 평가 유예 기간: .*$", DEFER, re.M)
    assert inline  # 기간이 이름 줄에 같이 있는 항목이 있다


def test_header_notice_no():
    assert build.header_notice_no(DEFER) == "제2026-210호"
    assert build.header_notice_no("[별표]\n1. 삭제 <2019. 9. 19.>") == ""


# ---------------------------------------------------------------- AC2: 멈추는 경우 다섯 가지


def _parse_inno(text):
    return build.parse_notice(text, track="innovative_tech")


def _parse_defer(text):
    return build.parse_notice(text, track="deferred")


def _drop_section(text: str, label: str, next_label: str) -> str:
    pattern = rf"({re.escape(label)}[ ]*\n)(.*?)(^{re.escape(next_label)})"
    return re.sub(pattern, r"\1\3", text, count=1, flags=re.S | re.M)


def test_stops_when_item_number_is_missing():
    broken = re.sub(r"^10\. .*\n", "", INNO, count=1, flags=re.M)
    with pytest.raises(NoticeParseError, match="번호"):
        _parse_inno(broken)


def test_stops_when_item_numbers_are_out_of_order():
    broken = re.sub(r"^11\. ", "@@. ", INNO, count=1, flags=re.M)
    broken = re.sub(r"^12\. ", "11. ", broken, count=1, flags=re.M)
    broken = broken.replace("@@. ", "12. ", 1)
    with pytest.raises(NoticeParseError, match="번호"):
        _parse_inno(broken)


def test_stops_when_period_is_missing_or_reversed():
    period = "○ 2022년 6월 1일부터 2026년 3월 5일까지"
    assert period in DEFER
    with pytest.raises(NoticeParseError, match="시작일과 종료일"):
        _parse_defer(DEFER.replace(period, "○ 2022년 6월 1일부터 까지", 1))
    with pytest.raises(NoticeParseError, match="종료일이 시작일보다 빠름"):
        _parse_defer(DEFER.replace(period, "○ 2026년 3월 5일부터 2022년 6월 1일까지", 1))
    with pytest.raises(NoticeParseError, match="날짜가 잘못됨"):
        _parse_defer(DEFER.replace(period, "○ 2022년 13월 1일부터 2026년 3월 5일까지", 1))


@pytest.mark.parametrize(
    ("label", "next_label"),
    [("나. 사용목적", "다."), ("다. 사용대상", "라."), ("바. 실시기관", "사.")],
)
def test_stops_when_a_required_field_is_empty(label, next_label):
    broken = _drop_section(INNO, label, next_label)
    assert broken != INNO
    with pytest.raises(NoticeParseError, match="비어 있음"):
        _parse_inno(broken)


def test_stops_when_a_label_is_missing():
    with pytest.raises(NoticeParseError, match="칸을 찾지 못함"):
        _parse_inno(INNO.replace("마. 사용기간", "마. 기간", 1))


def test_stops_when_deferred_product_lines_and_numbers_differ():
    with pytest.raises(NoticeParseError, match="허가번호를 0개"):
        _parse_defer(DEFER.replace("(제허 24-530호,", "(허가번호 미기재,", 1))
    two = DEFER.replace("(제허 24-530호,", "(제허 24-530호, 제허 24-531호,", 1)  # 번호 둘이 한 괄호에
    with pytest.raises(NoticeParseError, match="허가번호를 2개"):
        _parse_defer(two)
    no_products = _drop_section(DEFER, "마. 평가 유예 대상 의료기기 목록", "바.")
    with pytest.raises(NoticeParseError, match="제품 줄이 없음"):
        _parse_defer(no_products)


def test_stops_when_the_number_of_an_item_is_missing_and_its_body_runs_on():
    # 맨 끝 항목(51번째)의 번호만 지우면 번호 순서는 그대로라 칸 이름이 두 번 나오는 것으로 잡는다
    last = _parse_defer(DEFER)[-1].number
    broken = re.sub(rf"^{last}\. ", "", DEFER, count=1, flags=re.M)
    with pytest.raises(NoticeParseError, match="칸 이름이 2번"):
        _parse_defer(broken)
    middle = re.sub(r"^20\. ", "", DEFER, count=1, flags=re.M)  # 가운데 번호를 지운 글
    with pytest.raises(NoticeParseError, match="번호"):
        _parse_defer(middle)


def test_stops_when_a_product_permit_is_lost_or_hidden():
    # ○ 이 빠져 다음 제품이 앞 줄에 이어 붙은 경우
    second = re.search(r"^○ [^\n]*\(D\s*제허[^\n]*$", DEFER, flags=re.M)
    assert second
    with pytest.raises(NoticeParseError, match="허가번호를 2개"):
        _parse_defer(DEFER.replace(second.group(0), second.group(0)[2:], 1))
    # 첫 허가 괄호 뒤에 번호가 따로 붙은 경우
    appended = re.sub(r"(\(제허 24-530호,[^)]*\))", r"\1(제허 24-531호, 2024. 8. 7.)", DEFER, count=1)
    assert appended != DEFER
    with pytest.raises(NoticeParseError, match="허가번호를 2개"):
        _parse_defer(appended)


@pytest.mark.parametrize(
    "text",
    ["", "아무 글이나 있는 파일", "[별표]\n1. 삭제 <2019. 9. 19.>\n2. 삭제 <2020. 7. 2.>\n"],
)
def test_stops_when_no_item_is_found(text):
    with pytest.raises(NoticeParseError):
        _parse_defer(text)


# ---------------------------------------------------------------- 명령줄


def _args(tmp_path, data_dir):
    pdf_a, pdf_b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    pdf_a.write_bytes(b"a")
    pdf_b.write_bytes(b"b")
    return [
        "--data-as-of", "2026-12-17", "--data-dir", str(data_dir),
        "--track", "innovative_tech", "--pdf", str(pdf_a), "--notice-no", "제2026-256호",
        "--effective-date", "2026-12-14", "--source-url", "https://example.test/a",
        "--track", "deferred", "--pdf", str(pdf_b), "--notice-no", "제2026-210호",
        "--effective-date", "2026-10-08", "--source-url", "https://example.test/b",
    ]


def test_cli_writes_notices_and_reports_differences(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "medtech"
    data_dir.mkdir()
    (data_dir / "curation.csv").write_text(
        "tech_id,easy_name,areas,kind,reviewed\ninno-3,a,etc,test,false\ngone-1,b,etc,test,false\n",
        encoding="utf-8",
    )
    texts = {"a.pdf": INNO, "b.pdf": DEFER}
    monkeypatch.setattr(build, "extract_pdf_text", lambda path: texts[Path(path).name])
    assert build.main(_args(tmp_path, data_dir)) == 0
    out = capsys.readouterr().out
    assert "항목 94건" in out
    assert "curation 에만 있는 tech_id 1건" in out and "gone-1" in out
    assert "curation 에 없는 새 tech_id 93건" in out
    saved = json.loads((data_dir / "notices.json").read_text(encoding="utf-8"))
    assert [n["track"] for n in saved["notices"]] == ["innovative_tech", "deferred"]
    assert saved["notices"][1]["data_as_of"] == "2026-12-17"
    assert len(saved["notices"][1]["source_sha256"]) == 64
    assert "경고" not in out  # 머리말의 최신 고시번호(제2026-210호)와 --notice-no 가 같다

    # 두 번째 실행: 항목 하나를 지운 원문과 기간을 바꾼 원문 → 비교 출력
    texts["b.pdf"] = DEFER.replace("2026년 3월 5일까지", "2027년 3월 5일까지", 1)
    # 실제 고시처럼 삭제 항목은 한 줄만 남기고 본문을 모두 지운다
    texts["b.pdf"] = re.sub(r"^7\. .*?(?=^8\. )", "7. 삭제 <2026. 1. 1.>\n", texts["b.pdf"],
                            count=1, flags=re.M | re.S)
    assert build.main(_args(tmp_path, data_dir)) == 0
    out = capsys.readouterr().out
    assert "삭제된 항목 1건" in out and "- defer-7" in out
    assert "기간이 바뀐 항목 1건" in out and "~ defer-6" in out


def test_cli_warns_when_header_notice_no_differs(tmp_path, monkeypatch, capsys):
    texts = {"a.pdf": INNO, "b.pdf": DEFER}
    monkeypatch.setattr(build, "extract_pdf_text", lambda path: texts[Path(path).name])
    args = _args(tmp_path, tmp_path / "d")
    args[args.index("제2026-210호")] = "제2026-257호"
    assert build.main(args) == 0
    assert "경고: 머리말의 최신 고시번호 제2026-210호" in capsys.readouterr().out


def test_cli_keeps_existing_file_when_an_item_number_is_missing(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "medtech"
    data_dir.mkdir()
    existing = '{"notices": []}\n'
    (data_dir / "notices.json").write_text(existing, encoding="utf-8")
    last =_parse_defer(DEFER)[-1].number
    texts = {"a.pdf": INNO, "b.pdf": re.sub(rf"^{last}\. ", "", DEFER, count=1, flags=re.M)}
    monkeypatch.setattr(build, "extract_pdf_text", lambda path: texts[Path(path).name])
    assert build.main(_args(tmp_path, data_dir)) == 1
    assert "멈춤" in capsys.readouterr().out
    assert (data_dir / "notices.json").read_text(encoding="utf-8") == existing


def _delete_second_to_last_and_drop_last_number(text, track):
    """끝에서 둘째 항목을 실제 고시처럼 한 줄 삭제 항목으로 바꾸고, 맨 끝 항목의 번호 줄에서 번호를 지운 글.

    번호 순서(1, 2, …)는 그대로라 번호 검사로는 못 잡고, 끝 항목의 본문이 삭제 항목에 흡수된다."""
    last = build.parse_notice(text, track=track)[-1].number
    out = re.sub(rf"^{last - 1}\. .*?(?=^{last}\. )", f"{last - 1}. 삭제 <2026. 1. 1.>\n", text,
                 count=1, flags=re.M | re.S)
    assert f"{last - 1}. 삭제" in out
    return re.sub(rf"^{last}\. ", "", out, count=1, flags=re.M)


@pytest.mark.parametrize("track", ["innovative_tech", "deferred"])
def test_stops_when_number_after_a_deleted_item_is_missing(track):
    text = {"innovative_tech": INNO, "deferred": DEFER}[track]
    with pytest.raises(NoticeParseError, match="삭제 항목 뒤에 본문이 이어짐"):
        build.parse_notice(_delete_second_to_last_and_drop_last_number(text, track), track=track)


def test_one_line_deleted_item_before_the_last_item_still_parses():
    last = _parse_defer(DEFER)[-1].number
    text = re.sub(rf"^{last - 1}\. .*?(?=^{last}\. )", f"{last - 1}. 삭제 <2026. 1. 1.>\n", DEFER,
                  count=1, flags=re.M | re.S)
    assert len(_parse_defer(text)) == len(_parse_defer(DEFER)) - 1


def test_cli_keeps_existing_file_when_number_after_deleted_item_is_missing(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "medtech"
    data_dir.mkdir()
    existing = '{"notices": []}\n'
    (data_dir / "notices.json").write_text(existing, encoding="utf-8")
    texts = {"a.pdf": INNO, "b.pdf": _delete_second_to_last_and_drop_last_number(DEFER, "deferred")}
    monkeypatch.setattr(build, "extract_pdf_text", lambda path: texts[Path(path).name])
    assert build.main(_args(tmp_path, data_dir)) == 1
    assert "멈춤" in capsys.readouterr().out
    assert (data_dir / "notices.json").read_text(encoding="utf-8") == existing


def test_cli_keeps_existing_file_when_parser_stops(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "medtech"
    data_dir.mkdir()
    existing = '{"notices": []}\n'
    (data_dir / "notices.json").write_text(existing, encoding="utf-8")
    broken = DEFER.replace("(제허 24-530호,", "(허가번호 미기재,", 1)
    texts = {"a.pdf": INNO, "b.pdf": broken}
    monkeypatch.setattr(build, "extract_pdf_text", lambda path: texts[Path(path).name])
    assert build.main(_args(tmp_path, data_dir)) == 1
    assert "멈춤" in capsys.readouterr().out
    assert (data_dir / "notices.json").read_text(encoding="utf-8") == existing
    assert not list(data_dir.glob("*.tmp"))


def test_cli_rejects_mismatched_argument_counts(tmp_path):
    assert build.main([*_args(tmp_path, tmp_path / "d"), "--notice-no", "제2026-1호"]) == 2


def test_extract_pdf_text_reads_every_page_without_carriage_returns(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "two_pages.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "FIRST PAGE 1.")
    pdf.showPage()
    pdf.drawString(72, 720, "SECOND PAGE 2.")
    pdf.save()
    text = build.extract_pdf_text(path)
    assert "\r" not in text
    assert text.index("FIRST PAGE") < text.index("SECOND PAGE")
