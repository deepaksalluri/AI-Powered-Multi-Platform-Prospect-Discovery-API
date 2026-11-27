"""Conservative string normalization for source matching."""
import re

def normalize_text(value: str) -> str:
    return re.sub(r'\s+', ' ', value).strip().casefold()
