FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git openssl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /robo-dev-env/dev-env
ENTRYPOINT ["./scripts/prepare-assets-in-container"]
