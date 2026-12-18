FROM node:24-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends rclone && rm -rf /var/lib/apt/lists/* && corepack enable
WORKDIR /opt/vendor/lichtblick
COPY --chown=node:node vendor/lichtblick/ ./
COPY containers/lichtblick-fixed.patch /tmp/lichtblick-fixed.patch
RUN git apply --reverse --check /tmp/lichtblick-fixed.patch 2>/dev/null || git apply /tmp/lichtblick-fixed.patch
RUN chown node:node . && rm -r packages/mcap-portal packages/mcap-file-server
COPY --chown=node:node vendor/mcap-navigator/packages/ packages/
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 ELECTRON_SKIP_BINARY_DOWNLOAD=1 PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
USER node
RUN yarn install
RUN MCAP_RCLONE=/usr/bin/rclone node --no-experimental-require-module --import tsx --test packages/mcap-file-server/test/server.test.ts
COPY --from=observation . web/src/observation/
COPY containers/robot.webpack.ts web/robot.webpack.ts
ENV MCAP_ROOT=/bags
COPY scripts/lichtblick-entrypoint /usr/local/bin/robot-lichtblick
ENTRYPOINT ["/usr/local/bin/robot-lichtblick"]
