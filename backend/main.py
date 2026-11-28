from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from routes.consultation import router as consultation_router
from routes.health import router as health_router
from routes.speech import router as speech_router
from routes.synthesis import router as synthesis_router

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Backend API for NidanFlow — Ambient Vernacular Clinical Scribe",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(speech_router)
app.include_router(consultation_router)
app.include_router(synthesis_router)
