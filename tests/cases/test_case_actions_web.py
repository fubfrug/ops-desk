"""The operator comments on and resolves a case from the case page, and sees its timeline."""

from __future__ import annotations

from alertmanager_payloads import alert, open_case, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.cases.lifecycle import transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import EnvironmentRole, Role


def case_page(client: Client, case_id: int) -> str:
    response = client.get(f"/cases/{case_id}/")
    assert response.status_code == 200
    return response.content.decode()


def test_case_page_shows_comments_and_state_changes(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    post_webhook(client, webhook_body(alert(status="resolved")), staging_source_token)
    client.force_login(staging_user)
    client.post(f"/api/cases/{case_id}/resolve/")

    page = case_page(client, case_id)

    assert "recovered" in page
    assert "staging alertmanager" in page
    assert "open → resolved" in page


def test_comment_form_adds_a_comment_and_returns_to_the_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(staging_user)

    response = client.post(f"/cases/{case_id}/comments/", {"body": "Restarted postgres."})

    assert response.status_code == 302
    assert response["Location"] == f"/cases/{case_id}/"
    page = case_page(client, case_id)
    assert "Restarted postgres." in page
    assert "stella" in page


def test_empty_comment_form_shows_an_error(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(staging_user)

    response = client.post(f"/cases/{case_id}/comments/", {"body": "  "})

    assert response.status_code == 400
    assert "needs text" in response.content.decode()


def test_resolve_button_resolves_the_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(staging_user)

    response = client.post(f"/cases/{case_id}/resolve/")

    assert response.status_code == 302
    assert client.get(f"/api/cases/{case_id}/").json()["state"] == "resolved"


def test_refused_resolve_shows_why(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    transition(Case.objects.get(pk=case_id), CaseState.TRIAGING, UserIdentity(staging_user))
    client.force_login(staging_user)

    response = client.post(f"/cases/{case_id}/resolve/")

    assert response.status_code == 409
    assert "may not move from triaging to resolved" in response.content.decode()


def test_viewer_sees_no_forms_and_is_refused(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    EnvironmentRole.objects.filter(user=staging_user).update(role=Role.VIEWER)
    client.force_login(staging_user)

    page = case_page(client, case_id)
    commented = client.post(f"/cases/{case_id}/comments/", {"body": "hello"})
    resolved = client.post(f"/cases/{case_id}/resolve/")

    assert f"/cases/{case_id}/comments/" not in page
    assert f"/cases/{case_id}/resolve/" not in page
    assert (commented.status_code, resolved.status_code) == (403, 403)


def test_other_environment_case_actions_are_not_found(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(production_user)

    commented = client.post(f"/cases/{case_id}/comments/", {"body": "hello"})
    resolved = client.post(f"/cases/{case_id}/resolve/")

    assert (commented.status_code, resolved.status_code) == (404, 404)
