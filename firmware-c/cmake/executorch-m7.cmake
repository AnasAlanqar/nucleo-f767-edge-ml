# Toolchain for building the ExecuTorch libraries: same CPU/FPU flags as the firmware.
include(${CMAKE_CURRENT_LIST_DIR}/arm-none-eabi.cmake)
set(TARGET_CPU cortex-m7)
set(CMAKE_SYSTEM_PROCESSOR cortex-m7)
set(_m7 "-mcpu=cortex-m7 -mthumb -mfpu=fpv5-d16 -mfloat-abi=hard -ffunction-sections -fdata-sections")
set(CMAKE_C_FLAGS_INIT "${_m7}")
set(CMAKE_CXX_FLAGS_INIT "${_m7} -fno-unwind-tables -fno-rtti -fno-exceptions -fno-threadsafe-statics")
set(CMAKE_ASM_FLAGS_INIT "${_m7}")
