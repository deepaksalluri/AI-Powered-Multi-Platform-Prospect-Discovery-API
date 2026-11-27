import re
from urllib.parse import unquote, urlsplit


RE_USER = re.compile(
    r"^[A-Za-z0-9._-]{1,100}$"
)

RE_CHANNEL = re.compile(
    r"^UC[A-Za-z0-9_-]{22}$"
)

RESERVED = {
    "search",
    "explore",
    "about",
    "help",
    "login",
    "signup",
    "accounts",
    "account",
    "reel",
    "reels",
    "p",
    "posts",
    "post",
    "watch",
    "videos",
    "shorts",
    "hashtag",
    "settings",
    "home",
    "share",
    "pages",
    "groups",
    "events",
    "people",
    "intent",
    "i",
    "status",
    "stories",
    "directory",
    "privacy",
    "terms",
    "feed",
    "channel",
}


def profile_url(raw: str):
    if (
        not isinstance(raw, str)
        or len(raw) > 2048
        or any(ord(character) < 33 for character in raw)
    ):
        return None

    try:
        parsed_url = urlsplit(raw)

        host = (
            parsed_url.hostname or ""
        ).lower().rstrip(".")

        if (
            parsed_url.scheme != "https"
            or parsed_url.username
            or parsed_url.password
            or parsed_url.port not in (None, 443)
        ):
            return None

        if (
            "%" in parsed_url.path
            or "\\" in parsed_url.path
            or "//" in parsed_url.path
        ):
            return None

        parts = [
            unquote(part)
            for part in parsed_url.path.strip("/").split("/")
            if part
        ]

    except (ValueError, TypeError):
        return None

    if any(part in {".", ".."} for part in parts):
        return None

    platform = None

    if (
        host in {"www.linkedin.com", "linkedin.com"}
        and len(parts) == 2
        and parts[0] in {"in", "company"}
        and RE_USER.fullmatch(parts[1])
    ):
        platform = "LinkedIn"

    elif (
        host in {
            "x.com",
            "www.x.com",
            "twitter.com",
            "www.twitter.com",
        }
        and len(parts) == 1
        and RE_USER.fullmatch(parts[0])
        and parts[0].lower() not in RESERVED
    ):
        platform = "X"

    elif (
        host in {
            "www.instagram.com",
            "instagram.com",
        }
        and len(parts) == 1
        and RE_USER.fullmatch(parts[0])
        and parts[0].lower() not in RESERVED
    ):
        platform = "Instagram"

    elif (
        host in {
            "www.threads.net",
            "threads.net",
            "www.threads.com",
            "threads.com",
        }
        and len(parts) == 1
        and parts[0].startswith("@")
        and RE_USER.fullmatch(parts[0][1:])
    ):
        platform = "Threads"

    elif (
        host in {
            "www.facebook.com",
            "facebook.com",
        }
        and len(parts) == 1
        and RE_USER.fullmatch(parts[0])
        and parts[0].lower() not in RESERVED
    ):
        platform = "Facebook"

    elif (
        host in {
            "www.youtube.com",
            "youtube.com",
        }
        and (
            (
                len(parts) == 1
                and parts[0].startswith("@")
                and RE_USER.fullmatch(parts[0][1:])
            )
            or (
                len(parts) == 2
                and parts[0] == "channel"
                and RE_CHANNEL.fullmatch(parts[1])
            )
        )
    ):
        platform = "YouTube"

    if not platform:
        return None

    canonical_hosts = {
        "LinkedIn": "www.linkedin.com",
        "X": "x.com",
        "Instagram": "www.instagram.com",
        "Threads": "www.threads.net",
        "Facebook": "www.facebook.com",
        "YouTube": "www.youtube.com",
    }

    canonical_url = (
        "https://"
        + canonical_hosts[platform]
        + "/"
        + "/".join(parts)
    )

    return platform, canonical_url


def literal_quote(quote, text):
    return bool(
        quote
        and len(quote.strip()) >= 3
        and quote.casefold().strip() in text.casefold()
    )


def profile_key(raw: str) -> str | None:
    """
    Canonicalize the host while preserving
    case-sensitive path and identifier bytes.
    """

    parsed = profile_url(raw)

    return parsed[1] if parsed else None