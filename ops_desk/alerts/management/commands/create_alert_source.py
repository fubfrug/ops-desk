"""Create an alert source in one environment and print its bearer token once."""

from __future__ import annotations

from argparse import ArgumentParser

from django.core.management.base import BaseCommand, CommandError

from ops_desk.alerts.models import AlertSource
from ops_desk.tenancy.models import Environment


class Command(BaseCommand):
    """`manage.py create_alert_source --organization ORG --environment ENV --name NAME`."""

    help = "Create an alert source and print its bearer token. The token is shown only once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--organization", required=True, help="Organization slug.")
        parser.add_argument("--environment", required=True, help="Environment slug.")
        parser.add_argument("--name", required=True, help="A name for the sender.")

    def handle(self, *args: object, **options: str) -> None:
        try:
            environment = Environment.objects.get(
                organization__slug=options["organization"], slug=options["environment"]
            )
        except Environment.DoesNotExist as error:
            raise CommandError("No such organization and environment.") from error
        source, token = AlertSource.issue(environment=environment, name=options["name"])
        self.stdout.write(f"Created alert source {source.pk} in {environment}.")
        self.stdout.write("Store this bearer token now. It is not shown again:")
        self.stdout.write(token)
