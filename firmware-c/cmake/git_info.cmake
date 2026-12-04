# Runs at every build so the banner hash is never stale.
execute_process(COMMAND git -C ${SRC} describe --always --dirty --abbrev=8
                OUTPUT_VARIABLE HASH OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
if(NOT HASH)
  set(HASH "nogit")
endif()
file(WRITE ${OUT}.tmp "#define GIT_HASH \"${HASH}\"\n")
execute_process(COMMAND ${CMAKE_COMMAND} -E copy_if_different ${OUT}.tmp ${OUT})
