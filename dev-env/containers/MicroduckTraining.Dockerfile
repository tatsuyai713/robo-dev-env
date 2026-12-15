FROM nvidia/cuda:12.9.1-runtime-ubuntu24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git build-essential python3.12 python3.12-venv \
    && rm -rf /var/lib/apt/lists/*
RUN python3.12 -m venv /opt/uv && /opt/uv/bin/pip install --no-cache-dir uv==0.8.22
ENV PATH=/opt/uv/bin:$PATH UV_HTTP_TIMEOUT=600 UV_PYTHON=3.12
