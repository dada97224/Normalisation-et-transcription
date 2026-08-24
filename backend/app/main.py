"""Point d'entrée FastAPI."""

from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import settings
from app.database import Base, engine, ensure_schema


@asynccontextmanager
async def lifespan(_app: FastAPI):
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from app.services.accel import ensure_cuda_dlls

    ensure_cuda_dlls()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    for folder in (settings.uploads_dir, settings.exports_dir, settings.work_dir):
        folder.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    ensure_schema()
    yield


app = FastAPI(title="Repère", lifespan=lifespan)
origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
