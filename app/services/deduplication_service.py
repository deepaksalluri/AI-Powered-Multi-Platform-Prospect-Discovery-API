"""Conservative deduplication: merge only profiles with reciprocal public self-links."""
import re
from app.utils.validators import profile_url

LINK = re.compile(r'https://[^\s<>"\]\[()]+', re.IGNORECASE)
# Require an explicit self-reference on the same line, not a generic promoted link.
SELF = re.compile(r'\b(?:my|our|official|follow me on|follow us on)\b', re.IGNORECASE)

def reciprocal_targets(content):
    found = set()
    for line in content.splitlines():
        if not SELF.search(line):
            continue
        for match in LINK.findall(line):
            parsed = profile_url(match.rstrip('.,;'))
            if parsed:
                found.add(parsed[1].casefold())
    return found

def consolidate(prospects, evidence_by_url):
    """Merge reciprocal pairs only; preserve separate entries if either side is missing."""
    out = []
    used = set()
    for i, p in enumerate(prospects):
        if i in used:
            continue
        key = p.social_link[0].link.casefold()
        targets = reciprocal_targets(evidence_by_url.get(key, ''))
        for j in range(i+1, len(prospects)):
            if j in used:
                continue
            q = prospects[j]
            other = q.social_link[0].link.casefold()
            if other in targets and key in reciprocal_targets(evidence_by_url.get(other, '')):
                # Reciprocal links are evidence of association, not proof of identity.
                existing = {(x.platform, x.link.casefold()) for x in p.social_link}
                p.social_link.extend(x for x in q.social_link if (x.platform, x.link.casefold()) not in existing)
                p.association_sources.append(q.source_url)
                used.add(j)
        used.add(i)
        out.append(p)
    return out
