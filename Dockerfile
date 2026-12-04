FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SPATIAL_HUB_STATIC_DIR=/app/frontend
ARG PIP_INDEX_URL=https://pypi.org/simple
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt
COPY backend/app ./app
COPY spatial_asset_hub ./spatial_asset_hub
COPY backend/sample_data ./sample_data
COPY --from=frontend /build/dist ./frontend
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
