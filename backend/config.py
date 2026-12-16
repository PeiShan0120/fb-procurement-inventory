from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DEDUP_TTL_SECONDS: int = 60
    PESTICIDE_HARD_LIMIT_PPM: float = 0.5
    AI_CONFIDENCE_THRESHOLD: float = 0.90
    CLAUDE_MODEL: str = "claude-sonnet-4-6"
    QC_P0_SLA_MINUTES: int = 15
    ANTHROPIC_API_KEY: str = ""
    # Groq API — OpenAI-compatible, used for order parsing and RAG when configured
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "qwen/qwen3.8-27b"
    # Set a strong random string in production — empty disables auth (dev only)
    API_KEY: str = ""
    # LINE Messaging API — set in Railway env vars
    LINE_CHANNEL_SECRET: str = ""
    LINE_CHANNEL_ACCESS_TOKEN: str = ""
    # LINE Pay — sandbox by default; set LINE_PAY_SANDBOX=false for production
    LINE_PAY_CHANNEL_ID: str = ""
    LINE_PAY_CHANNEL_SECRET: str = ""
    LINE_PAY_SANDBOX: bool = True
    # App
    APP_ENV: str = "production"
    FRONTEND_URL: str = "https://agrisync.bessbear.com"

    model_config = {"env_file": ".env", "case_sensitive": True, "extra": "ignore"}


settings = Settings()

# Re-export as module-level constants so existing imports stay unchanged
DEDUP_TTL_SECONDS = settings.DEDUP_TTL_SECONDS
PESTICIDE_HARD_LIMIT_PPM = settings.PESTICIDE_HARD_LIMIT_PPM
AI_CONFIDENCE_THRESHOLD = settings.AI_CONFIDENCE_THRESHOLD
CLAUDE_MODEL = settings.CLAUDE_MODEL
QC_P0_SLA_MINUTES = settings.QC_P0_SLA_MINUTES

VALID_ORDER_STATUSES = frozenset([
    "DRAFT", "PENDING", "CONFIRMED", "PICKED", "SHIPPED", "INVOICED", "PAID", "CANCELLED",
])
