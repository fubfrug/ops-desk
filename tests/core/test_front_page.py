"""`/` sends people to the alert list, which sends a signed-out visitor to sign in first."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client


@pytest.mark.django_db
def test_front_page_sends_a_signed_out_visitor_to_sign_in(client: Client) -> None:
    response = client.get("/", follow=True)

    assert response.redirect_chain[-1][0] == "/accounts/login/?next=/alerts/"
    assert response.status_code == 200


def test_front_page_opens_the_alert_list_after_sign_in(client: Client, staging_user: User) -> None:
    client.force_login(staging_user)

    response = client.get("/", follow=True)

    assert response.redirect_chain == [("/alerts/", 302)]
    assert response.status_code == 200
