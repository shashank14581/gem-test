FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m appuser && mkdir -p /app/instance && chown appuser:appuser /app/instance
COPY --chown=appuser:appuser . .
USER appuser
EXPOSE 8000
CMD ["gunicorn","--workers","1","--bind","0.0.0.0:8000","app:app"]
