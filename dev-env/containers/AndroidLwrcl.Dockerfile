FROM robot-dev-s1-build:ndk-r23c
ARG REVISION
LABEL org.opencontainers.image.source="https://github.com/tatsuyai713/robo-dev-env" \
      io.lwrcl.revision="$REVISION" io.lwrcl.android.armv7.api="19" io.lwrcl.android.arm64.api="31"
ENV ANDROID_NDK_HOME=/opt/android-ndk-r23c ANDROID_ABI=armeabi-v7a ANDROID_API=19
COPY --chmod=u+rwX,go+rX zenoh/ /opt/android/zenoh/
