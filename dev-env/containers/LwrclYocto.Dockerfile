ARG SDK_IMAGE=ghcr.io/tatsuyai713/lwrcl-yocto-sdk:wrynose-2433980
FROM robot-dev-lwrcl:jazzy AS native
COPY --from=robot-dev-microduck-app:local /opt/duck/include /opt/duck/include

FROM robot-dev-microduck-app:local AS emulator
RUN apt-get update && apt-get install -y --no-install-recommends qemu-user-static && rm -rf /var/lib/apt/lists/*

FROM ${SDK_IMAGE} AS cross
COPY --from=native /opt/duck/include /opt/duck/include
# The current SDK packages zenoh-c but omits the matching header-only C++ API
# and standalone CDR. Use the native headers and rebuild CDR for the target.
RUN --mount=from=native,source=/opt/zenoh,target=/native,ro \
    /usr/local/bin/sdk-entrypoint bash -ec '\
    p="$OECORE_TARGET_SYSROOT/opt/zenoh"; \
    if ! test -f "$p/include/zenoh.hxx"; then \
      grep -Fx "$(grep "^Version:" "$p/lib/pkgconfig/zenohc.pc")" /native/lib/pkgconfig/zenohc.pc; \
      cp -r /native/include/zenoh{,.hxx} "$p/include/"; \
    fi; \
    if ! test -f "$p/lib/liblwrcl_cdr.a"; then \
      cp -r /native/include/{dds,org} "$p/include/"; \
      cd "$(mktemp -d)"; \
      for file in "$OECORE_TARGET_SYSROOT"/usr/src/debug/cyclonedds-cxx/*/src/ddscxx/src/org/eclipse/cyclonedds/core/cdr/{basic_cdr_ser,cdr_stream,extended_cdr_v1_ser,extended_cdr_v2_ser,entity_properties}.cpp; do \
        $CXX -std=c++17 -fPIC -I"$p/include" -c "$file"; \
      done; \
      $AR rcs "$p/lib/liblwrcl_cdr.a" *.o; rm *.o; \
    fi'
