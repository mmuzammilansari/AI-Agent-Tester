# How to get an API key

Agent Tester uses **your own** AI keys (BYOK). You need at least one key; two keys from
different providers is better, so the judge is a different AI from the question writer.
Keys are stored encrypted and only the last 4 characters are ever shown again.

**Best free start:** Groq (writes questions) + Google Gemini (judges). Both are free, no card.

| Provider | Cost | Key page |
|---|---|---|
| Groq | Free tier, no card needed. Very fast, good for generating questions. | https://console.groq.com/keys |
| Google Gemini | Free tier in Google AI Studio for the Flash models, no card needed. | https://aistudio.google.com/apikey |
| OpenAI | Paid only: you need to add credit (a few dollars is enough for many runs). | https://platform.openai.com/api-keys |
| Anthropic Claude | Paid only: add credit in the Claude Console. | https://platform.claude.com/settings/keys |
| NVIDIA (build.nvidia.com) | Free credits for developers, no card needed; limited requests per minute. | https://build.nvidia.com/settings/api-keys |

## Groq

Free tier, no card needed. Very fast, good for generating questions.

1. Go to console.groq.com and sign in with Google or GitHub.
2. Open API Keys in the left menu.
3. Click Create API Key, give it a name like 'agent-tester'.
4. Copy the key (it starts with gsk_). Groq shows it only once.
5. Paste it here and click Save.

Default model: `llama-3.3-70b-versatile` (others: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `llama-3.1-8b-instant`)
Keys start with `gsk_`.

Tip: Free limits are per minute and per day; if a run hits them, wait a minute and retry.

## Google Gemini

Free tier in Google AI Studio for the Flash models, no card needed.

1. Go to aistudio.google.com and sign in with your Google account.
2. Click Get API key, then Create API key.
3. Pick or create a Google Cloud project when asked.
4. Copy the key.
5. Paste it here and click Save.

Default model: `gemini-3.8-flash` (others: `gemini-3.6-flash`, `gemini-3.5-flash-lite`)

Tip: Your exact free limits are on the Rate limits page in AI Studio. Good default judge.

## OpenAI

Paid only: you need to add credit (a few dollars is enough for many runs).

1. Go to platform.openai.com and sign in.
2. Open Settings > Billing and add credit.
3. Open API keys and click Create new secret key.
4. Copy the key (it starts with sk-). It is shown only once.
5. Paste it here and click Save.

Default model: `gpt-6.1-terra` (others: `gpt-6-luna`, `gpt-6.1-sol`)
Keys start with `sk-`.

## Anthropic Claude

Paid only: add credit in the Claude Console.

1. Go to platform.claude.com and sign in (this is separate from a claude.ai account).
2. Open Settings > Billing and add credit.
3. Open Settings > API keys and click Create key.
4. Copy the key (it starts with sk-ant-). It is shown only once.
5. Paste it here and click Save.

Default model: `claude-opus-5-5` (others: `claude-sonnet-5-5`, `claude-haiku-5-5`)
Keys start with `sk-ant-`.

Tip: Claude Haiku is the cheapest choice for a judge; Opus is the most careful.

## NVIDIA (build.nvidia.com)

Free credits for developers, no card needed; limited requests per minute.

1. Go to build.nvidia.com and sign up for the NVIDIA Developer Program (email is enough).
2. Open Settings > API Keys.
3. Click Generate Key.
4. Copy the key (it starts with nvapi-). It is shown only once.
5. Paste it here and click Save.

Default model: `meta/llama-3.1-70b-instruct` (others: `deepseek-ai/deepseek-v3.1`, `moonshotai/kimi-k2`)
Keys start with `nvapi-`.

Tip: We can only check the key's format when you save it; it is fully checked on the first run.

## Keep your key safe

- Never paste a key into a chat, a screenshot, GitHub, or a shared document.
- If a key leaks, delete it on the provider's key page and make a new one.
- Set a spending limit on paid providers (OpenAI, Anthropic).

_The frontend shows the same steps from `GET /providers`, so this page and the app always match._
