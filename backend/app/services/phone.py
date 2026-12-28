"""Phone-number helpers shared by the WhatsApp and SMS senders."""
from __future__ import annotations

import re

DEFAULT_COUNTRY_CODE = "91"  # India


def to_e164_digits(number: str | None) -> str | None:
    """Return the number as country code + digits (no '+'), e.g. '919876543210'.

    Accepts '9876543210', '09876543210', '+91 98765 43210', 'whatsapp:+91…'.
    A bare 10-digit number is treated as Indian. Returns None when unusable.
    """
    if not number:
        return None
    raw = number.strip()
    if raw.lower().startswith("whatsapp:"):
        raw = raw.split(":", 1)[1]
    has_plus = raw.startswith("+")
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    if not has_plus:
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10:
            digits = DEFAULT_COUNTRY_CODE + digits
    if len(digits) < 8 or len(digits) > 15:
        return None
    return digits


def to_e164(number: str | None) -> str | None:
    """Same as :func:`to_e164_digits` but with a leading '+'."""
    digits = to_e164_digits(number)
    return f"+{digits}" if digits else None
