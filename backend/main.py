from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from db.session import database_configured, dispose_database_engine, verify_runtime_db_role
from routes.auth import router as auth_router
from routes.consultation import router as consultation_router
from routes.health import router as health_router
from routes.patient_portal import router as patient_portal_router
from routes.speech import router as speech_router
from routes.synthesis import router as synthesis_router
from routes.tenant_clinical import router as tenant_clinical_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if database_configured() and settings.APP_ENV not in ("test", "pytest"):
        verify_runtime_db_role()
    yield
    dispose_database_engine()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Backend API for NidanFlow — Ambient Vernacular Clinical Scribe",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(patient_portal_router)
app.include_router(speech_router)
app.include_router(consultation_router)
app.include_router(synthesis_router)
app.include_router(tenant_clinical_router)
