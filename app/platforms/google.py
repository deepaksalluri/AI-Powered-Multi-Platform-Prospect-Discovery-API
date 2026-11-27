"""Optional Google Custom Search API, restricted to existing eligible customers."""
API_URL = 'https://www.googleapis.com/customsearch/v1'

import httpx
from app.utils.validators import profile_url

async def google_search(client, s, query):
    from app.services.search_service import Candidate
    try:
        res = await client.get(API_URL, headers={'x-goog-api-key':s.google_key},
                               params={'cx': s.google_engine, 'q':query, 'num':10})
        if res.status_code != 200:
            return [], f'unavailable: HTTP {res.status_code}'
        found = []
        for item in res.json().get('items', [])[:10]:
            p = profile_url(item.get('link', ''))
            if p and isinstance(item.get('title'), str) and isinstance(item.get('snippet'), str):
                found.append(Candidate(*p, item['title'][:300], item['snippet'][:1000], 'Google Custom Search'))
        return found, 'ok: indexed results; not independently verified'
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return [], 'unavailable: network or invalid provider response'

