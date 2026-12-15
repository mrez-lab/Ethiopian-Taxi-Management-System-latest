"""Management command to expire timed-out dispatch offers."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.dispatch.services import expire_stale_dispatch_offers
from apps.organizations.models import TaxiCompany


class Command(BaseCommand):
    help = "Expire OFFERED dispatch assignments past expires_at and release locked drivers/bookings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--company-code",
            type=str,
            default="",
            help="Optional company code to scope expiration to a single taxi company.",
        )

    def handle(self, *args, **options):
        company = None
        company_code = (options.get("company_code") or "").strip()
        if company_code:
            company = TaxiCompany.objects.filter(code__iexact=company_code).first()
            if company is None:
                self.stderr.write(self.style.ERROR(f"Company with code '{company_code}' not found."))
                return
        expired_count = expire_stale_dispatch_offers(company=company)
        self.stdout.write(self.style.SUCCESS(f"Expired {expired_count} stale dispatch offer(s)."))
