"""YouTube adapter configuration: indexed search plus optional official API."""
LABEL = 'YouTube indexed'
DOMAINS = ['youtube.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)

import httpx
from app.utils.validators import profile_url

async def youtube_search(client, s, query):
    from app.services.search_service import Candidate
    try:
        # Google API key is sent in header, not URL.
        res = await client.get('https://www.googleapis.com/youtube/v3/search', headers={'x-goog-api-key':s.youtube_key},
             params={'part':'snippet', 'type':'channel', 'q':query, 'maxResults':5})
        if res.status_code != 200:
            return [], f'unavailable: HTTP {res.status_code}'
        items = []
        for x in res.json().get('items', [])[:5]:
            ident = x.get('id', {}).get('channelId', '')
            parsed = profile_url('https://www.youtube.com/channel/' + ident)
            snippet = x.get('snippet', {})
            if parsed and isinstance(snippet.get('title'), str) and isinstance(snippet.get('description'), str):
                items.append(Candidate(*parsed, snippet['title'][:300], snippet['description'][:1000], 'YouTube API'))
        return items, 'ok: official channel search; identity and relevance unverified'
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return [], 'unavailable: network or invalid provider response'

