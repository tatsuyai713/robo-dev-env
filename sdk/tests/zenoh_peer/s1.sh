#!/usr/bin/env bash
# Exercise the device launcher in a disposable Linux container with loopback only.
set -euo pipefail
cd "$(dirname "$0")/../.."
docker run --rm -i --network none --pull never -v "$PWD:/sdk:ro" robot-dev-lwrcl-native:local bash -se <<'TEST'
cd /tmp
# The S1 command takes no arguments. Supply the peer fixture's role from its working directory.
cat > main.cpp <<'CPP'
#define main peer_main
#include "/sdk/tests/zenoh_peer/peer.cpp"
#undef main
#include <filesystem>
#include <fcntl.h>
#include <unistd.h>
int main(int argc,char** argv) {
    if (geteuid()!=29051 || getegid()!=29051 || fcntl(3,F_GETFD)!=-1 || errno!=EBADF) return 3;
    char ch;
    if (read(0,&ch,1)!=0) return 4;
    auto role=std::filesystem::current_path().filename().string();
    char* args[]={argv[0],role.data(),nullptr};
    return peer_main(2,args);
}
CPP
mkdir -p bin lib /data/s1-launcher/{.incoming,work}
chown 29051:29051 /data/s1-launcher/work
chmod 700 /data/s1-launcher/{.incoming,work}
g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/opt/zenoh-libs/include -I/opt/zenoh/include main.cpp \
  -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -llwrcl -lstd_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o bin/node
LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib ldd bin/node | awk '$3 ~ /^\/opt\/zenoh/ {print $3}' | xargs -r cp -L -t lib
PYTHONPATH=/sdk/tools python3 -B - <<'END'
from pathlib import Path
from s1_onboard import pack
Path('/data/s1-launcher/.incoming/bundle').write_bytes(pack(Path.cwd()))
END
launcher=/sdk/tools/s1_project_device.py
echo TEST > /data/s1-launcher/unit-id
for role in first second; do python3 -B "$launcher" deploy "$role"; done
for role in first second; do python3 -B "$launcher" start "$role"; done
sleep 5
for role in first second; do
    log=/data/s1-launcher/work/projects/$role/app.log
    cat "$log"
    grep -Eq "^$role received=([3-9]|[1-9][0-9]+)$" "$log"
done
TEST
