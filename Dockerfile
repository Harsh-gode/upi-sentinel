FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY sentinel ./sentinel
COPY scripts ./scripts
COPY sql ./sql
COPY lab ./lab

# Self-contained image: generate data, train the models, detect rings and build the forecast at build time
RUN python -m sentinel.simulator \
 && python -m sentinel.model > /dev/null \
 && python -m sentinel.graph > /dev/null \
 && python -m sentinel.forecast > /dev/null

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=90s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "sentinel.api:app", "--host", "0.0.0.0", "--port", "8000"]
