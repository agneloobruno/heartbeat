FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY agent ./agent
COPY monitor ./monitor

RUN useradd --create-home --uid 10001 dhm && chown -R dhm:dhm /app
USER dhm

CMD ["uvicorn", "monitor.main:app", "--host", "0.0.0.0", "--port", "8000"]
