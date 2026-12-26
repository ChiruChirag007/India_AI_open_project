from fastapi import FastAPI
from app.api.catalog import router as catalog_router
from app.api.eval import router as eval_router
from app.application import create_app
from app.identity import current_user

app = create_app(current_user)
