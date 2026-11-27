"""
Extract explicitly published contacts from retrieved
profile text. Contact ownership is not verified.
"""

import re

import phonenumbers

from app.platforms.whatsapp import observed_whatsapp
from app.schemas import Link


EMAIL = re.compile(
    r"(?<![\w.+-])"
    r"[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}"
    r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}"
    r"(?![\w.-])"
)

URL = re.compile(
    r"https://(?:"
    r"wa\.me/\+?[1-9][0-9]{7,14}"
    r"|"
    r"api\.whatsapp\.com/send\?phone="
    r"\+?[1-9][0-9]{7,14}"
    r")"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)

CONTEXT = re.compile(
    r"\b(?:"
    r"my|our|contact me|contact us|"
    r"reach me|reach us|"
    r"business inquiries|business enquiries"
    r")\b",
    re.IGNORECASE,
)


def extract_contacts(
    text,
    source_url=None,
):
    links = []
    seen = set()

    for line in text.splitlines()[:300]:
        if (
            len(line) > 1000
            or not CONTEXT.search(line)
        ):
            continue

        for email in EMAIL.findall(line):
            local, domain = email.rsplit("@", 1)
            labels = domain.split(".")

            if (
                ".." in email
                or local.startswith(".")
                or local.endswith(".")
                or any(
                    not label
                    or label.startswith("-")
                    or label.endswith("-")
                    for label in labels
                )
            ):
                continue

            link = "mailto:" + email

            if link not in seen:
                links.append(
                    Link(
                        platform="Email",
                        link=link,
                        source_url=source_url,
                    )
                )

                seen.add(link)

        for raw in URL.findall(line):
            link = observed_whatsapp(raw)

            if link and link.casefold() not in seen:
                links.append(
                    Link(
                        platform="WhatsApp",
                        link=link,
                        source_url=source_url,
                    )
                )

                seen.add(link.casefold())

        if re.search(
            r"\b(?:phone|call|tel|telephone)\b",
            line,
            re.IGNORECASE,
        ):
            for match in phonenumbers.PhoneNumberMatcher(
                line,
                None,
            ):
                if (
                    not match.raw_string.strip().startswith("+")
                    or not phonenumbers.is_valid_number(
                        match.number
                    )
                ):
                    continue

                number = phonenumbers.format_number(
                    match.number,
                    phonenumbers.PhoneNumberFormat.E164,
                )

                link = "tel:" + number

                if link not in seen:
                    links.append(
                        Link(
                            platform="Phone",
                            link=link,
                            source_url=source_url,
                        )
                    )

                    seen.add(link)

        if len(links) >= 10:
            break

    return links[:10]