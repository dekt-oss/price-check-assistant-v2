import importlib.util
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("hf_launch", ROOT / "deploy/huggingface/launch.py")
launch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launch)

SECRET = 'top = "s3cret-value"\n[r2_read]\naccount_id = "abc"\n'


def test_raw_toml_written_0600_with_nested_table(tmp_path, capsys):
    assert launch.write_secrets({launch.RAW_VAR: SECRET}, tmp_path)
    target = tmp_path / ".streamlit" / "secrets.toml"
    assert target.read_text(encoding="utf-8") == SECRET
    if sys.platform != "win32":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
    out = capsys.readouterr()
    assert "s3cret-value" not in out.out + out.err


def test_b64_path(tmp_path):
    import base64

    b64 = base64.b64encode(SECRET.encode()).decode()
    assert launch.write_secrets({launch.B64_VAR: b64}, tmp_path)
    assert (tmp_path / ".streamlit" / "secrets.toml").read_text(encoding="utf-8") == SECRET


def test_broken_toml_not_written_and_not_echoed(tmp_path, capsys):
    assert not launch.write_secrets({launch.RAW_VAR: 'x = "s3cret-value'}, tmp_path)
    assert not (tmp_path / ".streamlit").exists()
    out = capsys.readouterr()
    assert "s3cret-value" not in out.out + out.err


def test_no_env_writes_nothing(tmp_path):
    assert not launch.write_secrets({}, tmp_path)
    assert not (tmp_path / ".streamlit").exists()


def test_dry_run_list_is_runtime_whitelist():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 가 없어 업로드 목록 검사를 건너뜀")
    r = subprocess.run(
        [bash, "scripts/deploy_hf_space.sh", "--dry-run"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, r.stderr
    files = r.stdout.split()
    assert "Home.py" in files and "README.md" in files
    assert any(f.startswith("src/") for f in files)
    for f in files:
        assert not f.startswith((".github/", ".claude/", "docs/", "tests/", "data/khidi_raw/"))
        assert ".env" not in f and not f.endswith("secrets.toml")
