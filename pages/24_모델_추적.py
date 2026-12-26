"""Public trades, specifications and bidders of a named model."""

import tempfile
from pathlib import Path

import streamlit as st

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
