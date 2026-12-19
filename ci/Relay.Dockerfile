FROM ghcr.io/tatsuyai713/robot-kde-base:1.0.2
USER root
ENTRYPOINT []
RUN test -f /opt/zenoh-libs/lib/liblwrcl.so && test -f /opt/zenoh/lib/liblwrcl_cdr.a && \
    printf '%s\n' /opt/zenoh/lib /opt/zenoh-libs/lib >/etc/ld.so.conf.d/ci-lwrcl.conf && ldconfig
