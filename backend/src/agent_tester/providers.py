"""The 5 LLM providers users can bring a key for, plus the "how to get a key" guide.

GET /providers serves this list to the frontend, so the key tutorial and the
backend always agree. Model names change often: users can pick another model
per provider when they save a key, so a renamed model never blocks a run.
Last checked: December 2026.
"""
from pydantic import BaseModel

from agent_tester.schemas import Provider


class ProviderInfo(BaseModel):
    id: Provider
    name: str
    free: str                    # one line on cost, shown next to the provider
    key_url: str                 # page where the key is created
    key_prefix: str | None       # keys start with this (None = no fixed prefix)
    default_model: str
    other_models: list[str]
    steps: list[str]             # the tutorial, one step per line
    tip: str = ""
    accepts_temperature: bool = True   # newest OpenAI/Anthropic models reject it


PROVIDERS: dict[Provider, ProviderInfo] = {
    Provider.GROQ: ProviderInfo(
        id=Provider.GROQ,
        name="Groq",
        free="Free tier, no card needed. Very fast, good for generating questions.",
        key_url="https://console.groq.com/keys",
        key_prefix="gsk_",
        default_model="llama-3.3-70b-versatile",
        other_models=["openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.1-8b-instant"],
        steps=[
            "Go to console.groq.com and sign in with Google or GitHub.",
            "Open API Keys in the left menu.",
            "Click Create API Key, give it a name like 'agent-tester'.",
            "Copy the key (it starts with gsk_). Groq shows it only once.",
            "Paste it here and click Save.",
        ],
        tip="Free limits are per minute and per day; if a run hits them, wait a minute and retry.",
    ),
    Provider.GEMINI: ProviderInfo(
        id=Provider.GEMINI,
        name="Google Gemini",
        free="Free tier in Google AI Studio for the Flash models, no card needed.",
        key_url="https://aistudio.google.com/apikey",
        key_prefix=None,
        default_model="gemini-3.8-flash",
        other_models=["gemini-3.6-flash", "gemini-3.5-flash-lite"],
        steps=[
            "Go to aistudio.google.com and sign in with your Google account.",
            "Click Get API key, then Create API key.",
            "Pick or create a Google Cloud project when asked.",
            "Copy the key.",
            "Paste it here and click Save.",
        ],
        tip="Your exact free limits are on the Rate limits page in AI Studio. Good default judge.",
    ),
    Provider.OPENAI: ProviderInfo(
        id=Provider.OPENAI,
        name="OpenAI",
        free="Paid only: you need to add credit (a few dollars is enough for many runs).",
        key_url="https://platform.openai.com/api-keys",
        key_prefix="sk-",
        default_model="gpt-6.1-terra",
        other_models=["gpt-6-luna", "gpt-6.1-sol"],
        steps=[
            "Go to platform.openai.com and sign in.",
            "Open Settings > Billing and add credit.",
            "Open API keys and click Create new secret key.",
            "Copy the key (it starts with sk-). It is shown only once.",
            "Paste it here and click Save.",
        ],
        accepts_temperature=False,
    ),
    Provider.ANTHROPIC: ProviderInfo(
        id=Provider.ANTHROPIC,
        name="Anthropic Claude",
        free="Paid only: add credit in the Claude Console.",
        key_url="https://platform.claude.com/settings/keys",
        key_prefix="sk-ant-",
        default_model="claude-opus-5-5",
        other_models=["claude-sonnet-5-5", "claude-haiku-5-5"],
        steps=[
            "Go to platform.claude.com and sign in (this is separate from a claude.ai account).",
            "Open Settings > Billing and add credit.",
            "Open Settings > API keys and click Create key.",
            "Copy the key (it starts with sk-ant-). It is shown only once.",
            "Paste it here and click Save.",
        ],
        tip="Claude Haiku is the cheapest choice for a judge; Opus is the most careful.",
        accepts_temperature=False,
    ),
    Provider.NVIDIA: ProviderInfo(
        id=Provider.NVIDIA,
        name="NVIDIA (build.nvidia.com)",
        free="Free credits for developers, no card needed; limited requests per minute.",
        key_url="https://build.nvidia.com/settings/api-keys",
        key_prefix="nvapi-",
        default_model="meta/llama-3.1-70b-instruct",
        other_models=["deepseek-ai/deepseek-v3.1", "moonshotai/kimi-k2"],
        steps=[
            "Go to build.nvidia.com and sign up for the NVIDIA Developer Program (email is enough).",
            "Open Settings > API Keys.",
            "Click Generate Key.",
            "Copy the key (it starts with nvapi-). It is shown only once.",
            "Paste it here and click Save.",
        ],
        tip="We can only check the key's format when you save it; it is fully checked on the first run.",
    ),
}


def get_provider(provider: Provider) -> ProviderInfo:
    return PROVIDERS[provider]
