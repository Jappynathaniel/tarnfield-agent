from fastapi import FastAPI

from app.config import settings

app = FastAPI(title="Tarnfield submission preparation")


@app.get("/health")
def health() -> dict:
    return {"ok": True, "provider": settings.model_provider, "model": settings.model_id}
