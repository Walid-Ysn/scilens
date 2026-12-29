FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VERSION=2.1.3
WORKDIR /app

RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}" \
    && poetry config virtualenvs.create false
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root --no-interaction
COPY service_analyse ./service_analyse
COPY service_gestion ./service_gestion
COPY service_auth ./service_auth
COPY main.py ./main.py
COPY run_service.py ./run_service.py
COPY models ./models

EXPOSE 8000 8001 8002

CMD ["python", "run_service.py"]
