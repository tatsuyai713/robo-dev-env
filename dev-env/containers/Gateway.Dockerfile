FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends nginx openssl libnss3-tools curl && rm -rf /var/lib/apt/lists/*
COPY config/gateway.conf /etc/nginx/nginx.conf
COPY --chmod=755 scripts/setup-tls /usr/local/bin/setup-tls
CMD ["nginx", "-g", "daemon off;"]
