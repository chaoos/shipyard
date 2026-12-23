"""Build systems: a code's configure, build, install and test commands generated from data on its layers
([codes.C.cmake], [codes.C.by.VAR.VALUE.cmake], [codes.C.on.M.cmake], [codes.C.variants.V.cmake]; build_system =
"cmake"), with a record of every decision on the way: which layer set, changed, appended or removed what, and why
(render(explain=True), shipyard explain, the page's command view).

Merging, least specific layer first (code, by, on the machine, on the environment, variant): options and compilers
per name (the later layer wins), the flag lists and args appended (reset = [...] empties one first), generator,
install and tests replaced; unset = [...] removes options. An option's name may name a var: one option per element
of a list ("Kokkos_ARCH_{kokkos_arch}" = true), none for an empty one."""

from __future__ import annotations

from .cmake import (cache_bool, cache_compare, CACHE_SET, check_cmake, cmake_commands, CMAKE_KEYS, COMPILERS, configure_presets, decided_by,
                    dq, expand_name, FLAGS, INSTALL, LISTS, merge_cmake, NAME, NAME_TMPL, OPTION, option_text, parse_cache, PH, RESERVED,
                    resolve_preset, scan_cmake, SCAN_AGE, SCANNED, TESTS, visible_presets)
from .systems import (AC_ARG, check_system, configured_targets, DETECT, MAKE_ASSIGN, make_commands, MAKE_COPIES,
                      make_declared_targets, MAKE_DIR_KEYS, make_dirs, merge_make_dirs, merge_system, MESON_BUILD_TYPES, MESON_OPT,
                      path_check, path_problem, scan_autotools, scan_make, scan_meson, scan_project, SCANS, SPEC, system_commands,
                      value_word, wrapped)
from .flags import (ASSIGN, check_flags, COMPILER_VARS, env_notes, FLAG_PLACEHOLDERS, FLAG_VARS, FLAGS_INTO, MACHINE_FLAGS,
                    machine_flags_table, READ_ALWAYS, RUNS)
