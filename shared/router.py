from fastapi import APIRouter

router = APIRouter()


@router.get("/")
def read_root() -> dict[str, str]:
    return {"message": "Questeria API"}


@router.get("/health")
def check_health() -> dict[str, str]:
    return {"status": "ok"}
