"""가격 그림의 표시 계산과 HTML 계약. 가격 계산 서비스와 별개다."""

import ast
import dataclasses
from decimal import Decimal as D
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from purchase_price.services.price_metrics import PriceTrade, summarize_same_model
from purchase_price.ui import result_board as rb
from purchase_price.ui import theme


def _summary(prices, median="4400000"):
    return SimpleNamespace(median=None if median is None else D(median), priced_trades=[
        SimpleNamespace(unit_price=D(p)) for p in prices
    ])


def _m40():
    return _summary([2800000, 3100000, 3524500, 3800000, 3900000, 3950000, 4389000]
                    + [4400000] * 44 + [4800000, 4973000, 6500000, 10000000])


class _Elements(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.elements = []
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


def test_m40_exact_bins_counts_and_note():
    summary = _m40()
    bins = rb.build_price_bins(summary)
    assert (bins.start, bins.end, bins.step) == (D(2500000), D(7000000), D(500000))
    assert bins.counts == (1, 1, 4, 45, 2, 0, 0, 0, 1)
    assert (bins.below, bins.above, bins.q1, bins.q3) == (0, 1, D(4400000), D(4400000))
    html = rb.price_bins_html(summary, quote=D(6500000))
    assert "400만~450만 원 구간 45건 가운데 44건이 <span>정확히 440만 원입니다</span>" in html
    assert "견적보다 싼 거래 53건 · 같은 가격 1건 · 비싼 거래 1건" in html
    assert '시장단가 440만' in html and '내 견적 650만' in html
    assert 'aria-label="400만~450만 원 · 45건"' in html
    assert '700만 이상' in html and '미만' not in html and '>0건<' not in html and '>0<' not in html
    assert 'pc-bins-bar' in html and 'pc-has-quote' in html and 'pc-bin-key' not in html
    assert '>45<' in html and '>45건<' not in html
    elements = _Elements(html).elements
    bars = [attrs for tag, attrs in elements if tag == 'a']
    assert len(bars) == 7 and all(a['href'] == '#rl-trades' for a in bars)
    assert all('- 2px)' in a['style'] for a in bars)
    assert sum(int(a['aria-label'].split(' · ')[1][:-1]) for a in bars) == 55
    assert any(a.get('role') == 'group' and a.get('aria-label') == '가격대별 거래 건수' for _, a in elements)


def test_identical_prices_use_positive_nice_step_one_bar_and_exact_count():
    summary = _summary([4400000] * 8)
    bins = rb.build_price_bins(summary)
    assert (bins.start, bins.end, bins.step, bins.counts) == (D(4000000), D(4500000), D(500000), (8,))
    html = rb.price_bins_html(summary)
    assert '8건 가운데 8건이 <span>정확히 440만 원입니다</span>' in html
    assert html.count('class="pc-bin-dot') == 8 and 'pc-bin-bar' not in html
    assert 'pc-bin-band' not in html and 'pc-bin-mid' not in html and '내 견적' not in html
    assert 'pc-bin-key pc-bar' not in html and 'pc-bin-key' in html


@pytest.mark.parametrize('quote', [None, D(1), D(2000000), D(4400000), D(6500000), D(99999999)])
def test_outliers_and_quotes_preserve_every_trade_in_exactly_one_bin(quote):
    prices = [D(1), D('2500000'), D('2999999.999'), D(4400000), D(6500000), D(7000000), D(99999999)]
    summary = _summary(prices)
    bins = rb.build_price_bins(summary, quote=quote)
    assert sum(bins.counts) + bins.below + bins.above == len(prices)
    assert bins.below == sum(p < bins.start for p in prices)
    assert bins.above == sum(p >= bins.end for p in prices)
    assert bins.counts == tuple(sum(bins.start + i*bins.step <= p < bins.start + (i+1)*bins.step for p in prices)
                                for i in range(len(bins.counts)))
    html = rb.price_bins_html(summary, quote=quote)
    assert html.count('class="pc-bin-dot') == len(prices)
    assert '800만 이상' in html and '미만' not in html
    if quote == D(2000000):
        assert (bins.start, bins.end) == (D(2000000), D(8000000))
    else:
        assert (bins.start, bins.end) == (D(2500000), D(7500000))


@pytest.mark.parametrize(('quote', 'off'), [(D(6500000), False), (D(1), True), (D(99999999), True)])
def test_quote_marks_inside_or_at_the_separate_tail_cell_center(quote, off):
    summary = _m40()
    html = rb.price_bins_html(summary, quote=quote)
    assert ('(그림 밖)' in html) == off
    elements = _Elements(html).elements
    line = next(a for _, a in elements if a.get('class') == 'pc-bin-line pc-bin-quote')
    position = D(line['style'].split('left:')[1].split('%')[0])
    assert 0 < position < 100
    if off:
        side = 'pc-tail-low' if quote < 4400000 else 'pc-tail-high'
        tail = next(a for _, a in elements if side in (a.get('class') or ''))
        left = D(tail['style'].split('left:')[1].split('%')[0])
        width = D(tail['style'].split('width:')[1].split('%')[0])
        assert abs(position - left) < D('.0002') and width > 0


def test_quote_inside_core_extends_the_axis_and_equal_quote_moves_label_down():
    summary = _summary([4000000, 4400000, 4500000])
    plain = rb.build_price_bins(summary)
    asked = rb.build_price_bins(summary, quote=D(6500000))
    assert asked.end > plain.end and asked.end > 6500000
    html = rb.price_bins_html(summary, quote=D(4400000))
    quote_tag = next(a for _, a in _Elements(html).elements if a.get('class') == 'pc-bin-tag pc-bin-quote')
    assert 'top:28px' in quote_tag['style']
    assert '견적보다 싼 거래 1건 · 같은 가격 1건 · 비싼 거래 1건' in html


def test_quartiles_are_linearly_interpolated_and_show_a_band():
    summary = _summary([1000000, 2000000, 3000000, 4000000], median=2500000)
    bins = rb.build_price_bins(summary)
    assert (bins.q1, bins.q3) == (D(1750000), D(3250000))
    html = rb.price_bins_html(summary)
    assert 'pc-bin-band' not in html and 'pc-bin-mid' not in html
    assert html.count('pc-in') == 2
    assert '거래의 가운데 절반 175만~325만원' in html


@pytest.mark.parametrize(('prices', 'median'), [([], 1), ([1, 2], 1), ([1, 2, 3], None), ([1, 2, 3], 0), ([1, 2, 3], -1)])
def test_no_bins_for_small_samples_or_invalid_median(prices, median):
    summary = _summary(prices, median)
    assert rb.build_price_bins(summary) is None and rb.price_bins_html(summary) == ''


def test_empty_core_falls_back_to_median_without_losing_outliers():
    bins = rb.build_price_bins(_summary([1, 2, 99999999]))
    assert (bins.start, bins.end) == (D(4000000), D(4500000))
    assert bins.counts == (0,) and bins.below == 2 and bins.above == 1


def test_step_is_never_below_one_won_so_every_bin_has_its_own_name():
    bins = rb.build_price_bins(_summary(['1000000', '1000001', '1000002'], median='1000001'))
    assert bins.step == 1 and bins.counts == (1, 1, 1)
    names = [rb._bin_money(bins.start + i * bins.step) for i in range(4)]
    assert len(set(names)) == 4
    assert rb._nice_step(D(250001)) == D(500000)


def test_html_escapes_data_and_leaves_radio_and_checkbox_uncontrolled():
    trades = [PriceTrade(record_id=str(i), unit_price=D(4400000), institution='<기관>', supplier='<업체>',
                         trade_date=f'2026-01-{i+1:02}') for i in range(3)]
    html = rb.price_section_html(summarize_same_model(trades), unit_label='<대>', period_label='<기간>',
                                 count_note='<기준>', quote=None, verdict_ok=False,
                                 url=lambda _: 'https://example.org/?a="&b=<원문>',
                                 warnings_html=theme.checks_html([('warn', '<경고>')]))
    for text in ['대', '기간', '기준', '기관', '업체', '원문', '경고']:
        assert f'<{text}>' not in html and f'&lt;{text}&gt;' in html
    inputs = [attrs for tag, attrs in _Elements(html).elements if tag == 'input']
    assert len(inputs) == 3 and all('checked' not in attrs and attrs.get('aria-label') for attrs in inputs)
    assert [a['name'] for a in inputs if a['type'] == 'radio'] == ['pc-view', 'pc-view']
    price = html[:html.index('<details>')]
    assert price.count('&lt;경고&gt;') == html.count('&lt;경고&gt;') == 1
    assert price.index('가격 분포') < price.index('&lt;경고&gt;') < price.index('pc-chart')


def test_only_one_available_chart_has_no_switch_and_small_sample_has_new_note():
    trades = [PriceTrade(record_id=str(i), unit_price=D(4400000)) for i in range(3)]
    kw = dict(unit_label='', period_label='', count_note='', quote=None, verdict_ok=False, url=lambda _: None)
    html = rb.price_section_html(summarize_same_model(trades), **kw)
    assert 'pc-bins' in html and 'type="radio"' not in html and 'type="checkbox"' in html
    only_period = rb.chart_views_html(bins='', period='<p>期間</p>')
    assert 'pc-only' in only_period and 'type="radio"' not in only_period
    html = rb.price_section_html(summarize_same_model(trades[:2]), **kw)
    assert '거래가 3건 이상일 때 그림을 그립니다.' in html
    assert '<input' not in html
    assert '거래일이 있는 거래가' not in html
    dated = [dataclasses.replace(t, trade_date='2026-01-01') for t in trades]
    assert 'type="radio"' in rb.price_section_html(summarize_same_model(dated), **kw)


def test_answer_groups_price_and_evidence_in_left_column_and_keeps_trace_single_card():
    html = rb.answer_html('<section id="rl-price">가격</section>', '<section id="rl-who">업체</section>',
                          '<section id="rl-models">모델</section>', basis_markup='<p>계산 기준</p>',
                          after_price_html='<p>최근 거래 원문</p>')
    assert html.index('rl-price') < html.index('계산 기준') < html.index('최근 거래 원문') < html.index('pc-answer-side')
    assert html.index('rl-who') < html.index('rl-models') and html.count('최근 거래 원문') == 1
    single = rb.answer_html('<section id="rl-price">추적 화면 가격</section>')
    assert '<div class="pc-answer-side"></div>' in single
    assert '.pc-ans:has(.pc-answer-side:empty) {grid-template-columns:1fr;}' in theme.THEME_CSS


def test_runtime_reload_markers_end_in_dependency_order_and_exist():
    page = next(Path('pages').glob('1_*.py')).read_text(encoding='utf8')
    tree = ast.parse(page)
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == '_UI_RUNTIME_MARKERS' for t in n.targets))
    markers = ast.literal_eval(node.value)
    assert markers[-5:-2] == tuple((f'purchase_price.ui.{name}', 'PRICE_BINS_V5')
                                for name in ['theme', 'result_layout', 'result_board'])
    assert markers[-2:] == tuple((f'purchase_price.ui.{name}', 'TRADE_LEDGER_V5') for name in ('theme', 'trade_ledger'))
    pos = markers.index(('purchase_price.ui.theme', 'FIVE_TABS_LOOK_V1'))
    assert markers[pos + 1:pos + 3] == (
        ('purchase_price.ui.theme', 'RESULT_POLISH_V1'),
        ('purchase_price.ui.result_board', 'RESULT_POLISH_V1'),
    )
    from purchase_price.ui import trade_ledger
    assert trade_ledger.TRADE_LEDGER_V5
    from purchase_price.ui import result_layout
    assert all(module.PRICE_BINS_V5 for module in (theme, result_layout, rb))
    assert theme.RESULT_POLISH_V1 and rb.RESULT_POLISH_V1


