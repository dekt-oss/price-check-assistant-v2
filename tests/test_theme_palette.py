"""C-design palette guard: pure file reads, no Streamlit run."""

from __future__ import annotations

import colorsys
import re
import tomllib
from pathlib import Path

from purchase_price.ui import result_layout, theme

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = set(
    "#f2f2ef #ffffff #e3e3dd #cfcfc7 #1b1f1c #4a524c #667069 #0b6b55 #e7f2ee #16734b #e8f4ee "
    "#9a5b00 #fff6dd #f0dda6 #b42318 #fdeeec #f3c7c1 #f7f7f4 #000000 #e9e9e4 #ffec8a #ffd7a8".split()
)
# Per-file extras: chart series grays that must stay distinguishable from each other.
FILE_ALLOWED = {"benchmark_charts.py": {"#c3c2b7", "#52514e", "#0b0b0b", "#898781", "#e1e0d9"}}
HEX = re.compile(r"#([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?\b")
RGB = re.compile(r"rgba?\(([^)]*)\)", re.I)


def _rgb(args: str) -> tuple[float, float, float] | None:
    """CSS rgb()/rgba() 인자를 0~255 채널 셋으로. 해석할 수 없으면 None."""
    parts = [p for p in re.split(r"[\s,/]+", args.strip()) if p]
    try:
        r, g, b = (float(p[:-1]) * 2.55 if p.endswith("%") else float(p) for p in parts[:3])
    except ValueError:
        return None
    return r, g, b


def _is_blue(rgb: tuple[float, float, float]) -> bool:
    h, _, s = colorsys.rgb_to_hls(*(min(max(c, 0.0), 255.0) / 255 for c in rgb))
    return 170 <= h * 360 <= 265 and s >= 0.12


def test_rgb_parser_handles_css_notations():
    for t in (
        "rgb(29,78,216)", "rgb(29 78 216)", "rgba(29 78 216 / .5)", "rgb(10% 30% 85%)",
        "rgb(29.0 78 216)", "RGBA(29, 78, 216, 0.14)", "rgba(10%, 30%, 85%, 50%)",
    ):
        rgb = _rgb(RGB.search(t).group(1))
        assert rgb is not None and _is_blue(rgb), t
    for t in ("rgba(27,31,28,.035)", "rgba(11, 107, 85, 0.18)", "rgba(183,183,159,0.15)", "rgba(128,128,128,0.28)"):
        assert not _is_blue(_rgb(RGB.search(t).group(1))), t
    for t in ("rgb(var(--x))", "rgb({r},{g},{b})"):
        assert _rgb(RGB.search(t).group(1)) is None, t
    assert HEX.search("#1d4ed880").group(1) == "1d4ed8"
    assert HEX.search("#0b6b55")


def _files():
    for d in ("pages", "src/purchase_price/ui"):
        yield from (ROOT / d).rglob("*.py")
    yield ROOT / "Home.py"
    yield ROOT / ".streamlit/config.toml"


def test_only_c_design_colors():
    bad = []
    for p in _files():
        extra = FILE_ALLOWED.get(p.name, set())
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in HEX.finditer(line):
                if "#" + m.group(1).lower() not in ALLOWED | extra:
                    bad.append(f"{p.relative_to(ROOT)}:{n}:{m.group(0)}")
            for m in RGB.finditer(line):
                rgb = _rgb(m.group(1))
                if rgb is None or _is_blue(rgb):
                    bad.append(f"{p.relative_to(ROOT)}:{n}:{m.group(0)}")
    assert not bad, bad


def test_config_matches_theme_constants():
    t = tomllib.loads((ROOT / ".streamlit/config.toml").read_text(encoding="utf-8"))["theme"]
    pairs = {
        "primaryColor": theme.PRIMARY, "backgroundColor": theme.SURFACE,  # 표가 이 값만 읽는다
        "secondaryBackgroundColor": theme.SURFACE, "textColor": theme.TEXT, "borderColor": theme.BORDER,
        "redColor": theme.DANGER, "orangeColor": theme.WARNING, "greenColor": theme.SUCCESS,
        "linkColor": theme.PRIMARY, "dataframeHeaderBackgroundColor": theme.SUBTLE, "blueColor": "#4a524c",
    }
    for key, const in pairs.items():
        assert t[key].lower() == const.lower(), key
    assert '[data-testid="stApp"]' in theme.THEME_CSS  # 회색 책상은 CSS 로 칠한다
    sb = t["sidebar"]
    assert sb["backgroundColor"].lower() == theme.BACKGROUND.lower()
    assert sb["secondaryBackgroundColor"].lower() == theme.SURFACE.lower()


def _root_vars():
    block = re.search(r":root\s*\{(.*?)\}", theme.THEME_CSS, re.S).group(1)
    return dict(re.findall(r"--pc-([\w-]+):\s*([^;]+);", block))


def test_price_bar_tick_colors_differ():
    root = _root_vars()
    css = result_layout.RESULT_CSS
    colors = []
    for sel in (r"\.rl-tick\.rl-mid", r"\.rl-tick\.rl-quote", r"\.rl-tick\.rl-quote\.rl-down"):
        m = re.search(sel + r"(?=[,\s{])[^{]*\{[^}]*?background:\s*([^;}]+)", css)
        assert m, sel
        v = m.group(1).strip()
        v = re.sub(r"var\(--pc-([\w-]+)\)", lambda x: root[x.group(1)], v)
        colors.append(v.lower())
    assert len(set(colors)) == 3, colors
    assert colors == ["#1b1f1c", "#b42318", "#0b6b55"], colors
    out = re.search(r"\.rl-out\.rl-down[^{]*\{[^}]*?color:\s*([^;}]+)", css)
    assert out, "rl-out rl-down"
    assert re.sub(r"var\(--pc-([\w-]+)\)", lambda x: root[x.group(1)], out.group(1).strip()).lower() == "#0b6b55"


def test_used_pc_vars_are_defined():
    root = _root_vars()
    for p in _files():
        for name in re.findall(r"var\(--pc-([\w-]+)", p.read_text(encoding="utf-8")):
            assert name in root, f"{p.name}: --pc-{name}"


def test_white_sheets_are_painted_by_key():
    """테두리 상자에는 Streamlit 이 구별할 표식을 달지 않는다: key 로만 흰 종이를 칠할 수 있다."""
    assert '[class*="st-key-pc_sheet_"]' in theme.THEME_CSS
    assert "stVerticalBlockBorderWrapper" not in theme.THEME_CSS
