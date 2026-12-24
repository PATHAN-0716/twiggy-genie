FROM ghcr.io/astral-sh/uv:0.11.30 AS uv
FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy TWIGGY_DB=/data/twiggy.sqlite3 PORT=8000
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache && \
    useradd --system --create-home --uid 10001 genie && mkdir /data && chown genie /data
COPY twiggy ./twiggy
COPY data ./data
COPY static ./static
USER genie
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3)"
CMD ["sh","-c","exec .venv/bin/uvicorn twiggy.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1"]
