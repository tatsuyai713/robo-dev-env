ARG BASE_IMAGE=robot-dev-desktop-base:local
FROM ${BASE_IMAGE} AS prebuilt
FROM robot-dev:jazzy
COPY --from=prebuilt /opt/zenoh /opt/zenoh
COPY --from=prebuilt /opt/zenoh-libs /opt/zenoh-libs
RUN test -f /opt/zenoh/include/zenoh.hxx && test -f /opt/zenoh/lib/liblwrcl_cdr.a \
    && test -f /opt/zenoh/lib/libzenohc.so && test -f /opt/zenoh-libs/lib/liblwrcl.so \
    && printf '%s\n' /opt/zenoh/lib /opt/zenoh-libs/lib > /etc/ld.so.conf.d/robot-lwrcl.conf && ldconfig