def test_zero_quote_is_not_drawn():
    assert '내 견적' not in rb.price_bins_html(_m40(), quote=D(0))


def test_period_picture_keeps_its_scale_and_names_a_far_off_trade():
    import datetime
    from types import SimpleNamespace

    trades = [
        SimpleNamespace(date_value=datetime.date(2026, 1, day), unit_price=D(price), record_id=str(day),
                        institution='기관', supplier='업체')
        for day, price in enumerate((4000000, 4400000, 4500000, 79893000), 1)
    ]
    html = rb.trade_plot_html(trades, median=D(4400000), quote=None, verdict_ok=False, url=lambda _: None)
    assert html.count('class="pc-pt') == 4 and html.count('pc-out') == 1 and '7,989.3만' in html
    assert '8,000만' not in html and '끝에 붙여 금액을 적음' in html


def test_five_trades_draw_five_dots_and_zero_bars():
    summary = _summary([1000000, 1200000, 1500000, 1800000, 2000000], median='1500000')
    html = rb.price_bins_html(summary)
    assert html.count('class="pc-bin-dot') == 5
    assert 'pc-bin-bar' not in html and 'pc-bins-bar' not in html


def test_nine_identical_prices_switch_to_bars():
    summary = _summary([4400000] * 9, median='4400000')
    html = rb.price_bins_html(summary)
    assert 'pc-bins-bar' in html and 'pc-bin-dot' not in html
    assert html.count('class="pc-bin-bar"') == 1 and '>9<' in html and '>9건<' not in html
    assert 'pc-bin-mid' not in html and 'pc-bin-key' not in html
    spread = rb.price_bins_html(_summary([4000000] * 10 + [5000000] * 10, median='4500000'))
    assert 'pc-bins-bar' in spread and 'pc-bin-mid' in spread and 'pc-bin-key pc-bar' in spread


