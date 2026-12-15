ARG BASE=robot-dev-android:ndk-r28c
FROM ${BASE}
RUN curl -fsSL --retry 3 https://dl.google.com/android/repository/android-ndk-r23c-linux.zip -o /tmp/ndk.zip \
 && echo "e5053c126a47e84726d9f7173a04686a71f9a67a  /tmp/ndk.zip" | sha1sum -c - \
 && unzip -q /tmp/ndk.zip -d /opt -x '*/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-*' '*/prebuilt/linux-x86_64/sysroot/usr/lib/i686-*' '*/prebuilt/linux-x86_64/sysroot/usr/lib/x86_64-*' \
 && rm /tmp/ndk.zip
ENV ANDROID_NDK_HOME=/opt/android-ndk-r23c ANDROID_ABI=armeabi-v7a ANDROID_API=16
