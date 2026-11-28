"""Fail-closed, owner-configured delivery and COD policy."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from django.conf import settings
from django.core.exceptions import ValidationError


PIN_PATTERN = re.compile(r'[1-9][0-9]{5}\Z', re.ASCII)


def normalize_pin(value):
    value = str(value or '').strip()
    if not PIN_PATTERN.fullmatch(value):
        raise ValidationError('Enter a valid six-digit Indian PIN code.')
    return value


def _money(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount >= 0 else None


@dataclass(frozen=True)
class DeliveryQuote:
    postal_code: str = ''
    configured: bool = False
    serviceable: bool = False
    cod_allowed: bool = False
    shipping: Decimal | None = None
    free_shipping_threshold: Decimal | None = None
    message: str = 'Enter and review a delivery PIN code before placing your order.'
    policy_digest: str = ''

    @property
    def snapshot(self):
        return [self.postal_code, self.serviceable, self.cod_allowed,
                str(self.shipping) if self.shipping is not None else None,
                str(self.free_shipping_threshold) if self.free_shipping_threshold is not None else None,
                self.policy_digest]


def quote_delivery(postal_code, subtotal):
    raw = str(postal_code or '').strip()
    if not raw:
        return DeliveryQuote()
    try:
        pin = normalize_pin(raw)
    except ValidationError:
        return DeliveryQuote(postal_code=raw, message='Enter a valid six-digit Indian PIN code.')
    policy = getattr(settings, 'SURYAVETS_DELIVERY_POLICY', {}) or {}
    rule = policy.get(pin)
    if not isinstance(rule, dict) or rule.get('delivery_enabled') is not True:
        return DeliveryQuote(postal_code=pin, configured=isinstance(rule, dict),
            message='Delivery is not currently configured for this PIN code. No order has been placed.')
    fee = _money(rule.get('shipping_fee'))
    threshold = _money(rule.get('free_shipping_threshold')) if rule.get('free_shipping_threshold') not in (None, '') else None
    if fee is None:
        return DeliveryQuote(postal_code=pin, configured=True,
            message='Delivery pricing for this PIN code is awaiting owner review. No order has been placed.')
    subtotal = Decimal(subtotal)
    shipping = Decimal('0.00') if threshold is not None and subtotal >= threshold else fee
    canonical = json.dumps(rule, sort_keys=True, separators=(',', ':'), default=str)
    return DeliveryQuote(postal_code=pin, configured=True, serviceable=True,
        cod_allowed=rule.get('cod_enabled') is True, shipping=shipping,
        free_shipping_threshold=threshold,
        message='Delivery is available for this PIN code.',
        policy_digest=hashlib.sha256(canonical.encode()).hexdigest())
