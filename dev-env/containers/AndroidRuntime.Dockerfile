ARG SDK_IMAGE=robot-dev-s1:ndk-r23c
FROM ${SDK_IMAGE} AS sdk
RUN set -eu; \
    for abi in armeabi-v7a arm64-v8a; do \
      dest=/runtime/$abi/lib; mkdir -p "$dest"; \
      cp -L /opt/android/zenoh/$abi/lib/*.so "$dest/"; \
      if [ "$abi" = armeabi-v7a ]; then ndk=/opt/android-ndk-r23c; triple=arm-linux-androideabi; \
      else ndk=/opt/android-ndk; triple=aarch64-linux-android; fi; \
      cp "$ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/$triple/libc++_shared.so" "$dest/"; \
    done; \
    cd /runtime; sha256sum */lib/*.so > SHA256SUMS

FROM scratch
ARG REVISION
LABEL org.opencontainers.image.source="https://github.com/tatsuyai713/robo-dev-env" \
      io.lwrcl.revision="$REVISION" io.lwrcl.android.armv7.api="19" io.lwrcl.android.arm64.api="31"
COPY --from=sdk /runtime/ /runtime/
