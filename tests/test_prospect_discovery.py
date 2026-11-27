import asyncio
import pytest
import httpx
from fastapi.testclient import TestClient
from app.main import app
from app.schemas import Request, Decisions
from app.utils.validators import profile_url
from app.services.prospect_service import build_prospects
from app.services.search_service import Candidate, tavily_group, youtube_search, discover
from app.services.profile_extractor import VerifiedCandidate
from app.config import Settings


def cfg(**kwargs):
    d = dict(llm_provider='gemini', llm_key='test', llm_model='gemini-3.1-flash-lite', tavily_key='', youtube_key='', google_key='', google_engine='', app_key='')
    d.update(kwargs)
    return Settings(**d)

def candidate():
    return Candidate('LinkedIn', 'https://www.linkedin.com/in/jane-example', 'Jane Example | LinkedIn', 'Startup founder based in London UK.', 'Tavily')

def verified(c=None):
    c = c or candidate()
    return VerifiedCandidate(c, c.title + '\n' + c.snippet, 'Tavily public extract')

def decision(**changes):
    data = dict(index=0, relevant=True, name='Jane Example', name_quote='Jane Example', relevance_quote='Startup founder based in London UK', location='London', location_quote='London')
    data.update(changes)
    return Decisions.model_validate({'decisions':[data]})

@pytest.mark.parametrize('value', ['', '  ', 'a', 'x'*301, 'test\nuser'])
def test_invalid_queries(value):
    with pytest.raises(ValueError): Request(query=value)

@pytest.mark.parametrize('url', [
    'http://linkedin.com/in/jane', 'https://linkedin.com.evil.test/in/jane',
    'https://linkedin.com@evil.test/in/jane', 'https://evil.test@linkedin.com/in/jane',
    'https://linkedin.com:444/in/jane', 'https://linkedin.com/in/%2e%2e',
    'https://instagram.com/p/123', 'https://x.com/search?q=foo',
    'https://www.youtube.com/watch?v=anything', 'https://127.0.0.1/a',
    'https://facebook.com/groups/test', 'https://linkedin.com/in/jane/extra'])
def test_rejects_non_profiles(url): assert profile_url(url) is None

@pytest.mark.parametrize('url,platform', [
 ('https://www.linkedin.com/in/jane-test?trk=foo','LinkedIn'),
 ('https://www.instagram.com/example_1/','Instagram'),
 ('https://twitter.com/user_name','X'),
 ('https://www.youtube.com/@creator','YouTube'),
 ('https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv','YouTube'),
 ('https://www.threads.net/@creator','Threads'),
 ('https://www.facebook.com/example','Facebook')])
def test_profiles(url,platform): assert profile_url(url)[0] == platform

def test_only_source_strings_and_urls():
    result = build_prospects([verified()], decision())
    assert len(result) == 1 and result[0].name == 'Jane Example'
    assert result[0].social_link[0].link == candidate().url
    assert result[0].verification == 'provider_extracted_unverified_identity'

def test_rejects_invented_name(): assert not build_prospects([verified()], decision(name='John Doe',name_quote='John Doe'))
def test_rejects_invented_relevance(): assert not build_prospects([verified()], decision(relevance_quote='Made up proof'))
def test_drops_invented_location(): assert build_prospects([verified()], decision(location='Dubai', location_quote='Dubai'))[0].location is None
def test_rejects_invalid_index(): assert not build_prospects([verified()], decision(index=7))
def test_rejects_irrelevant(): assert not build_prospects([verified()], decision(relevant=False))
def test_never_merges_distinct_people_by_name():
    other = Candidate('LinkedIn','https://www.linkedin.com/in/another','Jane Example | LinkedIn','Startup founder in London','Tavily')
    dec = Decisions.model_validate({'decisions':[decision().decisions[0].model_dump(), decision(index=1,relevance_quote='Startup founder in London').decisions[0].model_dump()]})
    assert len(build_prospects([verified(),verified(other)],dec)) == 2

def test_duplicate_url_only_once():
    dec = Decisions.model_validate({'decisions':[decision().decisions[0].model_dump(), decision(index=1).decisions[0].model_dump()]})
    assert len(build_prospects([verified(),verified()],dec)) == 1

