"""
Railway ASR Service — faster-whisper
Endpoint: POST /transcribe
Accepts:
  - audio_url  (preferred — Worker sends CDN/proxy link)
  - or file upload (multipart)
Returns timed SRT (and optional VTT / JSON segments)
"""

import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from faster_whisper import WhisperModel
from pydantic import BaseModel

# ── Config (env) ──────────────────────────────────────────────
MODEL_SIZE = os.getenv("WHISPER_MODEL", "small")          # tiny | base | small | medium
DEVICE = os.getenv("WHISPER_DEVICE", "cpu")               # cpu (Railway free) | cuda
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE", "int8")       # int8 for CPU, float16 for GPU
LANGUAGE = os.getenv("WHISPER_LANGUAGE", None)            # None = auto, or "fa" / "en"
BEAM_SIZE = int(os.getenv("WHISPER_BEAM", "5"))
API_KEY = os.getenv("ASR_API_KEY", "").strip()            # optional shared secret
MAX_AUDIO_MB = float(os.getenv("MAX_AUDIO_MB", "80"))
DOWNLOAD_TIMEOUT = int(os.getenv("DOWNLOAD_TIMEOUT", "90"))

app = FastAPI(
    title="FilmBuff ASR",
    description="Speech-to-Text for subtitle generation (faster-whisper)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Lazy-load model (first request downloads weights)
_model: Optional[WhisperModel] = None


def get_model() -> WhisperModel:
    global _model
    if _model is None:
        print(f"[ASR] Loading model={MODEL_SIZE} device={DEVICE} compute={COMPUTE_TYPE}")
        t0 = time.time()
        _model = WhisperModel(
            MODEL_SIZE,
            device=DEVICE,
            compute_type=COMPUTE_TYPE,
        )
        print(f"[ASR] Model ready in {time.time() - t0:.1f}s")
    return _model


def check_api_key(provided: Optional[str]) -> None:
    if not API_KEY:
        return
    if not provided or provided.strip() != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def segments_to_srt(segments) -> str:
    def fmt(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines = []
    for i, seg in enumerate(segments, 1):
        text = (seg.text or "").strip()
        if not text:
            continue
        lines.append(str(i))
        lines.append(f"{fmt(seg.start)} --> {fmt(seg.end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + ("\n" if lines else "")


def segments_to_vtt(segments) -> str:
    def fmt(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

    lines = ["WEBVTT", ""]
    for seg in segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        lines.append(f"{fmt(seg.start)} --> {fmt(seg.end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


async def download_audio(url: str) -> Path:
    tmp = Path(tempfile.gettempdir()) / f"asr-{uuid.uuid4().hex}.audio"
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; FilmBuff-ASR/1.0)",
        "Accept": "*/*",
    }
    async with httpx.AsyncClient(follow_redirects=True, timeout=DOWNLOAD_TIMEOUT) as client:
        async with client.stream("GET", url, headers=headers) as resp:
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=400,
                    detail=f"Download failed: HTTP {resp.status_code}",
                )
            cl = resp.headers.get("content-length")
            if cl and int(cl) > MAX_AUDIO_MB * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Audio too large")
            size = 0
            with open(tmp, "wb") as f:
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_AUDIO_MB * 1024 * 1024:
                        tmp.unlink(missing_ok=True)
                        raise HTTPException(status_code=413, detail="Audio too large")
                    f.write(chunk)
    return tmp


class TranscribeBody(BaseModel):
    audio_url: Optional[str] = None
    language: Optional[str] = None
    task: str = "transcribe"  # transcribe | translate (to English)
    format: str = "srt"       # srt | vtt | json


@app.get("/")
async def root():
    return {
        "service": "FilmBuff ASR",
        "model": MODEL_SIZE,
        "device": DEVICE,
        "status": "ok",
        "endpoints": {
            "health": "GET /health",
            "transcribe": "POST /transcribe",
        },
    }


@app.get("/health")
async def health():
    return {
        "ok": True,
        "model_loaded": _model is not None,
        "model": MODEL_SIZE,
        "device": DEVICE,
    }


@app.post("/transcribe")
async def transcribe(
    # JSON body
    body: Optional[TranscribeBody] = None,
    # Or form fields
    audio_url: Optional[str] = Form(None),
    language: Optional[str] = Form(None),
    task: Optional[str] = Form("transcribe"),
    format: Optional[str] = Form("srt"),
    # Or file upload
    file: Optional[UploadFile] = File(None),
    # Optional auth header alternative: ?key=
    key: Optional[str] = None,
    x_api_key: Optional[str] = None,
):
    """
    Transcribe audio → timed subtitle.

    Preferred (from Cloudflare Worker):
      POST /transcribe
      Content-Type: application/json
      { "audio_url": "https://...", "language": "fa", "format": "srt" }

    Or multipart file upload.
    """
    provided_key = key or x_api_key
    # Also accept Authorization: Bearer <key>
    check_api_key(provided_key)

    url = (body.audio_url if body else None) or audio_url
    lang = (body.language if body else None) or language or LANGUAGE
    task_name = (body.task if body else None) or task or "transcribe"
    out_fmt = ((body.format if body else None) or format or "srt").lower()

    if task_name not in ("transcribe", "translate"):
        raise HTTPException(400, "task must be transcribe or translate")

    tmp_path: Optional[Path] = None
    try:
        if file is not None and file.filename:
            suffix = Path(file.filename).suffix or ".bin"
            tmp_path = Path(tempfile.gettempdir()) / f"asr-{uuid.uuid4().hex}{suffix}"
            content = await file.read()
            if len(content) > MAX_AUDIO_MB * 1024 * 1024:
                raise HTTPException(413, "Audio too large")
            tmp_path.write_bytes(content)
        elif url:
            if not url.startswith("http"):
                raise HTTPException(400, "audio_url must be http(s)")
            tmp_path = await download_audio(url)
        else:
            raise HTTPException(400, "Provide audio_url or file")

        model = get_model()
        t0 = time.time()
        segments_gen, info = model.transcribe(
            str(tmp_path),
            language=lang if lang and lang != "auto" else None,
            task=task_name,
            beam_size=BEAM_SIZE,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=400),
        )
        segments = list(segments_gen)
        elapsed = round(time.time() - t0, 2)

        if out_fmt == "json":
            return {
                "ok": True,
                "language": info.language,
                "language_probability": round(info.language_probability or 0, 3),
                "duration": round(info.duration or 0, 2),
                "elapsed_sec": elapsed,
                "segments": [
                    {
                        "start": round(s.start, 3),
                        "end": round(s.end, 3),
                        "text": (s.text or "").strip(),
                    }
                    for s in segments
                ],
            }

        if out_fmt == "vtt":
            text = segments_to_vtt(segments)
            return PlainTextResponse(text, media_type="text/vtt; charset=utf-8")

        # default SRT
        srt = segments_to_srt(segments)
        return PlainTextResponse(
            srt,
            media_type="application/x-subrip; charset=utf-8",
            headers={
                "X-Language": str(info.language or ""),
                "X-Duration": str(round(info.duration or 0, 2)),
                "X-Elapsed": str(elapsed),
            },
        )
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


@app.post("/transcribe-json")
async def transcribe_json(body: TranscribeBody, key: Optional[str] = None):
    """Explicit JSON-only endpoint (handy for Worker fetch)."""
    check_api_key(key)
    # Reuse main logic via internal call style
    from fastapi import Request
    # Simple re-implementation to avoid form parsing issues
    url = body.audio_url
    if not url:
        raise HTTPException(400, "audio_url required")
    tmp_path = await download_audio(url)
    try:
        model = get_model()
        t0 = time.time()
        segments_gen, info = model.transcribe(
            str(tmp_path),
            language=body.language if body.language and body.language != "auto" else None,
            task=body.task or "transcribe",
            beam_size=BEAM_SIZE,
            vad_filter=True,
        )
        segments = list(segments_gen)
        elapsed = round(time.time() - t0, 2)
        srt = segments_to_srt(segments)
        return {
            "ok": True,
            "srt": srt,
            "language": info.language,
            "duration": round(info.duration or 0, 2),
            "elapsed_sec": elapsed,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
