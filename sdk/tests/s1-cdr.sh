#!/usr/bin/env bash
# Run in the desktop container against the ARM SDK headers and host CDR runtime.
set -euo pipefail
sdk=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
inc=/opt/android/zenoh/armeabi-v7a/include
cat >"$tmp/check.cmake" <<'CMAKE'
include("${sdk}/cmake/S1Cdr.cmake")
s1_cdr_header("${inc}/org/eclipse/cyclonedds/core/cdr/cdr_stream.hpp" "${out}")
CMAKE
cmake -Dsdk="$sdk" -Dinc="$inc" -Dout="$tmp/patched.hpp" -P "$tmp/check.cmake"
cat >"$tmp/read.cpp" <<'CPP'
#include <org/eclipse/cyclonedds/core/cdr/basic_cdr_ser.hpp>
#include <cassert>
#include <cstring>
using namespace org::eclipse::cyclonedds::core::cdr;
int main() {
    alignas(8) char bytes[24];
    const float color[] = {0, .4f, 1, 1};
    for (int offset = 0; offset < 8; ++offset) {
        std::memcpy(bytes + offset, color, sizeof color);
        basic_cdr_stream stream;
        stream.set_buffer(bytes + offset, sizeof color);
        for (float expected : color) {
            float actual = -1;
            assert(read(stream, actual));
            assert(actual == expected);
        }
    }
}
CPP
g++ -std=c++17 -fsanitize=alignment -fno-sanitize-recover=alignment \
    -I"$inc" -include "$tmp/patched.hpp" "$tmp/read.cpp" /opt/zenoh/lib/liblwrcl_cdr.a -o "$tmp/read"
"$tmp/read"
