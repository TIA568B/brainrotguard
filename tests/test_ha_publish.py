"""homeassistant/publish.sh builds the HACS layout and never touches anything outside custom_components/kidsafe/."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HA = Path(__file__).resolve().parent.parent / "homeassistant"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _run(target):
    return subprocess.run(["bash", str(HA / "publish.sh"), str(target)], capture_output=True, text=True)


def test_layout_and_stale_files(tmp_path):
    stale = tmp_path / "custom_components" / "kidsafe" / "old_module.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("x")
    other = tmp_path / "custom_components" / "other" / "keep.txt"
    other.parent.mkdir()
    other.write_text("keep")
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "custom_components/kidsafe/manifest.json").is_file()
    assert (tmp_path / "custom_components/kidsafe/frontend/kidsafe-card.js").is_file()
    assert (tmp_path / "hacs.json").is_file() and (tmp_path / "README.md").is_file() and (tmp_path / "LICENSE").is_file()
    assert (tmp_path / ".github/workflows/validate.yaml").is_file()
    assert not stale.exists() and other.read_text() == "keep"
    assert not (tmp_path / "tests").exists() and not (tmp_path / "pytest.ini").exists()
    assert not list(tmp_path.rglob("__pycache__"))


def test_manifest_is_ready_for_hacs():
    m = json.loads((HA / "custom_components/kidsafe/manifest.json").read_text())
    assert m["domain"] == "kidsafe" and m["version"] == "0.1.1" and m["codeowners"] == ["@TIA568B"]
    assert m["documentation"].startswith("https://github.com/TIA568B/hawatch")
    assert m["issue_tracker"].startswith("https://github.com/TIA568B/hawatch")
    assert m["requirements"] == [] and m["iot_class"] == "local_polling" and m["config_flow"] is True
    assert json.loads((HA / "hacs.json").read_text())["homeassistant"] == "2024.6.0"


def test_refuses_the_source_tree_and_a_missing_target(tmp_path):
    assert _run(HA).returncode == 2
    assert _run(HA / "tests").returncode == 2
    assert _run(tmp_path / "nope").returncode == 2
