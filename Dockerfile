FROM node:24-bookworm AS web
WORKDIR /project/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS app
WORKDIR /app
RUN useradd --create-home --uid 10001 workbench
COPY pyproject.toml ./
COPY src ./src
COPY --from=web /project/src/opsworkbench/web ./src/opsworkbench/web
RUN python -m pip install --no-cache-dir ".[gemini]" && mkdir -p /app/data && chown workbench:workbench /app/data
USER workbench
ENV OPS_DATA_DIR=/app/data
EXPOSE 8765
CMD ["python", "-m", "opsworkbench", "--host", "0.0.0.0"]
