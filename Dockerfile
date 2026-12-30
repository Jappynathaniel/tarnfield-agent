FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
WORKDIR /srv
COPY backend/pyproject.toml backend/uv.lock backend/
RUN cd backend && uv export --no-dev --frozen -o /tmp/req.txt && uv pip install --system -r /tmp/req.txt
COPY backend backend
COPY rules rules
COPY db db
COPY data data
COPY stubs stubs
COPY start.sh .
COPY --from=web /web/out web/out
CMD ["./start.sh"]
