from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app.api import auth, catalog, notifications, orders, users, webhooks
from app.core.config import Settings, get_settings
from app.core.db import SessionLocal
from app.db.seed import seed_from_excel
from app.models import Category
from app.models.form_type import OrderFormType

settings = get_settings()


def _ensure_catalogs() -> None:
    """Seed any catalog that is empty when its Excel source file is available."""
    pairs = [
        (OrderFormType.AG_GROW, Path(settings.CATALOG_EXCEL_PATH)),
        (OrderFormType.SULFAG, Path(settings.SULFAG_CATALOG_EXCEL_PATH)),
    ]
    with SessionLocal() as db:
        for form_type, path in pairs:
            count = db.execute(
                select(func.count()).select_from(Category).where(Category.catalog_type == form_type)
            ).scalar_one()
            if count == 0 and path.exists():
                seed_from_excel(db, path, form_type)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _ensure_catalogs()
    yield


def cors_allow_origins(s: Settings) -> list[str]:
    """JWT + credentials require explicit origins; keep dev + deployed Render SPA."""
    aggrow_deployed_frontends = (
        # Production SPA on Render (override via FRONTEND_ORIGIN / EXTRA_CORS_ORIGINS if this changes)
        "https://aggrow-web-order-frontend.onrender.com",
        "https://www.yourcropcare.in",
        "https://yourcropcare.in",
    )
    out: list[str] = []
    for origin in (
        s.FRONTEND_ORIGIN,
        *aggrow_deployed_frontends,
        *(x.strip() for x in s.EXTRA_CORS_ORIGINS.split(",") if x.strip()),
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ):
        if origin and origin not in out:
            out.append(origin)
    return out


app = FastAPI(title="AG Grow Web Order API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allow_origins(settings),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    channels = [c for c, on in (("whatsapp", settings.WHATSAPP_ENABLED), ("sms", settings.SMS_ENABLED)) if on]
    return {
        "status": "ok",
        "notifications": {
            "email_enabled": settings.MAIL_ENABLED,
            "sms_enabled": settings.SMS_ENABLED,
            "whatsapp_enabled": settings.WHATSAPP_ENABLED,
            "whatsapp_provider": settings.WHATSAPP_PROVIDER,
            "active_mobile_channels": channels,
            "mobile_alert_events": sorted(settings.mobile_alert_events),
            "meta_credentials_present": bool(settings.META_WA_ACCESS_TOKEN and settings.META_WA_PHONE_NUMBER_ID),
            "meta_hello_world_test_mode": settings.META_WA_USE_HELLO_WORLD,
            "meta_webhook_configured": bool(settings.META_WA_WEBHOOK_VERIFY_TOKEN),
            "twilio_credentials_present": bool(
                settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN
            ),
            "sms_from_configured": bool(settings.TWILIO_FROM_NUMBER),
            "whatsapp_from_configured": bool(settings.TWILIO_WHATSAPP_FROM),
        },
    }


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(catalog.router)
app.include_router(orders.router)
app.include_router(notifications.router)
app.include_router(webhooks.router)
