FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

RUN addgroup --system app && adduser --system --ingroup app app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import aiogram, aiohttp, asyncpg, sqlalchemy"

COPY --chown=app:app . .
RUN python -m compileall -q bot scripts

USER app
EXPOSE 8080

CMD ["python", "-u", "-m", "bot.main"]
