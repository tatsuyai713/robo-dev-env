#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
host=${ROBOT_HOST_WORKSPACE:-$PWD/dev-env}
# LWRCL_CHECKOUT: another LWRCL checkout (repository root) for the sil build, e.g. the pinned commit.
mkdir -p dev-env/artifacts/ci
out=dev-env/artifacts/ci
mounts=(--rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp
    -v "$host/..:/repo:ro" -v "$host/artifacts/ci:/out")
build='cmake -S /repo/ci/native -B /tmp/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DRobotSDK_DIR=/repo/sdk/cmake -DROBOT_BACKEND=native -DROBOT_TARGET=$1 -DCMAKE_INSTALL_PREFIX=/out/$1 &&
       cmake --build /tmp/build --parallel 2 &&
       cmake --install /tmp/build'
case ${1:-} in
  sil)
    docker run "${mounts[@]}" -v "${LWRCL_CHECKOUT:-$host/vendor/lwrcl}:/lwrcl:ro" --entrypoint bash \
      ghcr.io/tatsuyai713/robot-kde-base:1.0.2 -ec \
      "$build && ctest --test-dir /tmp/build --no-tests=error --output-on-failure &&
       timeout -k 2 30 bash /repo/ci/native/timing.sh" ci sil
    python3 ci/check_native.py "$out/native.csv" "$out/native.json" \
      --max-p99-us "${NATIVE_MAX_P99_US:-1000}" --max-miss-rate "${NATIVE_MAX_MISS_RATE:-0.01}"
    ;;
  qemu)
    tag=wrynose-c6e3a5c
    docker run "${mounts[@]}" "ghcr.io/tatsuyai713/lwrcl-yocto-sdk:$tag" bash -ec \
      'export CMAKE_TOOLCHAIN_FILE="$OECORE_NATIVE_SYSROOT/usr/share/cmake/OEToolchainConfig.cmake"
       test -f "$CMAKE_TOOLCHAIN_FILE"
       '"$build" ci yocto
    if [[ -x /usr/bin/qemu-aarch64-static && -z ${ROBOT_HOST_WORKSPACE:-} ]]; then
      emulator=/usr/bin/qemu-aarch64-static:/tools/qemu-aarch64-static:ro
    else
      emulator=robot-dev-lwrcl-tools:/tools:ro
    fi
    docker run --rm --network none --platform linux/arm64 --user "$(id -u):$(id -g)" \
      -v "$host/artifacts/ci/yocto:/apps:ro" -v "$emulator" \
      --entrypoint /tools/qemu-aarch64-static "ghcr.io/tatsuyai713/lwrcl-yocto:$tag" \
      -cpu cortex-a57 /apps/status | tee "$out/qemu.log"
    grep -Fq 'Native loopback OK' "$out/qemu.log"
    ;;
  *) echo "Usage: $0 sil|qemu" >&2; exit 2 ;;
esac
