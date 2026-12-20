"""Payment provider abstraction.

Ovelo never holds money and has no wallet: a regulated external provider processes payments; we store only the
provider's reference and status. Card data never touches our servers (the buyer pays on the provider's page/app).

Providers:
- manual: offline payments (cash on delivery / bank transfer / UPI to seller). The seller records the external
  reference when they receive payment.
- sandbox: local test provider that simulates a hosted checkout and signed webhooks (development and tests only).
A real provider (e.g. a licensed payment aggregator) implements the same `PaymentProvider` interface."""
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.core.config import settings
from app.core.errors import DomainError


@dataclass
class ProviderPayment:
    provider_reference: str
    status: str  # created | pending | succeeded | failed
    checkout_url: str | None
    metadata: dict


class PaymentProvider(Protocol):
    name: str

    def create_payment(self, *, amount: Decimal, currency: str, order_number: str, idempotency_key: str,
                       method: str | None) -> ProviderPayment: ...

    def verify_webhook(self, body: bytes, signature: str | None) -> dict: ...

    def refund(self, provider_reference: str, amount: Decimal) -> str: ...


class ManualProvider:
    name = "manual"

    def create_payment(self, *, amount, currency, order_number, idempotency_key, method):
        return ProviderPayment(provider_reference=f"manual-{order_number}-{secrets.token_hex(4)}", status="pending",
                               checkout_url=None, metadata={"method": method or "cash_on_delivery",
                                                            "note": "Pay the seller directly; seller confirms receipt."})

    def verify_webhook(self, body, signature):
        raise DomainError("Manual provider has no webhooks", status_code=400)

    def refund(self, provider_reference, amount):
        return f"manual-refund-{secrets.token_hex(4)}"


class SandboxProvider:
    """Simulated hosted-checkout provider with HMAC-signed webhooks. Not for production."""

    name = "sandbox"

    def __init__(self, secret: str):
        self.secret = secret or "sandbox-secret"

    def sign(self, body: bytes) -> str:
        return hmac.new(self.secret.encode(), body, hashlib.sha256).hexdigest()

    def create_payment(self, *, amount, currency, order_number, idempotency_key, method):
        ref = "sbx_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:20]  # provider-side idempotency
        return ProviderPayment(provider_reference=ref, status="created",
                               checkout_url=f"/payments/sandbox-checkout?ref={ref}",
                               metadata={"sandbox": True, "method": method or "upi"})

    def verify_webhook(self, body, signature):
        if not signature or not hmac.compare_digest(self.sign(body), signature):
            raise DomainError("Invalid webhook signature", "bad_signature", 401)
        return json.loads(body)

    def refund(self, provider_reference, amount):
        return "sbx_refund_" + secrets.token_hex(6)


def get_payment_provider(name: str | None = None) -> PaymentProvider:
    name = name or settings.PAYMENT_PROVIDER
    if name == "manual":
        return ManualProvider()
    if name == "sandbox":
        if settings.is_production:
            raise DomainError("Sandbox payments are disabled in production")
        return SandboxProvider(settings.PAYMENT_WEBHOOK_SECRET)
    raise DomainError(f"Payment provider '{name}' is not configured")


AVAILABLE_PROVIDERS = ("manual", "sandbox")
