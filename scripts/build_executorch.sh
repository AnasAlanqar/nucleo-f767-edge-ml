#!/usr/bin/env bash
# Build ExecuTorch for the Cortex-M7. Expects the v1.5.1 source in $HOME/nucleo-ml-data/executorch
# (with third-party/{flatbuffers,flatcc,gflags,json} and the xnnpack FXdiv, FP16, pthreadpool submodules).
set -e
R=$HOME/nucleo-f767-edge-ml; D=$HOME/nucleo-ml-data; V=$R/train/.venv-torch/bin
export PATH=$V:$HOME/.local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi/bin:$PATH
cmake -S $D/executorch -B $D/et-build -G Ninja -DCMAKE_TOOLCHAIN_FILE=$R/firmware-c/cmake/executorch-m7.cmake \
  -DEXECUTORCH_BUILD_PRESET_FILE=$D/executorch/tools/cmake/preset/arm_baremetal.cmake -DCMAKE_BUILD_TYPE=Release \
  "-DCMAKE_C_FLAGS_RELEASE=-O2 -DNDEBUG" "-DCMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG" \
  -DPYTHON_EXECUTABLE=$V/python > $D/et-config.log 2>&1 || { grep -A8 'CMake Error' $D/et-config.log | head -30; exit 1; }
cmake --build $D/et-build -j 12 > $D/et-build.log 2>&1 || { grep -m10 -B2 -E 'error:|FAILED|Error' $D/et-build.log | head -40; exit 1; }
find $D/et-build -name '*.a'
