FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends adb file \
    && rm -rf /var/lib/apt/lists/*
ENV HOME=/root
CMD ["adb", "nodaemon", "server"]
