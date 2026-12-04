from fastapi import FastAPI

app = FastAPI(title="Questeria API")


@app.get("/")
def read_root() -> dict[str, str]:
    return {"message": "Questeria API"}


@app.get("/health")
def check_health() -> dict[str, str]:
    return {"status": "ok"}
