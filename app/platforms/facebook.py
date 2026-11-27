"""Indexed search adapter; not an official Facebook API."""
LABEL = 'Facebook'
DOMAINS = ['facebook.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)