def test_two_and_a_half_times_median_stays_inside_dot_axis():
    summary = _summary([1000000, 1000000, 1000000, 2500000], median='1000000')
    wide = rb.build_price_bins(summary, reach=D(3))
    assert wide.above == 0 and wide.below == 0 and D(2500000) < wide.end
    html = rb.price_bins_html(summary)
    assert html.count('class="pc-bin-dot') == 4
    assert '이상' not in html and '미만' not in html and 'pc-tail-high' not in html


def test_dot_chart_escapes_institution_and_links_source_when_available():
    trades = [
        PriceTrade(record_id=f'r{i}', unit_price=D(price), institution='<기관>', supplier='<업체>',
                   trade_date=f'2026-01-0{i + 1}')
        for i, price in enumerate((1000000, 1500000, 2000000))
    ]
    summary = summarize_same_model(trades)
    linked = rb.price_bins_html(summary, url=lambda rid: f'https://g2b.kr/?id={rid}&x=<1>')
    assert linked.count('target="_blank" rel="noopener"') == 3
    assert 'href="https://g2b.kr/?id=r0&amp;x=&lt;1&gt;"' in linked
    assert '<기관>' not in linked and '&lt;기관&gt;' in linked
    assert '<업체>' not in linked and '&lt;업체&gt;' in linked
    assert '누르면 나라장터 원문' in linked and 'pc-left' in linked
    plain = rb.price_bins_html(summary, url=None)
    assert '<a ' not in plain and plain.count('role="img" tabindex="0"') == 3
    assert '누르면 나라장터 원문' not in plain


def test_only_middle_half_dots_get_pc_in():
    summary = _summary([1000000, 2000000, 3000000, 4000000, 5000000], median='3000000')
    html = rb.price_bins_html(summary)
    dots = [attrs for tag, attrs in _Elements(html).elements if 'pc-bin-dot' in (attrs.get('class') or '')]
    assert len(dots) == 5
    marked = [attrs['aria-label'] for attrs in dots if 'pc-in' in attrs['class'].split()]
    assert marked == ['2,000,000원', '3,000,000원', '4,000,000원']
