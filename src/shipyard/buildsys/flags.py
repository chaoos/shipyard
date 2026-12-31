"""The flags of a machine and its environment, and notes on an environment's env.sh lines."""

from __future__ import annotations
import re

# ---- the flags of a machine and its environment ([machines.M.flags], [machines.M.envs.E.flags]): for every code
# built there, the first layer of the flag lists of a generated build system (the code's add to them; reset = […]
# in a layer drops them), and {cflags}, {cxxflags}, … for commands written by hand.
MACHINE_FLAGS = {"c": "C", "cxx": "C++", "fortran": "Fortran", "cuda": "CUDA", "hip": "HIP", "ld": "linker"}
FLAG_PLACEHOLDERS = {"c": "cflags", "cxx": "cxxflags", "fortran": "fflags", "cuda": "cudaflags", "hip": "hipflags", "ld": "ldflags"}
FLAGS_INTO = {  # (kind: the lists of each build system it goes into)
  "cmake": {"c": ["c_flags"], "cxx": ["cxx_flags"], "fortran": ["fortran_flags"], "cuda": ["cuda_flags"], "hip": ["hip_flags"], "ld": ["linker_flags"]},
  "make": {"c": ["cflags"], "cxx": ["cxxflags"], "fortran": ["fflags"], "ld": ["ldflags"]},
  "autotools": {"c": ["cflags"], "cxx": ["cxxflags"], "fortran": ["fflags"], "ld": ["ldflags"]},
  "meson": {"c": ["c_args"], "cxx": ["cpp_args"], "fortran": ["fortran_args"], "ld": ["c_link_args", "cpp_link_args"]},
}


def check_flags(t, where: str):
  """A flags table of a machine or environment: kind = ["-flag", …]."""
  if not isinstance(t, dict):
    raise ValueError(f"{where}: a table ({', '.join(MACHINE_FLAGS)}) = [\"-flag\", …]")
  for k, v in t.items():
    if k not in MACHINE_FLAGS:
      raise ValueError(f"{where}: {k!r}: one of {', '.join(MACHINE_FLAGS)}")
    if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
      raise ValueError(f"{where}.{k}: a list of flags, e.g. [\"-O3\", \"-march=native\"]")


def machine_flags_table(system: str, flags: dict) -> tuple[dict, dict]:
  """(the table of the machine's flags for a build system's merge, {list key: kind}); kinds it has no list for are left out."""
  into, table, kind_of = FLAGS_INTO.get(system, {}), {}, {}
  for kind, xs in (flags or {}).items():
    for key in into.get(kind, []):
      if xs:
        table[key], kind_of[key] = list(xs), kind
  return table, kind_of


# ---- the environment of a build (its env lines): what the compilers and build tools read of it, and whether it
# reaches them in this build (the page's Environment section, shipyard explain)
ASSIGN = re.compile(r"(?:^|[\s;&|(])(?:export\s+|declare\s+-x\s+)?([A-Za-z_][A-Za-z0-9_]*)\+?=")
FLAG_VARS = {"CFLAGS": ("c", "C", "c_args"), "CXXFLAGS": ("cxx", "CXX", "cpp_args"), "FFLAGS": ("fortran", "Fortran", "fortran_args"),
             "FCFLAGS": ("fortran", "Fortran", "fortran_args"), "CUDAFLAGS": ("cuda", "CUDA", None), "HIPFLAGS": ("hip", "HIP", None),
             "LDFLAGS": ("ld", "EXE_LINKER", "c?(?:pp)?_link_args")}
COMPILER_VARS = {"CC": "C", "CXX": "CXX", "FC": "Fortran", "CUDACXX": "CUDA", "HIPCXX": "HIP"}
READ_ALWAYS = {
  "HIPCC_COMPILE_FLAGS_APPEND": "read by hipcc on every compile, whatever the build system",
  "HIPCC_LINK_FLAGS_APPEND": "read by hipcc on every link, whatever the build system",
  "NVCC_APPEND_FLAGS": "read by nvcc on every call, whatever the build system",
  "NVCC_PREPEND_FLAGS": "read by nvcc on every call, whatever the build system",
  "CPATH": "read by gcc and clang on every compile: more include directories",
  "LIBRARY_PATH": "read by gcc and clang on every link: more library directories",
  "LD_LIBRARY_PATH": "where programs find shared libraries when they run (also the tests)",
  "CMAKE_PREFIX_PATH": "where CMake's find_package looks, at configure",
  "PKG_CONFIG_PATH": "where pkg-config looks (configure, CMake's and meson's pkg-config checks)",
  "MAKEFLAGS": "read by make on every call",
  "CMAKE_GENERATOR": "CMake's generator for a new build directory (unless -G)",
  "CMAKE_BUILD_PARALLEL_LEVEL": "cmake --build's parallel jobs (unless -j)",
}
RUNS = {"cmake": re.compile(r"(?:^|[\s;&|(])cmake\s+(?!--build|--install|-E\b|--version)"), "make": re.compile(r"(?:^|[\s;&|(])make\b"),
        "configure": re.compile(r"(?:^|[\s;&|(/])configure\b(?!\s*=)"), "meson": re.compile(r"\bmeson\s+setup\b")}


