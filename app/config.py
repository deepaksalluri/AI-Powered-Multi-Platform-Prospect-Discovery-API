import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_key: str
    llm_model: str
    tavily_key: str
    youtube_key: str
    google_key: str
    google_engine: str
    app_key: str


def settings() -> Settings:
    provider = os.getenv('LLM_PROVIDER', 'gemini').strip().lower()
    if provider == 'gemini':
        key = os.getenv('GEMINI_API_KEY', '').strip()
        model = os.getenv('GEMINI_MODEL', 'gemini-3.1-flash-lite').strip()
    elif provider == 'groq':
        key = os.getenv('GROQ_API_KEY', '').strip()
        model = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b').strip()
    else:
        key, model = '', ''
    return Settings(provider, key, model, os.getenv('TAVILY_API_KEY', '').strip(),
                    os.getenv('YOUTUBE_API_KEY', '').strip(), os.getenv('GOOGLE_API_KEY', '').strip(),
                    os.getenv('GOOGLE_SEARCH_ENGINE_ID', '').strip(), os.getenv('APP_API_KEY', '').strip())
