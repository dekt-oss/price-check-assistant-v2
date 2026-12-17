"""Stub app for the old address (bp-price-research.streamlit.app): points visitors to the new one.

Deployed as its own Community Cloud app (entrypoint moved/streamlit_app.py). Kept out of the repo root:
a pages/ folder beside an entrypoint makes Streamlit list and run every page.
"""

from urllib.parse import urlencode

import streamlit as st

NEW_APP_URL = "https://bp-price-research-v2.streamlit.app/"

st.set_page_config(page_title="주소가 바뀌었습니다", page_icon="➡️")

query = st.query_params.to_dict()
target = NEW_APP_URL + (f"?{urlencode(query)}" if query else "")  # keeps ?q=... search links working

st.title("주소가 바뀌었습니다")
st.write("병원 구매정보 도우미는 이제 새 주소에서 열립니다. 즐겨찾기도 새 주소로 바꿔 주세요.")
st.link_button("새 주소로 이동", target, type="primary")
st.code(NEW_APP_URL, language=None)
