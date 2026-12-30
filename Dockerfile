FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv/backend
COPY backend/ ./
RUN pip install --no-cache-dir .
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --create-home app && mkdir -p data && chown app data
USER app
ENV PORT=8000 STATIC_DIR=/srv/frontend/dist PYTHONPATH=/srv/backend
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn --factory app.main:create_app --host 0.0.0.0 --port $PORT"]
