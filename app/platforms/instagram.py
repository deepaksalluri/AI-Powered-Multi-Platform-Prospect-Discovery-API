"""Indexed search adapter; not an official Instagram API."""
LABEL = 'Instagram'
DOMAINS = ['instagram.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)
