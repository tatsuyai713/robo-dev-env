FROM robot-dev:jazzy AS build
USER root
RUN curl -fsSL https://sh.rustup.rs -o /tmp/rustup && sh /tmp/rustup -y --profile minimal --default-toolchain 1.95.0
WORKDIR /src
COPY . .
RUN --mount=type=cache,target=/root/.cargo/registry CARGO_PROFILE_DEV_DEBUG=0 /root/.cargo/bin/cargo build --locked -j 4 -p robotd -p robotctl

FROM robot-dev:jazzy
COPY --from=build /src/target/debug/robotd /src/target/debug/robotctl /usr/local/bin/
