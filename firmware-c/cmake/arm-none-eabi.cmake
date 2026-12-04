set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_PROCESSOR arm)

if(DEFINED ENV{ARM_TOOLCHAIN_DIR})
  set(_bin "$ENV{ARM_TOOLCHAIN_DIR}/bin/")
else()
  set(_bin "$ENV{HOME}/.local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi/bin/")
endif()

set(CMAKE_C_COMPILER   ${_bin}arm-none-eabi-gcc)
set(CMAKE_CXX_COMPILER ${_bin}arm-none-eabi-g++)
set(CMAKE_ASM_COMPILER ${_bin}arm-none-eabi-gcc)
set(CMAKE_SIZE         ${_bin}arm-none-eabi-size)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
