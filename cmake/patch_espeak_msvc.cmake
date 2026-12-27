# MSVC does not implement the GCC/Clang __has_include_next operator.
# Keep the upstream fallback implementations and patch only the external
# project's compatibility headers. This also works on an existing checkout.
set(fallback "#if defined(_MSC_VER) && !defined(__has_include_next)\n#define __has_include_next(header) 0\n#endif\n\n")
file(GLOB headers "${ESPEAK_SOURCE_DIR}/src/include/compat/*.h")
if(NOT headers)
    message(FATAL_ERROR "eSpeak NG compatibility headers not found")
endif()
foreach(header IN LISTS headers)
    file(READ "${header}" content)
    string(FIND "${content}" "__has_include_next(" uses_operator)
    if(uses_operator EQUAL -1)
        continue()
    endif()
    string(FIND "${content}" "${fallback}" already_patched)
    if(already_patched EQUAL -1)
        file(WRITE "${header}" "${fallback}${content}")
    endif()
endforeach()
