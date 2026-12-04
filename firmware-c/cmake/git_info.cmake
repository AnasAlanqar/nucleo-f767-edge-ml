# Runs at every build so the banner hash is never stale. "-dirty" ignores
# results/ and Markdown, which change while measurements are being collected.
execute_process(COMMAND git -C ${SRC}/.. rev-parse --short=8 HEAD
                OUTPUT_VARIABLE HASH OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
execute_process(COMMAND git -C ${SRC}/.. status --porcelain -- . ":!results" ":!*.md" ":!docs"
                OUTPUT_VARIABLE CHANGES ERROR_QUIET)
if(NOT HASH)
  set(HASH "nogit")
elseif(CHANGES)
  set(HASH "${HASH}-dirty")
endif()
file(WRITE ${OUT}.tmp "#define GIT_HASH \"${HASH}\"\n")
execute_process(COMMAND ${CMAKE_COMMAND} -E copy_if_different ${OUT}.tmp ${OUT})
