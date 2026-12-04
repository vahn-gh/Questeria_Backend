from fastapi import FastAPI

from quest_sync.router import router as quest_sync_router

app = FastAPI(title="Questeria API")
app.include_router(quest_sync_router)


@app.get("/")
def read_root() -> dict[str, str]:
    return {"message": "Questeria API"}


@app.get("/health")
def check_health() -> dict[str, str]:
    return {"status": "ok"}