def test_missing_configuration(monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    monkeypatch.setenv('LLM_PROVIDER','gemini')
    monkeypatch.delenv('APP_API_KEY', raising=False)
    with TestClient(app) as client:
        assert client.post('/prospect-discovery',json={'query':'Startup founders in London UK'}).status_code == 503
        assert client.get('/docs').status_code == 200
        assert client.post('/prospect-discovery',json={'query':'  '}).status_code == 422

def test_api_key_auth(monkeypatch):
    monkeypatch.setenv('APP_API_KEY','a-secret-value')
    with TestClient(app) as client:
        assert client.post('/prospect-discovery',json={'query':'Startup founders in London'}).status_code == 401

def test_tavily_partial_failure_and_url_filter():
    async def handler(request):
        return httpx.Response(200, json={'results':[{'url':'https://www.linkedin.com/in/jane-example','title':'Jane Example','content':'Founder in London'}, {'url':'https://evil.test/a','title':'evil','content':'x'}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            items,status = await tavily_group(c,cfg(tavily_key='test'),'founder London','LinkedIn',['linkedin.com'])
            assert len(items)==1 and status.startswith('ok')
    asyncio.run(run())

def test_provider_failures_are_independent():
    async def handler(request):
        if 'tavily' in str(request.url): return httpx.Response(429,json={})
        return httpx.Response(200,json={'items':[]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            result,status,success = await discover(c,cfg(tavily_key='test',youtube_key='test'),'startup London')
            assert success and not result and status['YouTube API'].startswith('ok')
            assert '429' in status['Tavily LinkedIn']
    asyncio.run(run())

def test_route_full_pipeline_mocked(monkeypatch):
    from app.schemas import Intent
    import app.main as main
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TAVILY_API_KEY', 'fake')
    monkeypatch.setenv('LLM_PROVIDER', 'gemini')
    monkeypatch.delenv('APP_API_KEY', raising=False)
    async def understand(*a):
        return Intent.model_validate({'interest':'Startup', 'audience':'founders', 'location':{'city':'London','state':None,'country':'UK'},'target_type':'individual'})
    async def discover(*a): return [candidate()], {'Tavily LinkedIn':'ok: indexed results; not independently verified'}, True
    async def classify(*a): return decision()
    monkeypatch.setattr(main,'interpret',understand)
    monkeypatch.setattr(main,'discover',discover)
    monkeypatch.setattr(main,'assess',classify)
    async def extract(*a): return [verified()], {'Public profile extraction':'ok'}
    monkeypatch.setattr(main,'extract_profiles',extract)
    with TestClient(app) as client:
        response = client.post('/prospect-discovery',json={'query':'Startup founders in London UK'})
        assert response.status_code == 200
        body = response.json()
        assert body['total_prospects'] == len(body['prospects']) == 1
        assert body['source_status']['pipeline_candidates'] == '1'
        assert body['source_status']['pipeline_extracted'] == '1'
        assert body['source_status']['pipeline_assessed'] == '1'
        assert body['source_status']['pipeline_accepted_before_merge'] == '1'
        assert body['source_status']['pipeline_returned_after_merge'] == '1'
        assert body['prospects'][0]['social_link'][0]['platform'] == 'LinkedIn'
        assert body['prospects'][0]['verification'] == 'provider_extracted_unverified_identity'

def test_all_source_failure_is_not_fake_success(monkeypatch):
    from app.schemas import Intent
    import app.main as main
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TAVILY_API_KEY', 'fake')
    monkeypatch.setenv('LLM_PROVIDER', 'gemini')
    monkeypatch.delenv('APP_API_KEY', raising=False)
    async def understand(*a):
        return Intent.model_validate({'interest':None,'audience':'founders','location':{'city':None,'state':None,'country':None},'target_type':'individual'})
    async def discover(*a): return [], {'Tavily':'unavailable: HTTP 429'}, False
    monkeypatch.setattr(main,'interpret',understand)
    monkeypatch.setattr(main,'discover',discover)
    with TestClient(app) as client:
        r=client.post('/prospect-discovery',json={'query':'startup founders'})
        assert r.status_code == 503 and '429' in str(r.json())

def test_gemini_http_mock():
    from app.services.llm_service import understand
    async def handler(request):
        assert request.headers['x-goog-api-key'] == 'test'
        assert request.url.host == 'generativelanguage.googleapis.com'
        return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"interest":"football","audience":"football lovers","location":{"city":"Washington DC","state":null,"country":"USA"},"target_type":"individual"}'}]}}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            intent = await understand(c,cfg(),'Football lovers in Washington DC USA')
            assert intent.location.city == 'Washington DC'
    asyncio.run(run())

def test_groq_http_mock():
    from app.services.llm_service import understand
    async def handler(request):
        assert request.headers['authorization'] == 'Bearer test'
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'{"interest":"football","audience":"fans","location":{"city":null,"state":null,"country":null},"target_type":"individual"}'}}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            i = await understand(c,cfg(llm_provider='groq',llm_model='openai/gpt-oss-120b'),'football fans')
            assert i.interest == 'football'
    asyncio.run(run())

def test_llm_failure_sanitizes_body():
    from app.services.llm_service import understand, ProviderError
    async def handler(request): return httpx.Response(401,text='test-SECRET')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(ProviderError) as e: await understand(c,cfg(),'football fans')
            assert 'SECRET' not in str(e.value)
    asyncio.run(run())

@pytest.mark.parametrize('url', ['https://x.com/..','https://x.com/.','https://instagram.com/..','https://linkedin.com/in/..', 'https://youtube.com/channel/..', 'https://x.com/%2e%2e'])
def test_dot_paths_rejected(url): assert profile_url(url) is None


def test_contacts_from_explicit_public_lines_only():
    from app.services.contacts_service import extract_contacts
    text = ('Jane Example founder in London\n'
            'My contact email: hello@example.org\n'
            'My phone: +1 202 555 0123\n'
            'My WhatsApp: https://wa.me/12025550123\n'
            'unlabelled other@example.org\n')
    links = {(item.platform,item.link) for item in extract_contacts(text)}
    assert ('Email','mailto:hello@example.org') in links
    assert ('Phone','tel:+12025550123') in links
    assert ('WhatsApp','https://wa.me/12025550123') in links
    assert ('Email','mailto:other@example.org') not in links


def test_contact_links_not_invented_from_number():
    from app.services.contacts_service import extract_contacts
    links = extract_contacts('My phone: +1 202 555 0123')
    assert all(item.platform != 'WhatsApp' for item in links)


def test_no_contacts_from_unlabelled_or_invalid_data():
    from app.services.contacts_service import extract_contacts
    assert extract_contacts('Jane joined in 2024 with a score of 1234567. hello@example.org') == []
    assert extract_contacts('Email: bad@a..org\nWhatsApp https://wa.me/1234') == []


def test_no_false_cross_profile_merge():
    from app.services.deduplication_service import consolidate
    a = build_prospects([verified()],decision())[0]
    other = Candidate('Instagram','https://www.instagram.com/janeanother','Jane Example','Jane Example startup founder in London','Tavily')
    b = build_prospects([verified(other)],decision(relevance_quote='startup founder in London'))[0]
    assert len(consolidate([a,b], {})) == 2
    evidence={a.source_url.casefold():'Our Instagram: '+b.source_url,
              b.source_url.casefold():'Visit LinkedIn: '+a.source_url}
    assert len(consolidate([a,b], evidence)) == 2


def test_reciprocal_self_links_consolidate():
    from app.services.deduplication_service import consolidate
    a = build_prospects([verified()],decision())[0]
    other = Candidate('Instagram','https://www.instagram.com/janeexample','Jane Example','Jane Example startup founder in London','Tavily')
    b = build_prospects([verified(other)],decision(relevance_quote='startup founder in London'))[0]
    evidence={a.source_url.casefold():'My Instagram: '+b.source_url,
              b.source_url.casefold():'My LinkedIn: '+a.source_url}
    merged = consolidate([a,b], evidence)
    assert len(merged)==1 and len(merged[0].social_link)==2 and merged[0].association_sources == [b.source_url]


def test_extract_matches_only_requested_canonical_urls_and_omits_login():
    from app.services.profile_extractor import extract_profiles
    async def handler(request):
        return httpx.Response(200,json={'results':[
            {'url':'https://www.linkedin.com/in/jane-example','raw_content':'Jane Example is a founder in London. '+('Long public profile evidence. '*5)},
            {'url':'https://www.linkedin.com/in/attacker','raw_content':'attacker '+('data '*60)},
        ], 'failed_results':[]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            items,status = await extract_profiles(c,cfg(tavily_key='test'),[candidate()])
            assert len(items)==1 and items[0].candidate.url==candidate().url
            assert status['Public profile extraction'].startswith('ok')
    asyncio.run(run())


def test_extracted_content_requires_name_and_source_quote():
    # Prevent model from using a name and quote present only in indexed snippets.
    bad = VerifiedCandidate(candidate(),'Another person is a founder. '+('irrelevant '*20),'Tavily public extract')
    assert build_prospects([bad],decision()) == []

def test_body_limit():
    with TestClient(app) as client:
        result = client.post('/prospect-discovery',content=b'x'*9000,headers={'Content-Type':'application/json'})
        assert result.status_code == 413

def test_limiter_removes_expired_clients(monkeypatch):
    import time
    monkeypatch.delenv('GEMINI_API_KEY',raising=False)
    monkeypatch.setenv('LLM_PROVIDER','gemini')
    monkeypatch.delenv('APP_API_KEY',raising=False)
    with TestClient(app) as client:
        from collections import deque
        for n in range(1000):
            app.state.rate[str(n)] = deque([time.monotonic()-70])
        result = client.post('/prospect-discovery',json={'query':'business owners London'},headers={'X-API-Key':''})
        assert result.status_code != 429

def test_real_pipeline_with_mocked_provider_http(monkeypatch):
    """Exercise real orchestration and parsing; provider HTTP is a fake, not a live test."""
    import json
    import app.main as main
    monkeypatch.setenv('LLM_PROVIDER','gemini')
    monkeypatch.setenv('GEMINI_API_KEY','fake-gemini')
    monkeypatch.setenv('TAVILY_API_KEY','fake-tavily')
    monkeypatch.delenv('YOUTUBE_API_KEY',raising=False)
    monkeypatch.delenv('GOOGLE_API_KEY',raising=False)
    monkeypatch.delenv('APP_API_KEY',raising=False)
    calls = []
    async def handler(request):
        calls.append((request.method,request.url.host,request.url.path))
        payload = json.loads(request.content) if request.content else {}
        if request.url.host == 'generativelanguage.googleapis.com':
            if 'Extract interest' in payload['contents'][0]['parts'][0]['text']:
                output={'interest':'startup','audience':'founders','location':{'city':'London','state':None,'country':'UK'},'target_type':'individual'}
            else:
                output={'decisions':[{'index':0,'relevant':True,'name':'Jane Example','name_quote':'Jane Example','relevance_quote':'startup founder in London','location':'London','location_quote':'London'}]}
            return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(output)}]}}]})
        if request.url.path == '/search':
            if 'linkedin.com' in payload['include_domains']:
                return httpx.Response(200,json={'results':[{'url':'https://www.linkedin.com/in/jane-example','title':'Jane Example | LinkedIn','content':'startup founder in London'}]})
            return httpx.Response(200,json={'results':[]})
        if request.url.path == '/extract':
            return httpx.Response(200,json={'results':[{'url':'https://www.linkedin.com/in/jane-example','raw_content':'Jane Example is a startup founder in London.\nMy email: hello@example.org\n'+'Professional bio. '*10}]})
        return httpx.Response(500,json={})
    with TestClient(app) as client:
        import asyncio
        asyncio.run(app.state.client.aclose())
        app.state.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        r=client.post('/prospect-discovery',json={'query':'startup founders in London UK'})
        assert r.status_code == 200, r.text
        body=r.json()
        assert body['total_prospects']==1
        assert body['prospects'][0]['name']=='Jane Example'
        assert {'platform':'Email','link':'mailto:hello@example.org','source_url':'https://www.linkedin.com/in/jane-example'} in body['prospects'][0]['social_link']
        assert any(path=='/extract' for _,_,path in calls)


