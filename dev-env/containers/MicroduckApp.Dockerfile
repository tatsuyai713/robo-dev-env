FROM robot-dev:jazzy
USER root
ENV MICRODUCK_TOOLCHAIN=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    g++-aarch64-linux-gnu openssh-client nlohmann-json3-dev \
    && mkdir -p /opt/duck/include && cp -r /usr/include/nlohmann /opt/duck/include/ \
    && rm -rf /var/lib/apt/lists/*
