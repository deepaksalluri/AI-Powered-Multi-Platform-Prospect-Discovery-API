"""Indexed search adapter; not an official X API."""
LABEL = 'X'
DOMAINS = ['x.com', 'twitter.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)