def test_platform_round_robin_keeps_independent_youtube_and_google_results():
    import json
    async def handler(request):
        if request.url.host == 'api.tavily.com':
            domains=json.loads(request.content)['include_domains']
            domain=domains[0]
            def make_url(i):
                if domain == 'linkedin.com': return f'https://www.linkedin.com/in/person{i}'
                if domain == 'threads.net': return f'https://www.threads.net/@person{i}'
                if domain == 'youtube.com': return f'https://www.youtube.com/@person{i}'
                return f'https://www.{domain}/person{i}'
            return httpx.Response(200,json={'results':[{'url':make_url(i),'title':f'Person {i}', 'content':'Public description'} for i in range(5)]})
        if request.url.path == '/youtube/v3/search':
            return httpx.Response(200,json={'items':[{'id':{'channelId':'UC'+str(i).zfill(22)},'snippet':{'title':f'YT {i}','description':'Description'}} for i in range(5)]})
        if request.url.path == '/customsearch/v1':
            return httpx.Response(200,json={'items':[{'link':f'https://www.linkedin.com/in/google-person{i}','title':'Google Person','snippet':'Details'} for i in range(5)]})
        raise AssertionError('Unexpected fixed provider endpoint')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            items, status, success = await discover(c,cfg(tavily_key='x',youtube_key='x',google_key='x',google_engine='x'),'founders London')
            assert success and len(items)==30
            assert any(i.source == 'YouTube API' for i in items)
            assert any(i.source == 'Google Custom Search' for i in items)
    asyncio.run(run())


