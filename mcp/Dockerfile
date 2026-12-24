FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MCP_HOST=0.0.0.0

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY config ./config
COPY features ./features
COPY main.py ./main.py
RUN mkdir -p /app/logs

EXPOSE 8001
CMD ["python", "main.py"]
