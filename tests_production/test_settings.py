import json
import os
import subprocess
import sys

import pytest

from california_grid.cli import main
from california_grid.settings import load_settings


def test_precedence_and_no_secret_representation(tmp_path):
    conf = tmp_path / "config.yaml"
    conf.write_text("workspace: data\ningestion:\n  page_size: 20\n")
    dotenv = tmp_path / ".env"
    dotenv.write_text("GRID_WORKSPACE=from-dotenv\nEIA_API_KEY=dummy-secret\n")
    a = load_settings(conf, dotenv, environ={})
    assert a.workspace == tmp_path / "from-dotenv"
    assert a.page_size == 20
    b = load_settings(conf, dotenv, environ={"GRID_WORKSPACE": "from-env"})
    assert b.workspace == tmp_path / "from-env"
    c = load_settings(conf, dotenv, tmp_path / "override", environ={"GRID_WORKSPACE": "ignored"})
    assert c.workspace == tmp_path / "override"
    assert "dummy-secret" not in repr(c) + json.dumps(c.public())


def test_yaml_paths_are_config_relative(tmp_path, monkeypatch):
    conf = tmp_path / "config.yaml"
    conf.write_text("workspace: data\n")
    monkeypatch.chdir("/")
    assert load_settings(conf, environ={}).workspace == tmp_path / "data"


@pytest.mark.parametrize(
    "content",
    [
        "authorities: [CISO]",
        "ingestion: {page_size: 5001}",
        "ingestion: {retries: true}",
        "paths: {raw: ../escape}",
        "timezone: UTC",
        "unknown: value",
        "[]",
    ],
)
def test_invalid_configuration_fails(tmp_path, content):
    conf = tmp_path / "config.yaml"
    conf.write_text(content)
    with pytest.raises(ValueError):
        load_settings(conf, environ={})


def test_symlink_escape_rejected(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "raw").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="outside"):
        load_settings(workspace=workspace, environ={})


def test_installed_cli_outside_checkout(tmp_path):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "california_grid.cli",
            "--workspace",
            str(tmp_path / "work"),
            "config",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["workspace"] == str(tmp_path / "work")


def test_cli_does_not_echo_database_credentials(tmp_path, capsys):
    conf = tmp_path / "bad.yaml"
    conf.write_text("unknown: password-should-not-escape")
    assert main(["--config", str(conf), "config"]) == 1
    assert "password-should-not-escape" not in capsys.readouterr().err
