cmake_minimum_required(VERSION 3.22)
project(nucleo_f767_edge_ml C CXX ASM)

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

# --- TensorFlow Lite Micro benchmarks (needs scripts/gen_tflm.sh) ------------
set(TFLM_KERNELS "cmsis_nn" CACHE STRING "cmsis_nn or reference")
set(ARENA "dtcm" CACHE STRING "Tensor arena location: dtcm or axi")
set(BENCH_RUNS "50" CACHE STRING "Timed inferences per configuration")
set(TFLM ${CMAKE_SOURCE_DIR}/third_party/tflm-gen/${TFLM_KERNELS})

if(EXISTS ${TFLM})
  file(GLOB_RECURSE TFLM_SRC ${TFLM}/tensorflow/*.cc ${TFLM}/tensorflow/*.c)
  if(TFLM_KERNELS STREQUAL "cmsis_nn")
    file(GLOB_RECURSE NN_SRC ${TFLM}/third_party/cmsis_nn/Source/*.c)
    list(APPEND TFLM_SRC ${NN_SRC})
  endif()
  add_library(tflm STATIC EXCLUDE_FROM_ALL ${TFLM_SRC})
  target_include_directories(tflm PUBLIC ${TFLM} ${TFLM}/third_party/flatbuffers/include
    ${CUBE}/CMSIS/Include)
  target_compile_definitions(tflm PUBLIC TF_LITE_STATIC_MEMORY TF_LITE_DISABLE_X86_NEON
    NDEBUG TF_LITE_STRIP_ERROR_STRINGS)
  if(TFLM_KERNELS STREQUAL "cmsis_nn")
    target_compile_definitions(tflm PUBLIC CMSIS_NN)
    target_include_directories(tflm PUBLIC ${TFLM}/third_party/cmsis_nn
      ${TFLM}/third_party/cmsis_nn/Include)
  endif()
  target_compile_options(tflm PUBLIC ${CPU_FLAGS} ${OPT_LEVEL} -g
    -ffunction-sections -fdata-sections -fno-unwind-tables -fno-asynchronous-unwind-tables
    $<$<COMPILE_LANGUAGE:CXX>:-std=c++17 -fno-rtti -fno-exceptions -fno-threadsafe-statics>)

  set(ASSETS ${CMAKE_BINARY_DIR}/assets)
  set(PY ${CMAKE_SOURCE_DIR}/../host/.venv/bin/python)
  set(MODELS ${CMAKE_SOURCE_DIR}/../models)
  add_custom_command(OUTPUT ${ASSETS}/asset_sine.h ${ASSETS}/asset_person.h
    COMMAND ${PY} ${MODELS}/make_assets.py ${ASSETS}
    DEPENDS ${MODELS}/make_assets.py ${MODELS}/person_detect.tflite
            ${MODELS}/hello_world_int8.tflite)
  add_custom_target(assets DEPENDS ${ASSETS}/asset_sine.h ${ASSETS}/asset_person.h)

  foreach(model sine person)
    string(TOUPPER ${model} MODEL_UPPER)
    add_firmware(bench_${model} src/main_bench.cc)
    set_target_properties(bench_${model}.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
    add_dependencies(bench_${model}.elf assets)
    target_include_directories(bench_${model}.elf PRIVATE ${ASSETS})
    target_link_libraries(bench_${model}.elf PRIVATE tflm)
    target_compile_definitions(bench_${model}.elf PRIVATE MODEL_${MODEL_UPPER}
      ARENA_AXI=$<STREQUAL:${ARENA},axi> BENCH_RUNS=${BENCH_RUNS}
      KERNELS_NAME="${TFLM_KERNELS}" OPT_NAME="${OPT_LEVEL}")
  endforeach()
endif()

# --- Phase 6: C kernels ------------------------------------------------------
option(KERNELS_LTO "Link-time optimisation for the kernels firmware" OFF)
set(VECTORS ${CMAKE_BINARY_DIR}/vectors/vectors.h)
add_custom_command(OUTPUT ${VECTORS}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_BINARY_DIR}/vectors
  COMMAND ${CMAKE_SOURCE_DIR}/../host/.venv/bin/python ${CMAKE_SOURCE_DIR}/../bench/to_header.py ${VECTORS}
  DEPENDS ${CMAKE_SOURCE_DIR}/../bench/to_header.py)
add_custom_target(vectors DEPENDS ${VECTORS})
add_firmware(kernels src/main_kernels.c src/kernels.c)
set_target_properties(kernels.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
add_dependencies(kernels.elf vectors)
target_include_directories(kernels.elf PRIVATE ${CMAKE_BINARY_DIR}/vectors)
# No fused multiply-add contraction: rustc does not contract either.
option(KERNELS_UNROLL "Add -funroll-loops to kernels.c" OFF)
set(KERNEL_OPTS -ffp-contract=off)
if(KERNELS_UNROLL)
  list(APPEND KERNEL_OPTS -funroll-loops)
endif()
set_source_files_properties(src/kernels.c PROPERTIES COMPILE_OPTIONS "${KERNEL_OPTS}")
if(KERNELS_LTO)
  set_property(TARGET kernels.elf PROPERTY INTERPROCEDURAL_OPTIMIZATION TRUE)
endif()

# --- Phase 3: live demo firmware ---------------------------------------------
if(TARGET tflm)
  set(LIVE_BAUD "2000000" CACHE STRING "Baud rate of the live firmware")
  add_firmware(live src/main_live.cc src/proto.c)
  set_target_properties(live.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
  add_dependencies(live.elf assets)
  target_include_directories(live.elf PRIVATE ${ASSETS})
  target_link_libraries(live.elf PRIVATE tflm)
  target_compile_definitions(live.elf PRIVATE VCP_BAUD=${LIVE_BAUD}U)
endif()

# --- Phase 4: ST Edge AI (optional) ------------------------------------------
# Uses a locally installed X-CUBE-AI pack. ST's library and the generated code
# stay in the build directory: their licence does not allow redistribution.
set(XCUBEAI_DIR "$ENV{HOME}/STM32Cube/Repository/Packs/STMicroelectronics/X-CUBE-AI/10.2.0"
    CACHE PATH "X-CUBE-AI pack directory")
if(EXISTS ${XCUBEAI_DIR}/Utilities/linux/stedgeai AND TARGET assets)
  foreach(model sine person)
    string(TOUPPER ${model} MODEL_UPPER)
    set(TFL ${CMAKE_SOURCE_DIR}/../models/person_detect.tflite)
    if(model STREQUAL "sine")
      set(TFL ${CMAKE_SOURCE_DIR}/../models/hello_world_int8.tflite)
    endif()
    set(GEN ${CMAKE_BINARY_DIR}/stai/${model})
    add_custom_command(OUTPUT ${GEN}/net_${model}.c ${GEN}/net_${model}_data.c
        ${GEN}/net_${model}_data_params.c
      COMMAND ${XCUBEAI_DIR}/Utilities/linux/stedgeai generate --model ${TFL}
        --target stm32f7 --name net_${model} --output ${GEN}
        --workspace ${GEN}/ws --no-report
      DEPENDS ${TFL})
    add_firmware(stai_${model} src/main_stai.c ${GEN}/net_${model}.c
      ${GEN}/net_${model}_data.c ${GEN}/net_${model}_data_params.c)
    set_target_properties(stai_${model}.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
    add_dependencies(stai_${model}.elf assets)
    target_include_directories(stai_${model}.elf PRIVATE ${GEN}
      ${CMAKE_BINARY_DIR}/assets ${XCUBEAI_DIR}/Middlewares/ST/AI/Inc)
    target_link_libraries(stai_${model}.elf PRIVATE
      ${XCUBEAI_DIR}/Middlewares/ST/AI/Lib/GCC/ARMCortexM7/NetworkRuntime1020_CM7_GCC.a)
    target_compile_definitions(stai_${model}.elf PRIVATE MODEL_${MODEL_UPPER}
      ARENA_AXI=$<STREQUAL:${ARENA},axi> OPT_NAME="${OPT_LEVEL}")
  endforeach()
endif()

# --- Own model on ExecuTorch (optional) --------------------------------------
# Needs the ExecuTorch libraries (scripts/build_executorch.sh) and the exported
# model (train/export_executorch.py).
set(ML_DATA "$ENV{HOME}/nucleo-ml-data" CACHE PATH "Data, ExecuTorch source and build")
set(ET ${ML_DATA}/et-build)
set(OWN_MODEL "personnet" CACHE STRING "personnet or personnet_small")
if(EXISTS ${ET}/libexecutorch.a AND EXISTS ${ML_DATA}/${OWN_MODEL}.pte)
  set(PTE_H ${CMAKE_BINARY_DIR}/et/personnet_pte.h)
  add_custom_command(OUTPUT ${PTE_H}
    COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_BINARY_DIR}/et
    COMMAND python3 ${CMAKE_SOURCE_DIR}/../train/pte_to_header.py ${ML_DATA}/${OWN_MODEL}.pte ${PTE_H}
    DEPENDS ${ML_DATA}/${OWN_MODEL}.pte ${CMAKE_SOURCE_DIR}/../train/pte_to_header.py)
  add_firmware(live_et src/main_live_et.cc src/proto.c ${PTE_H})
  set_target_properties(live_et.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
  target_include_directories(live_et.elf PRIVATE ${CMAKE_BINARY_DIR}/et ${ML_DATA}
    ${ML_DATA}/executorch/runtime/core/portable_type/c10)
  target_compile_definitions(live_et.elf PRIVATE VCP_BAUD=${LIVE_BAUD}U C10_USING_CUSTOM_GENERATED_MACROS)
  target_compile_options(live_et.elf PRIVATE ${OPT_LEVEL}
    $<$<COMPILE_LANGUAGE:CXX>:-std=c++17 -fno-rtti -fno-exceptions -fno-threadsafe-statics>)
  # Operator libraries register themselves from constructors, so keep them whole.
  target_link_libraries(live_et.elf PRIVATE -Wl,--start-group
    -Wl,--whole-archive ${ET}/backends/cortex_m/libcortex_m_ops_lib.a -Wl,--no-whole-archive
    ${ET}/backends/cortex_m/libcortex_m_kernels.a
    ${ET}/backends/cortex_m/cmsis_nn-build/libcmsis-nn.a
    ${ET}/kernels/portable/libportable_kernels.a
    ${ET}/kernels/portable/cpu/util/libkernels_util_all_deps.a
    ${ET}/libexecutorch.a ${ET}/libexecutorch_core.a -Wl,--end-group)
endif()

# --- Own model on ST Edge AI (optional) --------------------------------------
# Needs X-CUBE-AI and train/export_onnx.py. Generated code stays in the build dir.
if(EXISTS ${XCUBEAI_DIR}/Utilities/linux/stedgeai AND EXISTS ${ML_DATA}/${OWN_MODEL}_int8.onnx)
  set(GEN ${CMAKE_BINARY_DIR}/stai/own)
  add_custom_command(OUTPUT ${GEN}/net_own.c ${GEN}/net_own_data.c ${GEN}/net_own_data_params.c
    COMMAND ${XCUBEAI_DIR}/Utilities/linux/stedgeai generate --model ${ML_DATA}/${OWN_MODEL}_int8.onnx
      --target stm32f7 --name net_own --output ${GEN} --workspace ${GEN}/ws --no-report
    DEPENDS ${ML_DATA}/${OWN_MODEL}_int8.onnx)
  add_firmware(live_stai src/main_live_stai.cc src/proto.c ${GEN}/net_own.c
    ${GEN}/net_own_data.c ${GEN}/net_own_data_params.c)
  set_target_properties(live_stai.elf PROPERTIES EXCLUDE_FROM_ALL TRUE)
  target_include_directories(live_stai.elf PRIVATE ${GEN} ${XCUBEAI_DIR}/Middlewares/ST/AI/Inc)
  target_link_libraries(live_stai.elf PRIVATE
    ${XCUBEAI_DIR}/Middlewares/ST/AI/Lib/GCC/ARMCortexM7/NetworkRuntime1020_CM7_GCC.a)
  target_compile_definitions(live_stai.elf PRIVATE VCP_BAUD=${LIVE_BAUD}U)
endif()
