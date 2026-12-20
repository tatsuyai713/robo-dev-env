# BuildKit の local 出力で共有ライブラリのみを取り出す。Isaac イメージは変更しない。
FROM ubuntu:24.04 AS builder
RUN apt-get update && apt-get install -y --no-install-recommends g++ libvulkan-dev
COPY layer.cpp test_limits.cpp /src/
RUN g++ -std=c++17 -O2 -Wall -Wextra -Werror /src/test_limits.cpp -o /test_limits && /test_limits
RUN g++ -std=c++17 -O2 -fPIC -shared -fvisibility=hidden -Wall -Wextra -Werror \
    /src/layer.cpp -o /librobo_kit51.so

FROM scratch
COPY --from=builder /librobo_kit51.so /
COPY layer.json /
