"""Management command to purge historical DriverLocation pings per retention policy."""
from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.drivers.models import DriverLocation


class Command(BaseCommand):
    help = "Delete DriverLocation GPS pings older than the configured retention period."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=30,
            help="Retain GPS pings recorded within this many days (default: 30).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many rows would be deleted without deleting them.",
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days < 1:
            raise CommandError("--days must be at least 1.")
        cutoff = timezone.now() - timedelta(days=days)
        qs = DriverLocation.objects.filter(recorded_at__lt=cutoff)
        if options["dry_run"]:
            count = qs.count()
            self.stdout.write(f"[DRY RUN] Would purge {count} DriverLocation ping(s) older than {days} day(s).")
            return
        deleted_count, _ = qs.delete()
        self.stdout.write(
            self.style.SUCCESS(f"Purged {deleted_count} DriverLocation ping(s) older than {days} day(s).")
        )
