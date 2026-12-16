from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="AURORA MUSIC", version="0.1.0")
app.mount("/assets", StaticFiles(directory=BASE_DIR / "web" / "assets"), name="assets")

@app.get("/health")
async def health():
    return {"status": "ok", "app": "AURORA MUSIC"}

@app.get("/")
async def index():
    return FileResponse(BASE_DIR / "web" / "index.html")
