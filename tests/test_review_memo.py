from decimal import Decimal

from purchase_price.ui.review_memo import MEMO_NOTE, build_review_memo


def test_memo_uses_the_values_on_screen() -> None:
    text = build_review_memo(
        product="M40",
        company="메디아나",
        permit="제인 20-5001 호",
        quote=Decimal("6500000"),
        unit="대",
        trade_count=58,
        median=Decimal("4400000"),
        low=Decimal("2930556"),
        high=Decimal("6585500"),
        verdict="확인 필요",
        suppliers=[("성우모터스", 17), ("오텍", 15)],
        other_models=["IP-3010 2,970,000원"],
        permit_status="허가 유효",
        recall_status="확인된 회수 없음",
        check_points=["이상 거래 2건"],
        data_basis="2026-12-23 기준",
    )
    for needle in ("M40", "메디아나", "제인 20-5001 호", "6,500,000원", "58건", "4,400,000원", "확인 필요",
                   "가운데 값보다 47.7% 높습니다", "성우모터스 17건", "IP-3010", "사양은 비교하지 않음",
                   "확인된 회수 없음", "- 이상 거래 2건", "2026-12-23 기준"):
        assert needle in text, needle
    assert "품의서" in MEMO_NOTE


def test_memo_says_none_or_unknown_instead_of_inventing() -> None:
    text = build_review_memo(product="M40")
    assert "받은 견적 단가: 없음" in text
    assert "같은 제품 나라장터 거래: 없음" in text
    assert "판정: 견적 단가가 없어 하지 않음" in text
    assert "납품업체(나라장터): 없음" in text
    assert "같은 품목 다른 모델: 없음" in text
    assert "확인할 점: 없음" in text
    assert "허가번호: 미확인" in text and "식약처 허가: 미확인" in text
    assert "자료 기준: 미확인" in text


def test_memo_names_what_was_left_out_of_the_price() -> None:
    text = build_review_memo(product="M40", trade_count=3, median=Decimal("1100000"), excluded=" (제외 4건: 계산 단가 4)")
    assert "※ 가격 계산에서 제외 4건: 계산 단가 4" in text
    assert "가격 계산에서" not in build_review_memo(product="M40")


def test_memo_distinguishes_trades_from_priced_trades() -> None:
    only_calc = build_review_memo(product="M40", trade_count=3, priced_count=0, excluded=" (제외 3건: 계산 단가 3)")
    assert "같은 제품 나라장터 거래: 3건 (가격 계산에 쓸 거래 없음 — 제외 3건: 계산 단가 3)" in only_calc
    assert "거래: 없음" not in only_calc and "가운데 값" not in only_calc
    mixed = build_review_memo(
        product="M40", quote=Decimal("1100000"), trade_count=7, priced_count=3, median=Decimal("1100000"),
        low=Decimal("1000000"), high=Decimal("1200000"), verdict="거래 범위 안", reference_median=Decimal("1800000"),
    )
    assert "7건 (가격 계산에 쓴 거래 3건)" in mixed and "참고: 계산 단가까지 넣은 가운데 값 1,800,000원 (판정에는 쓰지 않음)" in mixed
    assert "판정하지 않음 — 이유" in build_review_memo(product="M40", quote=Decimal("1"), undecided="이유")
