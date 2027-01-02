"""읽음·중요·관심없음 표시를 방문자 브라우저(localStorage)에 30일 동안 둔다.

화면에 보이지 않는 부품 하나다. ``marks`` 가 None 이면 저장값을 읽어 보내고, 아니면 저장값 위에 덮어쓴다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

import streamlit as st

from purchase_price.services import news_radar as radar

COMPONENT_KEY = "news_marks"

_JS = """
export default function ({ data, setStateValue }) {
  const KEY = "paik-news-marks";
  const limit = Date.now() - 30 * 24 * 60 * 60 * 1000;
  const saved = {};
  try {
    for (const [id, mark] of Object.entries(JSON.parse(localStorage.getItem(KEY)) || {})) {
      if (mark && mark.t > limit) saved[id] = mark;
    }
  } catch (e) {}
  if (!data.marks) {
    setStateValue("marks", Object.fromEntries(Object.entries(saved).map(([id, mark]) => [id, mark.s])));
    return;
  }
  for (const [id, s] of Object.entries(data.marks)) {
    if (s === "new") delete saved[id];
    else if (!saved[id] || saved[id].s !== s) saved[id] = { s, t: Date.now() };
  }
  try {
    localStorage.setItem(KEY, JSON.stringify(saved));
  } catch (e) {}
}
"""


def sync(marks: Mapping[str, str] | None, on_load: Callable[[], None]) -> None:
    # 등록은 달 때마다 한다(같은 정의는 조용히 덮어쓴다). 모듈을 다시 읽거나 런타임이 바뀌어도 남는다.
    st.components.v2.component(COMPONENT_KEY, js=_JS)(
        key=COMPONENT_KEY,
        data={"marks": None if marks is None else dict(marks)},
        default={"marks": None},
        on_marks_change=on_load,
    )


def loaded() -> dict[str, str]:
    """브라우저가 보낸 표시. 브라우저 값은 믿지 않고 아는 상태만 남긴다."""

    value = st.session_state.get(COMPONENT_KEY)
    marks = value.get("marks") if isinstance(value, Mapping) else None
    if not isinstance(marks, Mapping):
        return {}
    return {
        key: status
        for key, status in marks.items()
        if isinstance(key, str) and isinstance(status, str) and status in radar.STATUS_LABELS
    }
