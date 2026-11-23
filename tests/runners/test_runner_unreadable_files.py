"""The runner stops with one clear line, not a traceback, when it cannot read a config file."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from runner.__main__ import main
from runner.credentials import create_private_key, save_identity

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads every file, so the file cannot be made unreadable"
)


def unreadable(path: Path) -> Path:
    path.write_text("")
    path.chmod(0)
    return path


def test_an_unreadable_credentials_file_stops_the_runner_with_the_fix(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    create_private_key(tmp_path)
    save_identity(tmp_path, "12", "http://core.test")
    credentials_file = unreadable(tmp_path / "held_credentials.toml")

    with caplog.at_level(logging.CRITICAL, logger="runner"):
        exit_code = main(
            ["--home", str(tmp_path), "run", "--credentials-file", str(credentials_file)]
        )

    assert exit_code == 1
    [record] = caplog.records
    assert str(credentials_file) in record.getMessage()
    assert f"chown {os.getuid()}" in record.getMessage()
    assert record.exc_info is None
