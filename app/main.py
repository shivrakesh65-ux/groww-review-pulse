import hmac
import json
import logging
import os
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

from . import deliver as delivery
from .pulse import build, to_text
from .reviews import ExportError, parse_csv

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 5 * 1024 * 1024
app = FastAPI(title="Groww Review Pulse")


async def _pulse(file: UploadFile, weeks: int) -> dict:
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 5 MB.")
    try:
        reviews, skipped = parse_csv(raw)
        return build(reviews, weeks, skipped)
    except ExportError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/health")
def health():
    return {"status": "ok", "delivery": delivery.configured()}


@app.get("/api/pulse/latest")
def latest():
    p = json.loads(max((ROOT / "data/pulses").glob("*.json")).read_text("utf-8"))
    return {"pulse": p, "text": to_text(p)}


@app.post("/api/pulse")
async def create(file: UploadFile = File(...), weeks: int = Form(12)):
    p = await _pulse(file, weeks)
    return {"pulse": p, "text": to_text(p)}


@app.post("/api/deliver")
async def send_to_docs(file: UploadFile = File(...), weeks: int = Form(12), x_deliver_token: str = Header("")):
    if not delivery.configured():
        raise HTTPException(503, "MCP delivery is not configured on this server.")
    if not hmac.compare_digest(x_deliver_token.encode(), os.environ["DELIVER_TOKEN"].encode()):
        raise HTTPException(401, "Wrong delivery token.")
    p = await _pulse(file, weeks)
    try:
        return await delivery.deliver(p)
    except Exception as e:
        logging.exception("MCP delivery failed")
        raise HTTPException(502, "The MCP server could not complete the delivery. Check the server log.") from e


@app.get("/sample.csv")
def sample():
    return FileResponse(ROOT / "data/sample_reviews.csv", media_type="text/csv", filename="sample_reviews.csv")


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")
