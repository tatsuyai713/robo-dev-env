#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
src=dev-env/artifacts/mbedtls-s1
if [[ ! -d $src ]]; then
  git clone --depth 1 --recursive --shallow-submodules --branch mbedtls-3.6.8 https://github.com/Mbed-TLS/mbedtls.git "$src"
fi
[[ $(git -C "$src" rev-parse HEAD) == 82e69999f91126589a28b70dd75b69fbcabe2711 ]]
dir=dev-env/artifacts/ci/s1-safety
cmake -S "$src" -B "$dir" -DENABLE_TESTING=OFF -DENABLE_PROGRAMS=OFF
cmake --build "$dir" --target mbedtls --parallel 4
c++ -std=c++17 -pthread -Isdk/robot/s1 -I"$src/include" sdk/tests/s1_safety/test.cpp \
  -L"$dir/library" -lmbedtls -lmbedx509 -lmbedcrypto -o "$dir/test"
timeout 20 "${S1_PYTHON:-python3}" sdk/tests/s1_safety/loopback.py "$dir/test"
