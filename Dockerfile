# Railway-friendly image for faster-whisper (CPU)
FROM python:3.11-slim-bookworm

# System deps for audio decoding (ffmpeg is critical)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Pre-download model at build time? (optional — increases image size)
# Uncomment if you want faster first request:
# ENV WHISPER_MODEL=small
# RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

ENV WHISPER_MODEL=small
ENV WHISPER_DEVICE=cpu
ENV WHISPER_COMPUTE=int8
ENV PORT=8000

EXPOSE 8000

# Railway injects $PORT
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT}
