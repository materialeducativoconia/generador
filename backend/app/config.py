from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    supabase_url: str  # https://<ref>.supabase.co
    supabase_service_role_key: str = ""  # Storage; sb_secret_… or the legacy service_role JWT
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_rpm: int = 50
    deepseek_max_inflight: int = 16
    openrouter_api_key: str = ""
    openrouter_image_model: str = "google/gemini-nano-banana-2.1"
    openrouter_image_inflight: int = 2  # paintings downloading at once: each 4K answer weighs ~100 MB while read
    openrouter_review_model: str = "qwen/qwen3.7-flash"  # vision model of the image Reviewer
    openrouter_search_model: str = "perplexity/sonar"  # web search with citations, for official programs
    openrouter_tts_model: str = "google/gemini-3.8-flash-tts"  # the marketing videos' voiceover
    openrouter_tts_voice: str = "Kore"
    # «Escena a medida» in /admin/marketing: the Claude models the team can pick, the first one by default
    openrouter_scene_models: str = "anthropic/claude-opus-5.5,anthropic/claude-sonnet-5.5"
    cloudflare_account_id: str = ""  # Workers AI: the free preview's Illustrator (free daily allowance)
    cloudflare_ai_token: str = ""
    stripe_secret_key: str = ""  # sk_live_… / sk_test_…; empty disables billing
    stripe_webhook_secret: str = ""  # whsec_…, from scripts/stripe_setup.py
    app_url: str = "http://localhost:5173"  # where Stripe sends the user back
    # Jelyx Market (market.jelyx.app)
    market_url: str = "http://localhost:3000"
    stripe_market_webhook_secret: str = ""  # whsec_ of the Market endpoint (platform events)
    stripe_connect_webhook_secret: str = ""  # whsec_ of the same endpoint for Connect events (account.updated)
    market_platform_country: str = "MX"  # the country of our Stripe account; teachers elsewhere get transfers only
    resend_api_key: str = ""  # Market's mail (purchases, sales); empty only logs it
    market_mail_from: str = "Jelyx Market <hola@jelyx.app>"
    preview_paint: bool = True  # a preview picture the shared library lacks: painted free (FLUX or the web); False: placeholder
    run_worker: bool = False  # run the job loop inside the API process (Render free plan has no workers)

    @property
    def auth_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.auth_issuer}/.well-known/jwks.json"