def env_notes(lines: list[str], commands: dict) -> list[dict]:
  """What becomes of the variables the env lines set that compilers and build tools read: [{line (its index), var,
  level (info, warn), note}]. commands: the final text of configure, build, install, test (what runs)."""
  text = "\n".join(str(commands.get(k) or "") for k in ("configure", "build", "install", "test"))
  runs = {k: bool(r.search(text)) for k, r in RUNS.items()}
  make_cmd = "\n".join(l for l in text.splitlines() if RUNS["make"].search(l))  # (make's own command lines: VAR=… there)
  out, seen = [], set()
  for i, line in enumerate(lines):
    if line.lstrip().startswith("#"):
      continue
    for var in dict.fromkeys(ASSIGN.findall(line)):
      if var in seen:
        continue
      notes = []  # (level, text)
      if re.search(rf"\$\{{?{var}\b", text) and (var in FLAG_VARS or var in COMPILER_VARS or var == "CPPFLAGS"):
        cl = next((l.strip() for l in text.splitlines() if re.search(rf"\$\{{?{var}\b", l)), "")
        notes.append(("info", f"the commands use it: {cl[:120]}"))
      elif var in FLAG_VARS:
        kind, lang, meson = FLAG_VARS[var]
        if runs["cmake"]:
          if re.search(rf"-DCMAKE_{lang}_FLAGS(?::\w+)?=", text):
            notes.append(("warn", f"ignored by CMake: the configure command sets -DCMAKE_{lang}_FLAGS, and CMake takes {var} only when nothing "
                                  f"sets them, as their initial value. Put them in flags.{kind} of the machine or environment: they go into "
                                  f"-DCMAKE_{lang}_FLAGS before the code's"))
          else:
            notes.append(("info", f"CMake takes it as the initial CMAKE_{lang}_FLAGS, at the first configure of a build directory only: a "
                                  f"change later does not reach a build configured before (Clean). flags.{kind} of the machine reaches every configure"))
        if runs["make"]:
          if re.search(rf"(?:^|\s){var}=", make_cmd):
            notes.append(("warn", f"replaced: the make command sets {var}=… itself (the code's flags), and that wins over the exported one. "
                                  f"Put them in flags.{kind} of the machine or environment: they go into {var} with the code's"))
          elif var != "CUDAFLAGS" and var != "HIPFLAGS":
            notes.append(("info", f"make: a Makefile's {var} += … adds to it; one that sets {var} = … itself drops it (then: the code's variables)"))
        if runs["configure"]:
          if re.search(rf"(?:^|\s){var}=", text) and not runs["make"]:
            notes.append(("warn", f"replaced: configure is given {var}=… (the code's flags), which wins over the exported one. Put them in "
                                  f"flags.{kind} of the machine or environment"))
          else:
            notes.append(("info", "configure takes it when it runs (a change later: Configure again)"))
        if runs["meson"] and meson:
          if re.search(rf"-D{meson}=", text):
            notes.append(("warn", f"ignored by meson: the setup command sets -D{meson if '?' not in meson else 'c(pp)_link_args'}, and meson takes {var} "
                                  f"only as its initial value. Put them in flags.{kind} of the machine or environment"))
          else:
            notes.append(("info", "meson takes it at the first setup of a build directory only (a change later: Clean)"))
      elif var == "CPPFLAGS":
        if runs["cmake"]:
          notes.append(("info", "CMake does not read CPPFLAGS"))
        if runs["make"] or runs["configure"]:
          notes.append(("info", "make and configure read it (a Makefile that sets CPPFLAGS = … itself drops it)"))
      elif var in COMPILER_VARS:
        lang = COMPILER_VARS[var]
        if runs["cmake"]:
          if re.search(rf"-DCMAKE_{lang}_COMPILER(?::\w+)?=", text):
            notes.append(("warn", f"ignored by CMake: the configure command sets -DCMAKE_{lang}_COMPILER"))
          else:
            notes.append(("info", f"CMake takes it as the {lang} compiler at the first configure of a build directory only (a change later: Clean)"))
        if runs["make"]:
          if re.search(rf"(?:^|\s){var}=", make_cmd):
            notes.append(("warn", f"replaced: the make command sets {var}=… itself"))
          else:
            notes.append(("info", f"make takes it for $({var}), unless the Makefile sets {var} itself"))
        if runs["configure"]:
          notes.append(("info", "configure takes it when it runs"))
        if runs["meson"]:
          notes.append(("info", "meson takes it at the first setup of a build directory only"))
      elif var in READ_ALWAYS:
        notes.append(("info", READ_ALWAYS[var]))
      if notes:
        seen.add(var)
        out.append({"line": i, "var": var, "level": "warn" if any(l == "warn" for l, _ in notes) else "info",
                    "note": "; ".join(n for _, n in notes)})
  return out
