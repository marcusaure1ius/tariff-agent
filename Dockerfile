FROM node:24-bookworm-slim AS build
WORKDIR /radar
COPY package*.json index.html vite.config.js ./
COPY public public
COPY src src
# Keep the install inside this build layer. On the shared test host even
# intermediate layers persist between releases. Only the static output is used.
RUN set -eu; \
    export npm_config_cache=/tmp/radar-build-cache; \
    npm ci --no-audit --no-fund; \
    npm run build; \
    test -s dist/index.html; \
    test -s dist/login/index.html; \
    rm -rf -- /radar/node_modules /tmp/radar-build-cache
FROM python:3.12-slim
WORKDIR /radar
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PATH=/radar/.venv/bin:$PATH TARIFF_DATA=/data
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-install-project
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && python -m playwright install --with-deps --only-shell chromium && useradd --create-home --uid 11001 radar && mkdir /data && chown radar /data
ENV RADAR_OCR_DATA=/radar/tessdata OMP_THREAD_LIMIT=1
COPY app/ocr.py app/ocr.py
RUN python app/ocr.py --install
# Keep Browser Use and the API dependency graphs isolated. Only the
# network-isolated browser service executes this interpreter.
COPY qa/browser/pyproject.toml qa/browser/uv.lock /radar/agent-browser/
RUN uv sync --project /radar/agent-browser --python /usr/local/bin/python --frozen --no-dev --no-install-project && uv cache clean
COPY --from=build /radar/dist dist
COPY app/*.py app/bank-root.crt app/
COPY scripts/init-test.py scripts/
USER radar
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8731"]
