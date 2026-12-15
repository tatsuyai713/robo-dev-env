FROM node:24-bookworm AS sources
WORKDIR /opt/robot
COPY config/sources.lock config/sources.lock
COPY scripts/fetch-sources scripts/fetch-sources
# Use the Shell-capable Lichtblick fork for the browser integration.
RUN ./scripts/fetch-sources lichtblick /opt/vendor
RUN git init -q /opt/nav && cd /opt/nav \
    && git fetch --depth=1 "$(awk '$1=="mcap"{print $3}' /opt/robot/config/sources.lock)" "$(awk '$1=="mcap"{print $4}' /opt/robot/config/sources.lock)" \
    && git checkout FETCH_HEAD -- packages

FROM node:24-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends rclone && rm -rf /var/lib/apt/lists/* && corepack enable
WORKDIR /opt/vendor/lichtblick
COPY --from=sources --chown=node:node /opt/vendor/lichtblick/ ./
RUN chown node:node . && rm -r packages/mcap-portal packages/mcap-file-server
COPY --from=sources --chown=node:node /opt/nav/packages/ packages/
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 ELECTRON_SKIP_BINARY_DOWNLOAD=1 PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
USER node
RUN yarn install
RUN MCAP_RCLONE=/usr/bin/rclone node --no-experimental-require-module --import tsx --test packages/mcap-file-server/test/server.test.ts
COPY containers/mcap-selection.patch /tmp/mcap-selection.patch
RUN patch -p1 --batch < /tmp/mcap-selection.patch
COPY containers/s1-led.patch /tmp/s1-led.patch
RUN patch -p1 --batch < /tmp/s1-led.patch
COPY --from=observation . web/src/observation/
COPY containers/robot.webpack.ts web/robot.webpack.ts
ENV MCAP_ROOT=/bags
COPY scripts/lichtblick-entrypoint /usr/local/bin/robot-lichtblick
ENTRYPOINT ["/usr/local/bin/robot-lichtblick"]
