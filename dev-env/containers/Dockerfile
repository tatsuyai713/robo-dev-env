FROM ros:jazzy-ros-base AS ros
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends \
    ros-jazzy-rmw-zenoh-cpp ros-jazzy-ffmpeg-image-transport ros-jazzy-rosbag2-storage-mcap \
    ros-jazzy-foxglove-bridge ros-jazzy-rosgraph-msgs \
    && rm -rf /var/lib/apt/lists/*
ENV RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS2CLI_NO_DAEMON=1
WORKDIR /workspace
COPY scripts/ros-entrypoint /usr/local/bin/robot-entrypoint
ENTRYPOINT ["/usr/local/bin/robot-entrypoint"]
CMD ["bash"]

FROM ros AS dev
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build git ca-certificates python3-venv \
    libgl1 libegl1 libglfw3 libgl1-mesa-dri \
    && rm -rf /var/lib/apt/lists/*
COPY config/simulation.requirements.txt config/microduck.requirements.txt /tmp/
RUN python3 -m venv --system-site-packages /opt/sim && /opt/sim/bin/pip install --no-cache-dir -r /tmp/simulation.requirements.txt -r /tmp/microduck.requirements.txt
ENV PATH=/opt/sim/bin:$PATH

FROM dev AS mujoco-rl
COPY config/rl.requirements.txt /tmp/rl.requirements.txt
RUN pip install --no-cache-dir torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r /tmp/rl.requirements.txt

FROM rust:1.92-bookworm AS rust

FROM dev AS native-tools
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH=/usr/local/cargo/bin:$PATH CARGO_BUILD_JOBS=4
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config curl xz-utils unzip clang libclang-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/build
COPY config/sources.lock config/sources.lock
COPY scripts/fetch-sources scripts/fetch-sources
RUN scripts/fetch-sources core /opt/src

FROM native-tools AS idlc
RUN apt-get update && apt-get install -y --no-install-recommends bison flex libssl-dev libacl1-dev \
    && rm -rf /var/lib/apt/lists/*
RUN /opt/src/lwrcl/scripts/install_cyclonedds.sh --disable-shm --skip-iceoryx --skip-system-deps --jobs 4

FROM native-tools AS lwrcl
RUN cd /opt/src/lwrcl && ./scripts/install_zenoh.sh --skip-system-deps
COPY --from=idlc /opt/cyclonedds /opt/cyclonedds
RUN printf '%s\n' /opt/cyclonedds/lib > /etc/ld.so.conf.d/robot-idlc.conf && ldconfig \
    && cd /opt/src/lwrcl && ./build_libraries.sh zenoh install && ./build_data_types.sh zenoh install \
    && ./build_lwrcl.sh zenoh install \
    && printf '%s\n' /opt/zenoh/lib /opt/zenoh-libs/lib > /etc/ld.so.conf.d/robot-lwrcl.conf && ldconfig
WORKDIR /workspace

FROM native-tools AS android
ARG NDK_RELEASE=r28c
RUN curl -fL --retry 3 "https://dl.google.com/android/repository/android-ndk-${NDK_RELEASE}-linux.zip" -o /tmp/robot-ndk.zip \
    && unzip -q /tmp/robot-ndk.zip -d /opt && mv "/opt/android-ndk-${NDK_RELEASE}" /opt/android-ndk \
    && rm /tmp/robot-ndk.zip && rustup target add aarch64-linux-android
ENV ANDROID_NDK_HOME=/opt/android-ndk ANDROID_ABI=arm64-v8a ANDROID_API=31 JOBS=4
RUN cd /opt/src/lwrcl && ./scripts/install_zenoh_android.sh --jobs "$JOBS"
COPY --from=idlc /opt/cyclonedds /opt/cyclonedds
RUN cd /opt/src/lwrcl && ./build_all_android.sh zenoh
WORKDIR /workspace

