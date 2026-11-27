"""Indexed search adapter; not an official LinkedIn API."""
LABEL = 'LinkedIn'
DOMAINS = ['linkedin.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)
