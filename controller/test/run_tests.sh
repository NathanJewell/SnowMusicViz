#!/bin/sh
# All the host-side checks: the core on the test beat, the simulator library against it, index.html's look list.
set -e
cd "$(dirname "$0")/.."
mkdir -p build/simtest
g++ -O2 -std=gnu++17 -Wall -Wextra -Wdouble-promotion -I lib/SnowCore/src test/host_test.cpp lib/SnowCore/src/*.cpp -o build/host_test 2>&1 | grep -v "test/host_test.cpp" || true
./build/host_test build/simtest
python3 test/sim_test.py build/simtest
python3 test/check_sync.py
echo "all tests passed"
