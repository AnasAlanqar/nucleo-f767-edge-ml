cmake_minimum_required(VERSION 3.22)
project(nucleo_f767_edge_ml C ASM)

set(OPT_LEVEL "-O2" CACHE STRING "Optimisation flag (-O2, -Os, ...)")
option(ENABLE_ICACHE "Enable the I-cache at boot" ON)
option(ENABLE_DCACHE "Enable the D-cache at boot" ON)

set(CUBE ${CMAKE_SOURCE_DIR}/third_party/STM32CubeF7/Drivers)
set(DEV  ${CUBE}/CMSIS/Device/ST/STM32F7xx)
set(HAL  ${CUBE}/STM32F7xx_HAL_Driver)

set(CPU_FLAGS -mcpu=cortex-m7 -mthumb -mfpu=fpv5-d16 -mfloat-abi=hard)
set(BUILD_FLAGS_STR "${OPT_LEVEL} -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard")

add_library(hal STATIC)
foreach(m "" _cortex _rcc _rcc_ex _gpio _pwr _pwr_ex _flash _flash_ex _dma _uart _uart_ex
          _rng _crc _crc_ex _adc _adc_ex)
  target_sources(hal PRIVATE ${HAL}/Src/stm32f7xx_hal${m}.c)
endforeach()
target_include_directories(hal PUBLIC include ${HAL}/Inc ${DEV}/Include ${CUBE}/CMSIS/Include)
target_compile_definitions(hal PUBLIC STM32F767xx USE_HAL_DRIVER HSE_VALUE=8000000U)
target_compile_options(hal PUBLIC ${CPU_FLAGS} ${OPT_LEVEL} -g -ffunction-sections -fdata-sections)

add_custom_target(git_info
  COMMAND ${CMAKE_COMMAND} -DSRC=${CMAKE_SOURCE_DIR} -DOUT=${CMAKE_BINARY_DIR}/git_info.h
          -P ${CMAKE_SOURCE_DIR}/cmake/git_info.cmake
  BYPRODUCTS ${CMAKE_BINARY_DIR}/git_info.h)

function(add_firmware name)
  add_executable(${name}.elf ${ARGN}
    src/board.c src/syscalls.c src/system_stm32f7xx.c
    ${DEV}/Source/Templates/gcc/startup_stm32f767xx.s)
  add_dependencies(${name}.elf git_info)
  target_include_directories(${name}.elf PRIVATE ${CMAKE_BINARY_DIR})
  target_link_libraries(${name}.elf PRIVATE hal)
  target_compile_options(${name}.elf PRIVATE -Wall -Wextra -Wno-unused-parameter)
  target_compile_definitions(${name}.elf PRIVATE
    ENABLE_ICACHE=$<BOOL:${ENABLE_ICACHE}> ENABLE_DCACHE=$<BOOL:${ENABLE_DCACHE}>
    BUILD_FLAGS="${BUILD_FLAGS_STR}")
  target_link_options(${name}.elf PRIVATE ${CPU_FLAGS} --specs=nano.specs -u _printf_float
    -T${CMAKE_SOURCE_DIR}/linker/stm32f767zi.ld -Wl,--gc-sections
    -Wl,-Map=${name}.map -Wl,--print-memory-usage)
  set_target_properties(${name}.elf PROPERTIES
    LINK_DEPENDS ${CMAKE_SOURCE_DIR}/linker/stm32f767zi.ld)
endfunction()

add_firmware(bringup src/main_bringup.c)