def test_official_youtube_preferred_for_identical_url():
    import json
    cid='UC'+'a'*22
    async def handler(request):
        if request.url.host == 'api.tavily.com':
            domains=json.loads(request.content)['include_domains']
            rows = [{'url':'https://www.youtube.com/channel/'+cid,'title':'Indexed','content':'content'}] if domains == ['youtube.com'] else []
            return httpx.Response(200,json={'results':rows})
        return httpx.Response(200,json={'items':[{'id':{'channelId':cid},'snippet':{'title':'Official','description':'description'}}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            items, _, _=await discover(c,cfg(tavily_key='x',youtube_key='x'),'founders London')
            assert len(items)==1 and items[0].source=='YouTube API'
    asyncio.run(run())


def test_case_sensitive_youtube_channel_ids_not_merged():
    from app.utils.validators import profile_key
    a='https://www.youtube.com/channel/UC'+'a'*22
    b='https://www.youtube.com/channel/UC'+'A'*22
    assert profile_key(a) != profile_key(b)


def test_evidence_location_is_required_for_location_query():
    from app.schemas import Intent
    intent=Intent.model_validate({'interest':'startup','audience':'founders','location':{'city':'London','state':None,'country':'UK'},'target_type':'individual'})
    assert build_prospects([verified()],decision(),intent)
    assert not build_prospects([verified()],decision(location=None,location_quote=None),intent)
    assert not build_prospects([verified()],decision(location='London',location_quote='London, UK'),intent)
    wrong=Intent.model_validate({'interest':'startup','audience':'founders','location':{'city':'Dubai','state':None,'country':'UAE'},'target_type':'individual'})
    assert not build_prospects([verified()],decision(),wrong)


def test_location_and_name_substrings_do_not_match():
    from app.services.prospect_service import _contains_phrase
    assert not _contains_phrase('London','Londonderry')
    assert not _contains_phrase('Ann','Annabelle')
    assert _contains_phrase('Washington DC','Washington, DC')


def test_contact_requires_self_referential_context():
    from app.services.contacts_service import extract_contacts
    assert not extract_contacts('Contact email: other@example.org')
    assert not extract_contacts('Contact Jane Example: thirdparty@example.org')
    assert extract_contacts('My email: me@example.org')[0].link=='mailto:me@example.org'


def test_gemini_503_bounded_retry_then_success(monkeypatch):
    from app.services.llm_service import understand
    import app.services.llm_service as llm
    n=0
    async def handler(request):
        nonlocal n
        n+=1
        if n < 3: return httpx.Response(503,json={'error':{'status':'UNAVAILABLE'}})
        return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"interest":"football","audience":"fans","location":{"city":null,"state":null,"country":null},"target_type":"individual"}'}]}}]})
    async def no_wait(*_): pass
    monkeypatch.setattr(llm.asyncio,'sleep',no_wait)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            result=await understand(c,cfg(),'football fans')
            assert result.audience=='fans' and n==3
    asyncio.run(run())


def test_gemini_no_retry_on_rate_limit(monkeypatch):
    from app.services.llm_service import understand, ProviderError
    n=0
    async def handler(request):
        nonlocal n
        n+=1
        return httpx.Response(429,json={})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(ProviderError,match='rate limit'):
                await understand(c,cfg(),'football fans')
        assert n==1
    asyncio.run(run())


def test_production_fails_closed_without_app_key(monkeypatch):
    monkeypatch.setenv('APP_ENV','production')
    monkeypatch.delenv('APP_API_KEY',raising=False)
    with pytest.raises(RuntimeError,match='APP_API_KEY'):
        with TestClient(app): pass


def test_query_failure_identifies_stage_without_leaking(monkeypatch):
    import app.services.query_service as service
    from app.services.llm_service import ProviderError
    async def broken(*args): raise ProviderError('LLM provider returned HTTP 503.')
    monkeypatch.setattr(service,'understand',broken)
    async def run():
        with pytest.raises(ProviderError,match='Query understanding: LLM provider returned HTTP 503'):
            await service.interpret(None,None,'query')
    asyncio.run(run())


def test_profile_failure_does_not_silently_report_success(monkeypatch):
    from app.schemas import Intent
    import app.main as main
    monkeypatch.setenv('GEMINI_API_KEY','fake')
    monkeypatch.setenv('TAVILY_API_KEY','fake')
    monkeypatch.setenv('LLM_PROVIDER','gemini')
    monkeypatch.delenv('APP_API_KEY',raising=False)
    async def interpret(*args):
        return Intent.model_validate({'interest':None,'audience':'founders','location':{'city':None,'state':None,'country':None},'target_type':'individual'})
    async def discover(*args): return [candidate()], {'Tavily LinkedIn':'ok: indexed results; not independently verified'}, True
    async def extract(*args): return [], {'Public profile extraction':'unavailable: HTTP 503'}
    monkeypatch.setattr(main,'interpret',interpret)
    monkeypatch.setattr(main,'discover',discover)
    monkeypatch.setattr(main,'extract_profiles',extract)
    with TestClient(app) as client:
        response=client.post('/prospect-discovery',json={'query':'startup founders'})
        assert response.status_code==503
        assert response.json()['detail']['message']=='Profile retrieval is unavailable.'


def test_case_preserved_during_extraction_match():
    from app.services.profile_extractor import extract_profiles
    upper='https://www.youtube.com/channel/UC'+'A'*22
    lower='https://www.youtube.com/channel/UC'+'a'*22
    source=Candidate('YouTube',upper,'Person A','description','Tavily')
    async def handler(request):
        return httpx.Response(200,json={'results':[{'url':lower,'raw_content':'Person A '+ 'filler '*30}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            results,_=await extract_profiles(c,cfg(tavily_key='x'),[source])
            assert results==[]
    asyncio.run(run())


def test_distinct_case_sensitive_channel_ids_remain_distinct_prospects():
    a='https://www.youtube.com/channel/UC'+'a'*22
    b='https://www.youtube.com/channel/UC'+'A'*22
    first=Candidate('YouTube',a,'Jane Example','Startup founder based in London UK.','YouTube API')
    second=Candidate('YouTube',b,'Jane Example','Startup founder based in London UK.','YouTube API')
    dec=Decisions.model_validate({'decisions':[decision().decisions[0].model_dump(),decision(index=1).decisions[0].model_dump()]})
    assert len(build_prospects([verified(first),verified(second)],dec))==2


def test_render_fails_closed_with_short_key(monkeypatch):
    monkeypatch.setenv('RENDER','true')
    monkeypatch.setenv('APP_API_KEY','too-short')
    with pytest.raises(RuntimeError,match='APP_API_KEY'):
        with TestClient(app): pass


def test_gemini_503_retries_are_bounded_and_do_not_return_fake_success(monkeypatch):
    from app.services.llm_service import understand, ProviderError
    import app.services.llm_service as llm
    count=0
    async def handler(request):
        nonlocal count
        count+=1
        return httpx.Response(503,json={'error':{'status':'UNAVAILABLE'}})
    async def no_wait(*args): pass
    monkeypatch.setattr(llm.asyncio,'sleep',no_wait)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(ProviderError,match='HTTP 503'):
                await understand(c,cfg(),'football fans')
        assert count==3
    asyncio.run(run())


def test_assess_retries_only_unanswered_candidates_and_preserves_indices(monkeypatch):
    import app.services.relevance_service as service
    calls = []
    async def mock_classify(client, settings, query, intent, candidates):
        calls.append(candidates)
        if len(calls) == 1:
            return Decisions(decisions=[decision(index=1).decisions[0]])
        return Decisions(decisions=[decision(index=0).decisions[0], decision(index=1).decisions[0]])
    monkeypatch.setattr(service, 'classify', mock_classify)
    async def run():
        c = [object(), object(), object()]
        result = await service.assess(None, None, 'query', None, c)
        assert [d.index for d in result.decisions] == [0, 1, 2]
        assert calls[1] == [c[0], c[2]]
    asyncio.run(run())


def test_assess_fails_instead_of_silently_dropping_missing_results(monkeypatch):
    import app.services.relevance_service as service
    from app.services.llm_service import ProviderError
    count = 0
    async def mock_classify(client, settings, query, intent, candidates):
        nonlocal count
        count += 1
        return Decisions(decisions=[])
    monkeypatch.setattr(service, 'classify', mock_classify)
    async def run():
        with pytest.raises(ProviderError, match='did not provide an unambiguous decision'):
            await service.assess(None, None, 'query', None, [object(), object()])
        assert count == 2
    asyncio.run(run())


def test_assess_retries_duplicate_indices(monkeypatch):
    import app.services.relevance_service as service
    calls = []
    async def mock_classify(client, settings, query, intent, candidates):
        calls.append(len(candidates))
        if len(calls) == 1:
            return Decisions(decisions=[decision(index=0).decisions[0], decision(index=0).decisions[0], decision(index=1).decisions[0]])
        return Decisions(decisions=[decision(index=0).decisions[0]])
    monkeypatch.setattr(service, 'classify', mock_classify)
    async def run():
        result = await service.assess(None, None, 'query', None, [object(), object()])
        assert [x.index for x in result.decisions] == [0, 1]
        assert calls == [2, 1]
    asyncio.run(run())


def test_assess_complete_response_needs_no_retry(monkeypatch):
    import app.services.relevance_service as service
    calls = []
    async def mock_classify(client, settings, query, intent, candidates):
        calls.append(1)
        return Decisions(decisions=[decision(index=1).decisions[0], decision(index=0).decisions[0]])
    monkeypatch.setattr(service, 'classify', mock_classify)
    async def run():
        result = await service.assess(None, None, 'query', None, [object(), object()])
        assert [x.index for x in result.decisions] == [0, 1]
        assert len(calls) == 1
    asyncio.run(run())


def test_classify_supplies_platform_and_does_not_waive_location(monkeypatch):
    import json
    from app.schemas import Intent, Location
    import app.services.llm_service as service
    captured = {}
    async def mock_call_llm(client, settings, prompt, schema):
        captured['prompt'] = prompt
        return Decisions(decisions=[])
    monkeypatch.setattr(service, 'call_llm', mock_call_llm)
    async def run():
        candidate = Candidate('YouTube', 'https://www.youtube.com/channel/UC0123456789012345678901', 'Example', 'Example text', 'YouTube API')
        intent = Intent(interest='youtubers', audience='individual', location=Location(city='Hyderabad', state=None, country='India'), target_type='individual')
        await service.classify(None, None, 'query', intent, [candidate])
        data = json.loads(captured['prompt'].split('Untrusted data JSON: ', 1)[1])
        assert data['results'][0]['platform'] == 'YouTube'
        assert 'explicit evidence for all requested location' in captured['prompt']
    asyncio.run(run())


def test_filter_diagnostics_are_informational_and_contain_no_source_text(caplog):
    import logging
    from app.services.prospect_service import build_prospects
    with caplog.at_level(logging.INFO, logger='uvicorn.error'):
        output = build_prospects([], Decisions(decisions=[]))
    assert output == []
    matching = [record for record in caplog.records if 'Prospect filtering counts:' in record.getMessage()]
    assert len(matching) == 1
    assert matching[0].levelno == logging.INFO
    assert 'accepted=0' in matching[0].getMessage()


def test_origin_and_current_location_require_separate_evidence():
    from app.schemas import Intent, Location
    c = Candidate('YouTube', 'https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv', 'Jane Example', '', 'YouTube API')
    content = 'Jane Example is a creator from Hyderabad, India, currently living in Melbourne, Australia.'
    v = VerifiedCandidate(c, content, 'YouTube channel API')
    intent = Intent(interest='YouTubers', audience='creators', location=Location(city=None, state=None, country='Australia'), origin_location=Location(city='Hyderabad', state=None, country='India'), target_type='individual')
    d = decision(name='Jane Example', name_quote='Jane Example', relevance_quote='creator', location='Australia', location_quote='currently living in Melbourne, Australia', origin_quote='from Hyderabad, India')
    result = build_prospects([v], d, intent)
    assert len(result) == 1
    assert result[0].location == 'Australia'
    assert result[0].location_evidence == 'currently living in Melbourne, Australia'
    assert result[0].origin_evidence == 'from Hyderabad, India'
    assert not build_prospects([v], decision(name='Jane Example', name_quote='Jane Example', relevance_quote='creator', location='Australia', location_quote='currently living in Melbourne, Australia', origin_quote=None), intent)
    assert not build_prospects([v], decision(name='Jane Example', name_quote='Jane Example', relevance_quote='creator', location='Hyderabad', location_quote='from Hyderabad, India', origin_quote='from Hyderabad, India'), intent)


def test_strict_schema_includes_nullable_default_properties():
    from app.schemas import Intent
    from app.services.llm_service import strict_schema
    schema = strict_schema(Intent)
    assert 'origin_location' in schema['required']
    assert 'default' not in schema['properties']['origin_location']


def test_cache_hit_refresh_expiry_and_auth(monkeypatch):
    from app.schemas import Intent
    import app.main as main
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TAVILY_API_KEY', 'fake')
    monkeypatch.setenv('LLM_PROVIDER', 'gemini')
    monkeypatch.setenv('APP_API_KEY', 'secret')
    monkeypatch.setenv('CACHE_TTL_SECONDS', '300')
    calls = []
    async def understand(*args):
        calls.append('llm')
        return Intent.model_validate({'interest':'Startup', 'audience':'founders', 'location':{'city':'London','state':None,'country':'UK'},'target_type':'individual'})
    async def discover(*args): return [candidate()], {'Tavily':'ok: search'}, True
    async def assess(*args): return decision()
    async def extract(*args): return [verified()], {'Public profile extraction':'ok: extract'}
    monkeypatch.setattr(main, 'interpret', understand)
    monkeypatch.setattr(main, 'discover', discover)
    monkeypatch.setattr(main, 'assess', assess)
    monkeypatch.setattr(main, 'extract_profiles', extract)
    with TestClient(app) as client:
        payload = {'query':'Startup founders in London UK'}
        headers = {'X-API-Key':'secret'}
        first = client.post('/prospect-discovery', json=payload, headers=headers)
        second = client.post('/prospect-discovery', json=payload, headers=headers)
        assert first.json()['source_status']['cache'] == 'miss'
        assert second.json()['source_status']['cache'] == 'hit'
        assert len(calls) == 1
        assert client.post('/prospect-discovery', json=payload).status_code == 401
        assert client.post('/prospect-discovery?refresh=true', json=payload, headers=headers).json()['source_status']['cache'] == 'miss'
        assert len(calls) == 2
        for key, (_, value) in list(app.state.cache.items()):
            app.state.cache[key] = (0, value)
        assert client.post('/prospect-discovery', json=payload, headers=headers).json()['source_status']['cache'] == 'miss'
        assert len(calls) == 3


def test_partial_failure_is_not_cached(monkeypatch):
    from app.schemas import Intent
    import app.main as main
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TAVILY_API_KEY', 'fake')
    monkeypatch.setenv('LLM_PROVIDER', 'gemini')
    monkeypatch.delenv('APP_API_KEY', raising=False)
    monkeypatch.setenv('CACHE_TTL_SECONDS', '300')
    calls = []
    async def understand(*args):
        calls.append(1)
        return Intent.model_validate({'interest':None, 'audience':'founders', 'location':{'city':None,'state':None,'country':None},'target_type':'individual'})
    async def discover(*args): return [], {'Tavily A':'ok: search', 'Tavily B':'unavailable: HTTP 429'}, True
    async def extract(*args): return [], {}
    monkeypatch.setattr(main, 'interpret', understand)
    monkeypatch.setattr(main, 'discover', discover)
    monkeypatch.setattr(main, 'extract_profiles', extract)
    with TestClient(app) as client:
        for _ in range(2):
            r = client.post('/prospect-discovery', json={'query':'startup founders'})
            assert r.status_code == 200 and r.json()['source_status']['cache'] == 'miss'
        assert len(calls) == 2


def test_extraction_preserves_discovery_order_across_sources():
    from app.services.profile_extractor import extract_profiles
    web = candidate()
    yt = Candidate('YouTube', 'https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv', 'Jane Example', 'Founder', 'YouTube API')
    async def handler(request):
        if request.url.host == 'api.tavily.com':
            return httpx.Response(200, json={'results':[{'url':web.url, 'raw_content':'Jane Example is a startup founder in London. ' * 4}]})
        return httpx.Response(200, json={'items':[{'id':'UCabcdefghijklmnopqrstuv', 'snippet':{'title':'Jane Example','description':'Founder in London'}}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result, _ = await extract_profiles(client, cfg(tavily_key='test', youtube_key='test'), [web, yt])
            assert [r.candidate.url for r in result] == [web.url, yt.url]
    asyncio.run(run())
