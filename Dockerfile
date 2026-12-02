FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.lock pyproject.toml ./
COPY src ./src
RUN pip install -r requirements.lock && pip install --no-deps . && useradd --uid 10001 --create-home researcher && mkdir /data && chown researcher /data
USER researcher
EXPOSE 8000
CMD ["uvicorn", "political_annotator.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

