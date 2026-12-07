import os

import secrets

from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware


from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1.router import api_router
from app.config import settings
from app.database import get_db
from app.services.scheduler.scheduler import shutdown_scheduler, start_scheduler


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.getenv("RENDER") == "true" or settings.APP_ENV == "cloud":
        if settings.APP_ENV != "cloud":
            raise RuntimeError("Cloud environment is not configured")

        if len(settings.APP_ACCESS_TOKEN.strip()) < 32:
            raise RuntimeError("A secure access token is required")

        if settings.LLM_PROVIDER != "groq":
            raise RuntimeError("Cloud AI provider is not configured")

        if not settings.GROQ_API_KEY.strip():
            raise RuntimeError("Groq API key is missing")

    if settings.ENABLE_SCHEDULER:
        start_scheduler()

    try:
        yield
    finally:
        if settings.ENABLE_SCHEDULER:
            shutdown_scheduler()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Autonomous company intelligence and executive briefing engine.",
    lifespan=lifespan,
)

@app.middleware("http")
async def protect_cloud_api(request: Request, call_next):
    if settings.APP_ENV == "cloud":
        if request.url.path.startswith("/api/"):
            if request.method != "OPTIONS":
                expected = settings.APP_ACCESS_TOKEN
                supplied = request.headers.get("Authorization", "")

                if not expected or not secrets.compare_digest(
                    supplied.encode("utf-8"),
                    f"Bearer {expected}".encode("utf-8"),
                ):
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "Unauthorized"},
                    )

    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://signal-stack1.netlify.app",
        "http://localhost:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)
# Register API v1 routes
app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/", tags=["Root"])
def read_root():
    """Returns basic project metadata."""
    return {
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "online",
        "docs_url": "/docs",
    }


@app.get("/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)):
    """
    Checks API and database health using SQLAlchemy 'SELECT 1'.
    Returns health status without exposing sensitive credentials or host details.
    """
    health_report = {
        "status": "healthy",
        "api": "online",
        "database": "connected",
    }
    try:
        result = db.execute(text("SELECT 1")).scalar()
        if result != 1:
            raise RuntimeError("Database query returned an unexpected response.")
    except Exception:
        health_report["status"] = "degraded"
        health_report["database"] = "disconnected"
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=health_report,
        )

    return health_report
