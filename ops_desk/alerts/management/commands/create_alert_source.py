"""Create an alert source in one environment and print its bearer token once."""

from __future__ import annotations

from argparse import ArgumentParser

from django.conf import settings
from django.core.management.base import BaseCommand
from django.urls import reverse

from ops_desk.alerts.sources import create_alert_source
from ops_desk.setup_commands import find_environment, write_next_step
from ops_desk.tenancy.identity import CommandLine

ACTOR = CommandLine("create_alert_source")


class Command(BaseCommand):
    """`manage.py create_alert_source --organization ORG --environment ENV --name NAME`."""

    help = "Create an alert source and print its bearer token. The token is shown only once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--organization", required=True, help="Organization slug.")
        parser.add_argument("--environment", required=True, help="Environment slug.")
        parser.add_argument("--name", required=True, help="A name for the sender.")

    def handle(self, *args: object, **options: str) -> None:
        environment = find_environment(ACTOR, options["organization"], options["environment"])
        source, token = create_alert_source(ACTOR, environment, options["name"])
        self.stdout.write(f"Created alert source {source.pk} in {environment}.")
        self.stdout.write("Store this bearer token now. It is not shown again:")
        self.stdout.write(token)
        webhook_url = f"{settings.CORE_URL}{reverse('alertmanager-webhook')}"
        write_next_step(
            self.stdout,
            f"point Alertmanager's webhook at {webhook_url} with this token as its bearer token.",
        )
