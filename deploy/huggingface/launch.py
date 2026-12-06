"""HF Space 런처: (선택) Streamlit secrets 파일을 쓰고 streamlit 을 띄운다. 값은 절대 출력하지 않는다."""

from __future__ import annotations

import base64
import binascii
import os
import sys
import tomllib
from pathlib import Path

RAW_VAR = "STREAMLIT_SECRETS_TOML"
B64_VAR = "STREAMLIT_SECRETS_TOML_B64"


def write_secrets(env: dict[str, str], home: Path) -> bool:
    """env 의 secrets TOML 을 검증해 <home>/.streamlit/secrets.toml(0600)에 쓴다. 썼으면 True."""
    text = env.get(RAW_VAR, "")
    if not text.strip() and env.get(B64_VAR, "").strip():
        try:
            text = base64.b64decode(env[B64_VAR], validate=False).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            print(f"경고: {B64_VAR} 를 해석하지 못해 secrets 파일을 쓰지 않습니다.", file=sys.stderr)
            return False
    if not text.strip():
        return False
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        print("경고: secrets TOML 형식이 올바르지 않아 파일을 쓰지 않습니다.", file=sys.stderr)
        return False
    target = home / ".streamlit" / "secrets.toml"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(target, 0o600)
    return True


def main() -> None:
    write_secrets(dict(os.environ), Path(os.environ.get("HOME", str(Path.home()))))
    os.execvp(
        "streamlit",
        [
            "streamlit", "run", "Home.py",
            "--server.port", "7860",
            "--server.address", "0.0.0.0",
            "--server.enableCORS", "false",
            # HF 는 앱을 iframe 안에 보여줘서 XSRF 검사가 파일 업로드를 막는다.
            "--server.enableXsrfProtection", "false",
        ],
    )


if __name__ == "__main__":
    main()
