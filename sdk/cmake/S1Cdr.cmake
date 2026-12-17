# Zenoh may deliver CDR at an arbitrary byte offset. The stream aligns its
# position relative to the payload, which does not align the underlying pointer.
# Use the existing memcpy path for scalars too (ARMv7 VFP loads can SIGBUS).
function(s1_cdr_header source output)
  file(READ "${source}" header)
  set(unsafe [=[  if (N > 1 || sizeof(T) > 4) {
    memcpy(reinterpret_cast<void*>(to),reinterpret_cast<const void*>(str.get_cursor()),sizeof(T)*N);
  } else {
    const T* from = reinterpret_cast<const T*>(str.get_cursor());
    *to = *from;
  }]=])
  string(REPLACE "${unsafe}" "  memcpy(to, str.get_cursor(), sizeof(T)*N);" header "${header}")
  if(header MATCHES "reinterpret_cast<const T[*]>[(]str.get_cursor")
    message(FATAL_ERROR "Review unaligned scalar reads in ${source}")
  endif()
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${source}")
  file(CONFIGURE OUTPUT "${output}" CONTENT "${header}" @ONLY)
endfunction()
