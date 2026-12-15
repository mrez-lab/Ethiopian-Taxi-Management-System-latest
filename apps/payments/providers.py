"""Provider-neutral Ethiopian payment adapter architecture (cash + dev-only mock)."""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError


@dataclass(frozen=True)
class ProviderChargeResult:
    succeeded: bool
    external_reference: str
    failure_reason: str = ""


class BasePaymentProvider(ABC):
    """Interface for payment providers. Real Ethiopian providers require verified API & legal onboarding."""

    provider_name: str = "base"

    @abstractmethod
    def charge(self, *, amount_etb: Decimal, idempotency_key: str, metadata: dict | None = None) -> ProviderChargeResult:
        raise NotImplementedError

    @abstractmethod
    def refund(self, *, original_reference: str, amount_etb: Decimal, idempotency_key: str) -> ProviderChargeResult:
        raise NotImplementedError


class CashPaymentProvider(BasePaymentProvider):
    provider_name = "cash"

    def charge(self, *, amount_etb: Decimal, idempotency_key: str, metadata: dict | None = None) -> ProviderChargeResult:
        return ProviderChargeResult(succeeded=True, external_reference=f"CASH-{uuid.uuid4().hex[:10].upper()}")

    def refund(self, *, original_reference: str, amount_etb: Decimal, idempotency_key: str) -> ProviderChargeResult:
        return ProviderChargeResult(succeeded=True, external_reference=f"CASH-REF-{uuid.uuid4().hex[:8].upper()}")


class MockElectronicPaymentProvider(BasePaymentProvider):
    """
    Development/testing mock provider only.
    Deterministic failure trigger: pass metadata={'simulate_failure': True}.
    """

    provider_name = "mock_electronic_dev_only"

    def _ensure_enabled(self) -> None:
        if not getattr(settings, "ENABLE_MOCK_PAYMENT_PROVIDER_DEV_ONLY", False):
            raise ValidationError("Mock electronic payment provider is disabled in this environment.")

    def charge(self, *, amount_etb: Decimal, idempotency_key: str, metadata: dict | None = None) -> ProviderChargeResult:
        self._ensure_enabled()
        if metadata and metadata.get("simulate_failure"):
            return ProviderChargeResult(
                succeeded=False,
                external_reference=f"MOCK-FAIL-{uuid.uuid4().hex[:8].upper()}",
                failure_reason=str(metadata.get("failure_reason", "Simulated provider decline")),
            )
        return ProviderChargeResult(succeeded=True, external_reference=f"MOCK-OK-{uuid.uuid4().hex[:10].upper()}")

    def refund(self, *, original_reference: str, amount_etb: Decimal, idempotency_key: str) -> ProviderChargeResult:
        self._ensure_enabled()
        return ProviderChargeResult(succeeded=True, external_reference=f"MOCK-REF-{uuid.uuid4().hex[:8].upper()}")


def get_payment_provider(method: str) -> BasePaymentProvider:
    if method == "CASH":
        return CashPaymentProvider()
    if method == "MOCK_ELECTRONIC":
        return MockElectronicPaymentProvider()
    raise ValidationError(
        "No live Ethiopian electronic payment provider is configured. "
        "Verify provider API documentation, business eligibility, and commercial terms before integrating."
    )
