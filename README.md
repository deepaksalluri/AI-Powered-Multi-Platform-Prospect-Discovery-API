AI-Powered Multi-Platform Prospect Discovery API
A FastAPI application that uses an LLM and authorized discovery sources to find potentially relevant public profiles from a natural-language query. Results include source information and supporting evidence for review.

Features
Extracts audience, interest, target type, location, and explicit origin from a query.
Searches configured sources and evaluates retrieved public profiles.
Extracts publicly available email, phone, and WhatsApp links when supported by profile text.
Conservatively consolidates profiles with reciprocal public self-references.
Returns structured JSON with source status and evidence.
Includes input validation, timeouts, rate limiting, and a short-lived in-memory cache.
Technology
Python, FastAPI, Pydantic, HTTPX, Uvicorn, Groq or Gemini, Tavily, and the YouTube Data API.

Discovery Sources
Source	Implementation
LinkedIn, X, Instagram, Facebook, Threads	Tavily indexed search and public extraction; not direct platform API integrations.
YouTube	Official YouTube Data API when configured, plus Tavily indexed search.
Google	Optional Custom Search JSON API for existing eligible customers.
Email, phone, WhatsApp	Extracted from qualifying public profile text when available.
Access and results depend on provider availability and public data. Retrieved information and format checks do not independently verify identity, location, contact ownership, consent, or relevance. Profiles should be manually reviewed. The application does not access private profiles or bypass authentication.

Setup
Requires Python 3.10 or later, an LLM API key, and at least one configured discovery source.

PowerShell

py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --timeout 120 --retries 5 -r requirements.txt
Create .env from the example only if it does not already exist:

PowerShell

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
Example configuration for Groq:

env

LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_key
GROQ_MODEL=openai/gpt-oss-120b
TAVILY_API_KEY=your_tavily_key
YOUTUBE_API_KEY=your_youtube_key
Configure the sources you intend to use. Gemini can be selected with LLM_PROVIDER=gemini, GEMINI_API_KEY, and GEMINI_MODEL; provider switching is manual. API quotas, eligibility, and charges vary. Never commit .env or real credentials.

Run
PowerShell

.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 4000
API documentation: http://localhost:4000/docs

Request
POST /prospect-discovery

JSON

{
  "query": "Startup founders in London UK"
}
The JSON response includes success, query, total_prospects, prospects, interpreted intent, source status, and limitations. Each prospect has a social_link array. A successful response does not mean every source succeeded or every result has been verified.

Tests
PowerShell

.\.venv\Scripts\python.exe -m pytest -q
Automated tests use mocked provider responses and do not establish live availability or result accuracy. Live assessment queries:

Football lovers in Washington DC in USA
Digital marketing agency owners in New York USA
Startup founders in London UK
Cricket lovers in Ahmedabad India
Restaurant owners in Dubai UAE
LLM Comparison
Indicative standard paid prices in USD per million tokens. Verify current pricing and model access with each provider.

Provider / model	Input / output	Context	JSON support	Speed / accuracy
Groq GPT-OSS 120B	$0.15 / $0.60	131,072 tokens	Strict schema	Provider lists ~500 output tokens/s; task accuracy and end-to-end latency unmeasured.
Gemini 3.1 Flash-Lite	$0.25 / $1.50	1,048,576 input tokens	Supported	Described as low-latency; task accuracy and end-to-end latency unmeasured.
Claude Haiku 4.5	$1 / $5	200,000 tokens	Supported	Task accuracy and end-to-end latency unmeasured; not integrated.
Recommendation: Groq GPT-OSS 120B for cost-conscious structured output; Gemini 3.1 Flash-Lite is a manually configured alternative, subject to provider availability. Evaluate accuracy and latency against the required queries before selecting a final model.

For an assumed 4,000 input and 1,000 output tokens, Groq's listed model cost is approximately $0.0012 per request. This estimate excludes search, extraction, retries, hosting, taxes, and other charges. End-to-end response time has not been measured.

Cache and Limits
CACHE_TTL_SECONDS defaults to 300 seconds; set it to 0 to disable caching. Repeated identical requests can reuse a successful response, reducing API calls. refresh=true bypasses the cache and can use credits. The process-local cache can contain public contact details, so review privacy and provider policies before using it in a shared deployment.

Up to 12 retrieved candidates are assessed per request. Reciprocal links support an association but do not prove identity; the conservative merge rule can miss valid connections.

Deployment
For Render, configure provider keys as private environment variables and use:

Build: pip install -r requirements.txt
Start: uvicorn app.main:app --host 0.0.0.0 --port $PORT
Set APP_ENV=production and a random APP_API_KEY of at least 24 characters. Pass it using the X-API-Key header. The application’s rate limiter is process-local; a production deployment also needs appropriate gateway controls and spending limits.

Screenshots
API Documentation
![Swagger API documentation](screenshots/swagger-docs.png)



Prospect Discovery Response
![Prospect discovery response](screenshots/discovery-response.png)


Test Results
![Automated test results](screenshots/test-results.png)


Author
[Salluri Deepak]

