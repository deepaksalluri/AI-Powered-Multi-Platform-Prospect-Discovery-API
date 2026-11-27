"""Indexed search adapter; not an official Threads API."""
LABEL = 'Threads'
DOMAINS = ['threads.net', 'threads.com']

async def search_index(client, settings, query):
    from app.services.search_service import tavily_group
    return await tavily_group(client, settings, query, LABEL, DOMAINS)
