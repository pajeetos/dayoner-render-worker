# Imba CPU worker for RunPod Serverless: video edits (HyperFrames: headless Chrome and ffmpeg) and funnel crawls
# (headless Chrome). The tools live here; the worker's own code comes with every job (handler.py), so this public
# image holds no product code and a new worker version needs no new image.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1

# The same ffmpeg (6.1), Python (3.12) and fonts as our own render server, so a video looks the same wherever it renders.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg python3 python3-venv ca-certificates curl fonts-dejavu-core fonts-dejavu-mono aubio-tools \
 && rm -rf /var/lib/apt/lists/*

# Node 22 (Ubuntu ships 18).
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# The speaker cut out for a big word behind them (matte.py): LiteRT and numpy in their own venv, where the worker
# looks for them.
RUN python3 -m venv /opt/dayoner-matte \
 && /opt/dayoner-matte/bin/pip install --no-cache-dir ai-edge-litert==2.3.0 numpy==2.5.5

# RunPod's handler library, apart from everything the worker runs.
RUN python3 -m venv /opt/handler \
 && /opt/handler/bin/pip install --no-cache-dir runpod==2.1.0

# The worker's packages at the versions our server runs (its package.json and lockfile), and Chrome with the system
# libraries it needs.
WORKDIR /app
COPY package.json package-lock.json ./
RUN apt-get update && apt-get install -y --no-install-recommends unzip xz-utils \
 && PUPPETEER_SKIP_DOWNLOAD=1 npm ci --omit=dev --no-audit --no-fund \
 && npx puppeteer browsers install chrome --install-deps \
 && npx puppeteer browsers install chrome-headless-shell --install-deps \
 && ls /root/.cache/puppeteer/chrome/*/chrome-linux64/chrome /root/.cache/puppeteer/chrome-headless-shell/*/chrome-headless-shell-linux64/chrome-headless-shell \
 && rm -rf /var/lib/apt/lists/* /root/.npm

# world3d ("2000s game" 3D videos): three.js and the engine's free assets (Rocketbox people, MIT; Kenney and Poly Haven,
# CC0; licences in /opt/world3d/licenses). The engine's own code comes with each job (world3d-pack.mjs).
# v2 (28.11): 17 people (kids, older people, a boss, a courier); aubio-tools above finds the music's beats for the cuts.
RUN mkdir -p /opt/world3d \
 && curl -fsSL https://github.com/pajeetos/dayoner-render-worker/releases/download/world3d-assets-v2/world3d-assets.tar.gz | tar xz -C /opt/world3d \
 && ls /opt/world3d/assets/people/*.glb /opt/world3d/vendor/three/build/three.module.js
ENV W3D_HOME=/opt/world3d

COPY models ./models
COPY handler.py ./

CMD ["/opt/handler/bin/python", "-u", "/app/handler.py"]
