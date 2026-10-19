from pathlib import Path

from fastapi import FastAPI
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse
from pydantic import BaseModel

OPENAPI_PATH = Path(__file__).parent / "docs" / "openapi.yaml"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class Item(BaseModel):
    name: str
    price: float
    is_offer: bool | None = None


@app.get("/openapi.yaml", include_in_schema=False)
def read_openapi():
    return FileResponse(OPENAPI_PATH, media_type="application/yaml")


@app.get("/docs", include_in_schema=False)
def read_docs():
    return get_swagger_ui_html(openapi_url="/openapi.yaml", title="Questeria API")


@app.get("/")
def read_root():
    return {"Hello": "World"}


@app.get("/items/{item_id}")
def read_item(item_id: int, q: str | None = None):
    return {"item_id": item_id, "q": q}


@app.put("/items/{item_id}")
def update_item(item_id: int, item: Item):
    return {"item_name": item.name, "item_id": item_id}
