"""The container's start script (deploy/run_app.py) and the files that run the app in Docker."""
import importlib.util
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_app", ROOT / "deploy" / "run_app.py")
run_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_app)


@pytest.mark.parametrize("value, expect", [
    (None, []),
    ("", []),
    ("heatx.example.org", ["heatx.example.org"]),
    (" https://Heatx.Example.org/ , http://b.example.org:443/x, heatx.example.org", ["heatx.example.org", "b.example.org"]),
])
def test_public_hosts_are_cleaned(value, expect):
    assert run_app.hosts(value) == expect


def test_config_is_valid_toml_and_locked_down():
    cfg = tomllib.loads(run_app.config(["heatx.example.org"], 8501))
    server = cfg["server"]
    assert server["allowedHosts"] == ["localhost", "127.0.0.1", "heatx.example.org"]
    assert server["corsAllowedOrigins"] == ["https://heatx.example.org"]
    assert server["enableXsrfProtection"] is True and server["enableCORS"] is True
    assert server["fileWatcherType"] == "none" and server["headless"] is True
    assert server["maxUploadSize"] == 1
    assert cfg["client"] == {"toolbarMode": "viewer", "showErrorDetails": "none"}
    assert cfg["browser"]["gatherUsageStats"] is False


def test_config_without_public_hosts_accepts_only_this_machine():
    server = tomllib.loads(run_app.config([]))["server"]
    assert server["allowedHosts"] == ["localhost", "127.0.0.1"] and server["corsAllowedOrigins"] == []


def test_docker_files_keep_secrets_and_data_out_of_the_image():
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for entry in ("*.lic", ".env", ".env.*", "data/cache", "data/raw", "out", "results", "research_notes", ".venv"):
        assert entry in ignore, entry
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert '"127.0.0.1:' in compose, "the port is published on this machine only"
    for line in ("read_only: true", "no-new-privileges:true", "cap_drop: [ALL]"):
        assert line in compose, line
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER app" in docker and "DCOPT_THREADS=2" in docker
