FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install ".[dev]"
COPY gateway ./gateway
COPY tests ./tests
CMD ["python", "-m", "gateway.main"]
