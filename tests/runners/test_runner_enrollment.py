"""`python -m runner enroll` generates its key locally and enrolls over HTTP with the core."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.tenancy.models import Environment
from runner import enrollment
from runner.__main__ import TOKEN_VARIABLE
from runner.__main__ import main as runner_main
from runner.credentials import load_credentials
from runner_protocol.signing import hello_signature_is_valid, public_key_text, sign_hello


def issue_token(client: Client, user: User) -> str:
    client.force_login(user)
    response = client.post(
        "/api/runners/enrollment-tokens/",
        {"environment": "staging"},
        content_type="application/json",
    )
    return response.json()["token"]


@pytest.mark.django_db(transaction=True)
def test_runner_enrolls_and_keeps_its_private_key_on_the_host(
    live_server: object, client: Client, staging: Environment, staging_user: User, tmp_path: Path
) -> None:
    token = issue_token(client, staging_user)

    credentials = enrollment.enroll(live_server.url, token, tmp_path, name="ops-1")

    key_mode = stat.S_IMODE((tmp_path / "private_key.pem").stat().st_mode)
    assert key_mode == 0o600
    loaded = load_credentials(tmp_path)
    assert (loaded.runner_id, loaded.core_url) == (credentials.runner_id, live_server.url)
    assert public_key_text(loaded.private_key) == public_key_text(credentials.private_key)
    runners = client.get("/api/runners/").json()["runners"]
    assert [runner["id"] for runner in runners] == [credentials.runner_id]
    signature = sign_hello(credentials.private_key, "nonce", credentials.runner_id, 1)
    stored_key = runners[0]["public_key"]
    assert hello_signature_is_valid(stored_key, signature, "nonce", credentials.runner_id, 1)


@pytest.mark.django_db(transaction=True)
def test_refused_enrollment_raises_with_the_core_reason(
    live_server: object, staging: Environment, tmp_path: Path
) -> None:
    with pytest.raises(enrollment.EnrollmentFailedError, match="invalid, used, or expired"):
        enrollment.enroll(live_server.url, "wrong-token", tmp_path, name="ops-1")

    assert not (tmp_path / "runner.json").exists()


def test_enrolling_twice_into_one_home_is_refused(tmp_path: Path) -> None:
    (tmp_path / "private_key.pem").write_text("existing key")

    with pytest.raises(enrollment.EnrollmentFailedError, match="already holds a key"):
        enrollment.enroll("http://core.invalid", "token", tmp_path, name="ops-1")


@pytest.mark.django_db(transaction=True)
def test_enroll_command_reads_the_token_from_the_environment(
    live_server: object,
    client: Client,
    staging: Environment,
    staging_user: User,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(TOKEN_VARIABLE, issue_token(client, staging_user))
    arguments = ["--home", str(tmp_path), "enroll", "--core-url", live_server.url]

    exit_code = runner_main([*arguments, "--name", "ops-1"])

    assert exit_code == 0
    assert load_credentials(tmp_path).core_url == live_server.url


def test_enroll_command_without_a_token_names_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv(TOKEN_VARIABLE, raising=False)
    arguments = ["--home", str(tmp_path), "enroll", "--core-url", "http://core.invalid"]

    exit_code = runner_main([*arguments, "--name", "ops-1"])

    assert exit_code == 1
    assert TOKEN_VARIABLE in caplog.text
    assert not (tmp_path / "private_key.pem").exists()
