from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.api.router import router

app = FastAPI(title="AIDA")
app.include_router(router)
app.mount("/", StaticFiles(directory="static", html=True), name="static")
