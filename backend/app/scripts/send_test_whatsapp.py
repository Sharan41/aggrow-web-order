"""Send one WhatsApp test message using the settings in backend/.env.

Examples (run from the backend folder):

  # 1. Smoke test with Meta's pre-approved template (works on the free test number)
  python -m app.scripts.send_test_whatsapp 9876543210 --hello

  # 2. One of our own templates, with sample values for each {{n}}
  python -m app.scripts.send_test_whatsapp 9876543210 --event order_submitted

  # 3. Any template by name with explicit values
  python -m app.scripts.send_test_whatsapp 9876543210 --template order_new_for_review \
      --param 125 --param "Madurai Branch" --param "AG Grow · 12 products · 40 units"
"""
from __future__ import annotations

import argparse
import sys

from app.core.config import get_settings
from app.services import meta_whatsapp
from app.services.mobile_alerts import TEMPLATES
from app.services.phone import to_e164_digits

SAMPLE_VALUES = {
    "order no": "125",
    "branch / customer": "Madurai Branch",
    "summary": "AG Grow · 12 products · 40 units",
    "head office user": "Megala",
    "admin user": "Keertii",
    "rejected by": "Head Office",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("number", help="Recipient mobile, e.g. 9876543210 or +919876543210")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--hello", action="store_true", help="Send Meta's hello_world template")
    g.add_argument("--event", choices=sorted(TEMPLATES), help="Send the template used for this event, with sample values")
    g.add_argument("--template", help="Template name as approved in WhatsApp Manager")
    ap.add_argument("--param", action="append", default=[], help="Value for {{1}}, {{2}}, … (repeat)")
    ap.add_argument("--lang", help="Template language code (default from META_WA_TEMPLATE_LANG)")
    args = ap.parse_args(argv)

    s = get_settings()
    if not meta_whatsapp.is_configured():
        print("✗ META_WA_ACCESS_TOKEN and META_WA_PHONE_NUMBER_ID must be set in backend/.env")
        return 2
    digits = to_e164_digits(args.number)
    if not digits:
        print(f"✗ Not a valid mobile number: {args.number}")
        return 2

    if args.hello:
        template, params, lang = "hello_world", [], "en_US"
    elif args.event:
        spec = TEMPLATES[args.event]
        template = spec["template"]
        params = args.param or [SAMPLE_VALUES.get(p, p) for p in spec["params"]]
        lang = args.lang
    else:
        template, params, lang = args.template, args.param, args.lang

    print(f"→ Sending '{template}' to +{digits} via phone number id {s.META_WA_PHONE_NUMBER_ID} …")
    res = meta_whatsapp.send_template(digits, template, params, lang=lang)
    if res.ok:
        print(f"✓ Accepted by WhatsApp. Message id: {res.message_id}")
        print("  (If it doesn't arrive, check the number is added as a test recipient / has WhatsApp.)")
        return 0
    print(f"✗ Failed [{res.error_code}]: {res.error}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
