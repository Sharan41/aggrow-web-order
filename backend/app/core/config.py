from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "sqlite:///./aggrow.db"

    JWT_SECRET: str = "dev-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    FRONTEND_ORIGIN: str = "http://localhost:5173"
    # Comma-separated extra origins (staging, preview URLs, etc.)
    EXTRA_CORS_ORIGINS: str = ""

    MAIL_ENABLED: bool = False
    MAIL_USERNAME: str = ""
    MAIL_PASSWORD: str = ""
    MAIL_FROM: str = "no-reply@aggrow.local"
    MAIL_FROM_NAME: str = "AG Grow Orders"
    MAIL_SERVER: str = "localhost"
    MAIL_PORT: int = 587
    MAIL_STARTTLS: bool = True
    MAIL_SSL_TLS: bool = False

    # --- Mobile alerts -------------------------------------------------------
    # Each enabled channel is used independently (WhatsApp and SMS can both be on).
    SMS_ENABLED: bool = False
    WHATSAPP_ENABLED: bool = False
    # "meta" = WhatsApp Cloud API directly (approved templates, recommended)
    # "twilio" = Twilio WhatsApp (free-text body; sandbox / legacy)
    WHATSAPP_PROVIDER: str = "meta"
    # Comma-separated workflow events that trigger a WhatsApp/SMS alert.
    # Available: order_submitted, order_ho_forwarded, order_admin_forwarded,
    #            order_factory_responded, order_completed_customer, order_rejected
    MOBILE_ALERT_EVENTS: str = "order_submitted,order_ho_forwarded,order_admin_forwarded"

    # Meta WhatsApp Cloud API (WHATSAPP_PROVIDER=meta)
    META_WA_ACCESS_TOKEN: str = ""  # permanent System User token in production
    META_WA_PHONE_NUMBER_ID: str = ""  # "Phone number ID" from WhatsApp > API Setup
    META_WA_API_VERSION: str = "v25.0"
    META_WA_TEMPLATE_LANG: str = "en"
    # When true every alert uses Meta's pre-approved "hello_world" template
    # (handy for a first smoke test on the free test number before our own
    # templates are approved).
    META_WA_USE_HELLO_WORLD: bool = False
    # Delivery-status webhook (WhatsApp > Configuration > Webhook)
    META_WA_WEBHOOK_VERIFY_TOKEN: str = ""
    META_WA_APP_SECRET: str = ""  # App settings > Basic > App secret (signature check)

    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""
    TWILIO_WHATSAPP_FROM: str = ""

    CATALOG_EXCEL_PATH: str = "../AG - ORDER FORM excel.xlsx"
    SULFAG_CATALOG_EXCEL_PATH: str = "../2026.05 PRODUCTS LIST (SP).xlsx"

    @property
    def mobile_alert_events(self) -> set[str]:
        return {e.strip() for e in self.MOBILE_ALERT_EVENTS.split(",") if e.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
