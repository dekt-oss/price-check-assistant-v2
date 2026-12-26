"""Model trace tables and detail; external text is rendered without HTML."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import streamlit as st

from purchase_price.services import model_trace as trace
from purchase_price.ui.number_columns import number, number_column_config

NO_NOTICE = '이 계약과 이어지는 나라장터 입찰 공고를 찾지 못했습니다(수의계약이거나 자체 시스템 입찰일 수 있음).'
NO_BIDDERS = '이 공고의 참여업체 명단은 아직 모으지 않았거나 공개되지 않았습니다. 공고 원문에서 확인하세요.'


def safe_url(value):
    try:
        parsed = urlsplit(value or '')
        return value if parsed.scheme.lower() in {'http', 'https'} and parsed.netloc else None
    except ValueError:
        return None


def _list(value):
    try:
        items = json.loads(value or '[]')
        return [s for s in items if isinstance(s, str)] if isinstance(items, list) else []
    except (ValueError, TypeError):
        return []


def table_rows(rows):
    return [{
        '구분': '추정' if row.get('basis') == 'estimated' else '모델 명시',
        '계약일': row.get('date'), '기관': row.get('institution'),
        '단위당 가격(원)': number(row.get('unit_price')), '수량': number(row.get('quantity')),
        '단위': row.get('unit'), '공급업체': row.get('supplier'), '낙찰업체': row.get('winner'),
        '계약총액(원)': number(row.get('total_amount')), '가격 비고': row.get('price_note'),
        '모델': row.get('model'), '제조사': row.get('maker'), '품목': row.get('item'),
        '계약방법': row.get('contract_type'), '계약번호': row.get('contract_no'),
    } for row in rows]


def _won(value):
    return f'{value:,.0f}원' if value else '미확인'


def render_detail(path, row):
    st.subheader('거래 상세')
    st.text(f"{row.get('date') or '날짜 미확인'} · {row.get('institution') or '기관 미확인'} · 계약번호 {row.get('contract_no') or '미확인'}")
    st.text(row.get('title') or '공고명 미확인')
    notice, bidders = trace.detail(path, row.get('notice_no'))
    if notice:
        st.text(f"낙찰업체 {notice.get('winner') or '미확인'} · 낙찰금액(공고 전체) {_won(notice.get('award_amount'))}"
                f" · 예산 {_won(notice.get('budget'))} · 참여 {notice.get('participants') or '미확인'}"
                f"{'곳' if notice.get('participants') else ''} · 낙찰일 {notice.get('award_date') or '미확인'}")
        with st.container(horizontal=True):
            if url := safe_url(notice.get('url')):
                st.link_button('공고 원문', url)
            for i, url in enumerate(_list(notice.get('spec_urls')), 1):
                if safe_url(url):
                    st.link_button(f'규격서 {i}', url)
    specs = _list(row.get('key_specs'))
    if specs:
        st.text('규격 핵심\n' + '\n'.join(specs))
    if not bidders:
        st.info(NO_BIDDERS if notice else NO_NOTICE)
        return
    table = [{
        '순위': number(b.get('rank')), '업체': b.get('company'), '투찰금액(원)': number(b.get('amount')),
        '투찰률(%)': number(b.get('rate')), '비고': b.get('remark'), '분할': b.get('lot'),
    } for b in bidders]
    st.dataframe(table, hide_index=True, row_height=36, placeholder='—', column_config=number_column_config(table))
    if notice and notice.get('winner') and bidders[0].get('company') != notice['winner']:
        st.caption('투찰 1순위와 낙찰업체가 다릅니다. 이유는 이 자료에 없으니 공고 원문을 확인하세요.')


def render_trades(path, rows, *, key):
    table = table_rows(rows)
    event = st.dataframe(table, hide_index=True, row_height=36, placeholder='—', column_config=number_column_config(table),
                         on_select='rerun', selection_mode='single-row', key=key)
    selected = event.selection.rows
    if rows:
        index = selected[0] if selected and selected[0] < len(rows) else 0
        render_detail(path, rows[index])


def render(path, query):
    models = trace.find_models(path, query)
    if models:
        model = models[0]
        if len(models) == trace.MODEL_LIMIT:
            st.caption(f'모델이 많아 {trace.MODEL_LIMIT}개까지만 보입니다. 모델명을 더 자세히 넣어 주세요.')
        if len(models) > 1:
            model = st.selectbox('모델 선택', models, format_func=lambda m:
                f"{m['model']} · {m['maker'] or '제조사 미확인'} · {m['item']} ({m['kind'] or '분류 미확인'}) · {m['trades']:,}건")
        rows = trace.trades(path, model['item_code'], model['model_key'])
        summaries = trace.price_summaries(rows)
        st.markdown(f'거래 **{len(rows):,}건**')
        for kind, label in (('single', '1대(개) 가격'), ('pack', '상자·팩 1개 가격')):
            stats = summaries[kind]
            if stats['low'] is not None:
                st.markdown(f"{label} · 최저 **{stats['low']:,.0f}원** · 가운데 **{stats['median']:,.0f}원**"
                            f" · 최고 **{stats['high']:,.0f}원** · 계약 {stats['count']:,}건")
            elif stats['count']:
                st.markdown(f"{label} · 참고 계약 {stats['count']}건 · 가격은 아래 거래 표에서 확인하세요.")
        if summaries['pack']['count']:
            st.caption('상자·팩은 안에 든 개수가 계약마다 다를 수 있어 낱개 가격과 섞지 않았습니다.')
        if not any(s['count'] for s in summaries.values()):
            st.caption('단위당 가격이 확인된 계약이 없습니다.')
        winners = trace.top_winners(rows)
        if winners:
            st.text('자주 낙찰받은 업체 · ' + ', '.join(f'{name} ({count}건)' for name, count in winners))
        render_trades(path, rows, key=f"named_trades_{model['item_code']}_{model['model_key']}")
    else:
        st.info('검색한 모델의 명시 거래가 없습니다.')
    estimated = trace.find_series(path, query)
    if estimated:
        st.subheader('규격서로 추정한 같은 계열 거래')
        st.caption('추정 · 위 모델의 가격 요약에 포함하지 않습니다.')
        render_trades(path, estimated, key=f'estimated_trades_{query}')
