"""Validate observed WhatsApp links; never manufacture one from a phone number."""
from urllib.parse import urlsplit, parse_qs
import re
import phonenumbers

def observed_whatsapp(raw: str):
    try:
        p = urlsplit(raw)
        host = (p.hostname or '').lower()
        if p.scheme != 'https' or p.username or p.password or p.port not in (None,443):
            return None
        if host in {'wa.me', 'www.wa.me'}:
            number = p.path.strip('/')
        elif host == 'api.whatsapp.com' and p.path == '/send':
            number = parse_qs(p.query).get('phone', [''])[0]
        else:
            return None
        if not re.fullmatch(r'\+?[1-9][0-9]{7,14}', number):
            return None
        parsed = phonenumbers.parse('+' + number.lstrip('+'), None)
        if not phonenumbers.is_valid_number(parsed):
            return None
        # Preserve the observed link; do not create a new contact endpoint.
        return raw
    except (ValueError, phonenumbers.NumberParseException):
        return None
