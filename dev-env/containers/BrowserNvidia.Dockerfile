# syntax=docker/dockerfile:1
FROM robot-dev-desktop:kde
COPY --from=nvdec /out/ /
ADD --chmod=755 --checksum=sha256:79581a54c7473be17b0881feba5e62ce283d1934d8beb669d2bd43cfd9dfa4b0 https://raw.githubusercontent.com/tatsuyai713/kde-selkies-webtop-devcontainer/8e5ebede69051f1c697d6c843303c38e8374240e/files/ubuntu-root/usr/local/bin/check-nvdec /usr/local/bin/check-nvdec
