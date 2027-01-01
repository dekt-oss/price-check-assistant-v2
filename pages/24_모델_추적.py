# ruff: noqa: E402  (imports follow the stale-module refresh below)
"""Public trades, specifications and bidders of a named model."""

import importlib
import sys
import tempfile
from pathlib import Path

import streamlit as st

# 배포 전 모듈을 쥔 프로세스에서도 의존 모듈부터 다시 읽는다.
_UI_RUNTIME_MARKERS = (
    # 2027-01-01: 폐업·휴업 딱지(서비스 -> 화면, 쓰이는 모듈 -> 쓰는 모듈).
    ("purchase_price.services.supplier_contact", "CLOSED_BADGE_V1"),
    ("purchase_price.ui.supplier_contact", "CLOSED_BADGE_V1"),
    ("purchase_price.ui.result_board", "CLOSED_BADGE_V1"),
    ("purchase_price.ui.category_market", "CLOSED_BADGE_V1"),
    ("purchase_price.ui.trade_ledger", "CLOSED_BADGE_V1"),
    # 2026-12-27: 단위 규칙을 가져다 쓰는 모듈은 의존 순서대로 다시 읽는다.
    ("purchase_price.services.price_entry_check", "MACHINE_UNITS_V1"),
    ("purchase_price.services.category_market", "MACHINE_UNITS_V1"),
    ("purchase_price.services.price_metrics", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_summary", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_board", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_review_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_item_intelligence", "MACHINE_UNITS_V1"),
    ("purchase_price.services.market_survey_export", "MACHINE_UNITS_V1"),
    ("purchase_price.services.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.theme", "TRADE_LEDGER_V5"),
    ("purchase_price.ui.trade_ledger", "TRADE_LEDGER_V5"),
    ("purchase_price.services.track_b_db_quote_comparison", "ONE_PRODUCT_V1"),
    ("purchase_price.services.track_b_live_gap_fill", "ONE_PRODUCT_V1"),

    ("purchase_price.services.price_entry_check", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.price_metrics", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.theme", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_summary", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_layout", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_board", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.model_trace", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.model_trace", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.model_trace", "ATTACHMENT_LABEL_V1"),
)
for _name, _marker in _UI_RUNTIME_MARKERS:
    _stale = sys.modules.get(_name)
    if _stale is not None and not hasattr(_stale, _marker):
        try:
            importlib.invalidate_caches()
            importlib.reload(_stale)
        except Exception:
            pass

from purchase_price.config import get_settings
from purchase_price.services import model_trace as trace
from purchase_price.ui import model_trace as view
from purchase_price.ui import theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()


@st.cache_data(ttl=3600, show_spinner=False)
def _snapshot():
    found = trace.download_current(get_settings(), Path(tempfile.gettempdir()) / 'price-check-model-trace')
    if not found:
        raise FileNotFoundError  # 없음은 캐시하지 않는다: 자료가 올라오면 바로 보이게
    return str(found[0])


st.markdown(theme.page_header_html('모델 추적'), unsafe_allow_html=True)
st.caption('공공 거래 참고 · 견적 판정에 쓰지 않음 · 한 번 만든 자료이며 자동 갱신은 아직 없습니다.')
with theme.filter_bar('model_trace'):
    query = st.text_input('모델 검색', value=str(st.query_params.get('model', '')))
try:
    path = _snapshot()
    st.caption(f"자료 기준일 {trace.data_as_of(path) or '미확인'}")
    if query.strip():
        view.render(path, query)
except FileNotFoundError:
    st.info('모델 추적 자료를 준비하는 중입니다.')
except Exception as exc:
    st.warning(f'모델 추적 자료를 읽지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.')
