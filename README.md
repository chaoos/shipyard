# Shipyard

Gets code to the machines (this one, a GPU workstation, daint, a test system, ...) and builds it
there, in the machine's environments (modules, uenv, spack: whatever their `env` lines or `wrapper`
load) and against your other codes (e.g. openQCD against QUDA). It also runs *studies* (scaling
runs and parameter scans) as Slurm job arrays on what it built, and collects their results. A CLI and
a web page share one database.

Standard library only, Python 3.11 or newer. Licensed under the GPL v3.

## Install and use

```bash
pip install -e ~/projects/shipyard     # in a venv, or: pipx install -e ~/projects/shipyard
# without installing: PYTHONPATH=~/projects/shipyard/src python3 -m shipyard …
```

```bash
cp src/shipyard/shipyard.example.toml ~/.config/shipyard/shipyard.toml   # then edit (or add them on the page)
shipyard status                    # codes x machines: what is built where, what is stale and why
shipyard status @daint --stale     # a filter (quda, @*%gnu, quda:debug; --failed --running --never); --by machine
shipyard update openqcd@daint      # what is needed: quda@daint first if it is stale; follows the log
shipyard update quda:debug@gpu7 -d # in the background (log -f, status or the page follow it)
shipyard configure quda@daint      # one stage alone: configure, build, install, test or clean
shipyard show openqcd@mi300        # the env.sh and build.sh it would run (--resolve: ask for the root)
shipyard explain kronos@daint       # how each command came about: layers, flags, values and why
shipyard remote -v                 # new commits on the remotes? not pushed, uncommitted (--fetch)
shipyard study plan strong-daint   # a study: what Run would do, its jobs, the builds they need, node-hours, problems
shipyard study verify strong-daint # its step scripts on the machines: run env loads, programs there, ldd finds their libraries
shipyard study run strong-daint --next --on daint  # a repeat of each data point first: does it run, do its values come back?
shipyard study run strong-daint # the rest: builds what is missing, then submits the jobs (--point, --state, --values …)
shipyard study status strong-daint # its repeats by state, by machine; each data point's attempt that counts (--all)
shipyard study runs strong-daint # its Runs: their attempts by state, when, their notes (--note, --dont-count)
shipyard activity --since last     # what happened since you last looked (--study, --machine, --code; --outcomes; --seen)
shipyard attention                 # what needs you, numbered, each with its command (--dismiss N)
shipyard serve                     # the same as a page: http://localhost:8766/?token=…
shipyard phone                     # that page on your phone: a QR code to scan (Tailscale on both)
```

Also: `log [--phase P] [-f]`, `builds`, `cancel`, `check`, `warnings`/`errors`, `build-type`,
`prune`, `renamed`, `connect`; `shipyard -h` and `shipyard CMD -h` explain them. State (SQLite
database, build logs, access token) lives in `~/.shipyard` (`--state-dir`).

## Configuration

TOML: `-c`, `$SHIPYARD_CONFIG` or `~/.config/shipyard/shipyard.toml`, plus every file in `machines/`
and `codes/` next to it and `include = [globs]` (best in a git repository of its own). It is read
again whenever it changes and can be edited by hand or on the page. Unknown keys and placeholders are
errors. See [`shipyard.example.toml`](src/shipyard/shipyard.example.toml).

- **`[machines.M]`:** `title` (the name shown; none: M, its id, which files and the directories go by),
  `host` (ssh host; none: this computer), `root`, `wrapper` (a command prefix the
  whole build runs inside, e.g. `uenv run --view=default prgenv-gnu/24.11:v1 --`, optionally after
  `srun …` to build on a compute node), `vars`, `jobs`, `max_builds` (default 1), `description`,
  `flags` (below).
- **`[machines.M.envs.E]`, environments** (compilers, module sets, a uenv): `env` (shell lines that
  load it), `vars` (merged over the machine's), `wrapper` and `jobs` (replace the machine's),
  `flags` (after the machine's), `description`. Every machine needs at least one; without one nothing is built there. A code is
  built in each environment as the target `M%E` (Spack's spelling: `quda@daint%gnu:debug`;
  `quda@daint` is all of daint's). `needs` stay within the environment.
- **A broken environment** stops a build before anything is configured: a line of env.sh (the env lines of
  the machine, environment and code) that fails, e.g. a command not found (a missing `\` in a
  `module load` over several lines) or a module that does not load, is shown with its line number and what
  it printed. Lines of a script it sources are left to that script.
- **`[codes.C]`:** `title` (as a machine's), `path` (the local clone), `configure`, `build`, `install`, `test`, `test_wrapper`,
  `test_on_build`, `env`, `vars`, `needs` (`["quda"]` or `{quda = "debug"}`), `build_type`,
  `requires_env` (variables the environment must set, e.g. `["MPI_HOME", "GCC"]`; checked after
  loading it, before configuring), `machines`/`envs` (where it is built), `branch`/`current`,
  `description`. A repository with its own scripts needs no translation:
  `env = "source {src}/01-work/env.sh"`, `build = "bash 01-work/build.sh"`.
  To build only some targets: `build_target` (a build command with `{build_target}`, the targets
  separated by spaces, e.g. `make -j {jobs} {build_target}`; the make, CMake, Meson and autotools
  defaults have one) and optionally `install_target` (an install command run after it; without one
  such a build has no install step, its runs use the build directory, `{build}`). `targets`
  (*build only these targets*, e.g. `["check2"]`) makes every build of the code, variant or machine
  such a build: the most specific layer that sets it wins, `[]` (`*` in the form) builds all of
  them again. A study's own targets (below) replace them. Like `build` they can be set per layer.
  (`{target}` is the machine target `M%E`, hence `{build_target}`.)
  To run single tests: `test_target` (a test command with `{test_target}`, the test name or regex,
  shell-quoted: e.g. `ctest --test-dir {build} --output-on-failure -R {test_target}`) and
  `test_targets` (tests or regexes offered first, e.g. `["invert_test.*"]`). The names offered come
  from `list_targets` and `list_tests`: commands that print them (`cmake --build {build} --target
  help`, `ctest --test-dir {build} -N`; make's `... name`, ninja's `name: phony`, ctest's `Test #1:
  name`, or a name per line), run in the build directory on the machine after every build (also of
  some targets) and configure, and with *List*.
  Commands before a step, with any build system (also a generated one): `pre_configure`,
  `pre_build`, `pre_install`, `pre_test` (shell lines, e.g. `pre_configure = "./autogen.sh"`), run
  in that step's script just before its command (in `{src}`, after the environment is loaded; a
  failing line fails the step, a `cd` carries over to the step's command). Like `build` they can be set per layer, the most specific one
  wins. Changing one makes the build stale (`pre_configure`: configured anew). A `pre_X` without an
  `X` step is an error.
  `tunnel`: downloads of the build through shipyard (Tunnel, below): a list of hosts
  (`["gitlab.jsc.fz-juelich.de"]`, `*.example.org`, `host:8443`: git to them only) or `"all"`; the
  most specific layer that sets it wins, `[]` (`none` in the form) switches it off.
- **Layers**, from general to specific: machine, environment, code, `[codes.C.by.VAR.VALUE]` (for the
  machines or environments whose var VAR has that value, e.g. the Kokkos backend by
  `vars = { gpu = "nvidia" }`; `unset` for those that do not set the var at all, `default` for the rest), `[codes.C.on.M]` or `[codes.C.on."M%E"]`,
  `[codes.C.variants.V]` (another build of the same code, e.g. debug). `env` lines add up (including
  those of the codes it needs), `vars` are merged, `configure`, `build`, `wrapper` and `needs` are
  replaced.
- **Vars** are your own placeholders: `vars = { gpu_arch = "sm_90" }` makes `{gpu_arch}` mean `sm_90`.
  *Build vars* (`vars` of a machine, environment or code layer) are replaced in the build's settings
  (env lines, the commands, wrappers, other vars) and, through the build, in its runs (a study's job
  script, input files, run settings); a code chooses its `by` tables by the machine's. A value may
  use other placeholders (`{root}`, another var); a list becomes its elements separated by spaces.
  *Run vars* (`vars` of `[… .run]`, below) are only for running: the job script, input files and run
  settings, not the build, so changing one rebuilds nothing. The placeholders lists of the codes
  form and the study form show each var with where it is set.
- **Flags of a machine or environment** (`flags = { cxx = ["-Wno-error=unused-parameter"] }`; kinds
  `c`, `cxx`, `fortran`, `cuda`, `hip`, `ld`; those of the machine, then the environment's): for every
  code built there, before the code's own. A generated build system puts them into its flag lists as
  their first layer: CMake's `-DCMAKE_CXX_FLAGS` (`ld`: `-DCMAKE_EXE_LINKER_FLAGS`), make's and
  configure's `CXXFLAGS=…`, meson's `-Dcpp_args` (`ld`: `c_link_args` and `cpp_link_args`); a layer
  of the code drops them with `reset = ["cxx_flags"]`, and *Commands* shows them in the machine's
  colour. Commands written by hand use `{cflags}`, `{cxxflags}`, `{fflags}`, `{cudaflags}`,
  `{hipflags}`, `{ldflags}`. Unlike `export CXXFLAGS=…` in `env`, which a build system ignores once
  it is given flags of its own (CMake also reads it only at the first configure of a build directory).
- **Placeholders:** `{src}`, `{build}`, `{prefix}`, `{jobs}`, `{root}`, `{machine}`, `{env}`,
  `{code}`, `{variant}`, every var, and `{quda.prefix}`, `{quda.src}`, `{quda.build}` of the codes
  it needs; `${VAR}` stays a shell variable. Lists are joined with spaces, `true`/`false` become
  `ON`/`OFF`. `{name|pattern}` repeats the pattern per element (`*`), and gives nothing for an empty
  or unset var: `{kokkos_arch|-DKokkos_ARCH_*=ON}`. `{build_type}`, `{cmake_build_type}`
  (`-DCMAKE_BUILD_TYPE=…` or nothing): with `build_type` set, a configure command must use one.
- **CMake codes** (`build_system = "cmake"` on the code): the commands are generated from
  `[cmake]` tables on the code and its layers (`[codes.C.cmake]`, `[codes.C.by.gpu.nvidia.cmake]`,
  `[codes.C.on."M%E".cmake]`, `[codes.C.variants.V.cmake]`), merged from general to specific:
  `options` (`Kokkos_ENABLE_CUDA = true`, true/false become ON/OFF) and `compilers`
  (`{ CXX = "amdclang++" }`) per name, the later layer wins; `unset = ["Kokkos_ENABLE_OPENMP"]`
  removes an option; `c_flags`, `cxx_flags`, `cuda_flags`, `hip_flags`, `fortran_flags`,
  `linker_flags` and `args` (more words for configure) are appended, `reset = ["cxx_flags"]` drops
  what the layers before added; `generator` (e.g. `"Ninja"`), `install` and `tests` (true/false)
  are replaced; `preset = "NAME"` (replaced too) adds `--preset NAME`: a configure preset of the
  project's `CMakePresets.json` (with what it inherits; not a hidden one, nor one only in
  `CMakeUserPresets.json`, which a checkout does not have), the options here win over its
  `cacheVariables`, shipyard's install directory over its. Without `install`/`tests`, the project
  decides: an install step if its CMake files (tracked, in the local clone) have `install(` rules,
  a test step if they have `enable_testing`, `include(CTest)` or `add_test`. An option's name may name a var: `"Kokkos_ARCH_{kokkos_arch}" = true` gives one
  option per element of the list (none for an empty one). `CMAKE_BUILD_TYPE`, the `CMAKE_*_FLAGS`
  and `CMAKE_*_COMPILER` are set through `build_type`, the flag lists and `compilers`.
  Generated: `cmake -S {src} -B {build} -G … {cmake_build_type} -DCMAKE_INSTALL_PREFIX={prefix} …`,
  `cmake --build {build} -j {jobs}` (and `--target {build_target}`), `cmake --install {build}`,
  `ctest --test-dir {build} -j {jobs} --output-on-failure` (and `-R {test_target}`), the lists of
  targets and tests. A command written by hand in any layer (`configure = "…"`) replaces the
  generated one. On the page: the code's *build system*, and *CMake* in each layer of its form
  (options as `NAME = value` lines, flags separated by spaces, *reset* per list); it offers the
  options the project declares (`option()`, `set(… CACHE …)`) and those in CMake's caches of its
  builds, and its presets.
- **make, autotools and meson codes** (`build_system = "make"`, `"autotools"`, `"meson"`): likewise
  from `[make]`, `[autotools]`, `[meson]` tables on the code and its layers (maps per name, the later
  layer wins, `unset` removes; flag lists appended, `reset` drops; the rest replaced).
  - `[make]`: `variables` go on the command line (`make OPT=-O3`: over the Makefile's own
    assignments), `environment` and the flags (`cflags`, `cxxflags`, `fflags`, `cppflags`,
    `ldflags`) into make's environment (`CFLAGS="…" make …`), so that a Makefile's `CFLAGS += …`
    and `?=` keep its own; one that sets `CFLAGS = …` itself ignores them (*explain* notes it: use
    `variables` then). `dir` (`-C`), `file` (`-f`), `targets` (what a build makes by default; replaced, not appended; to
    build fewer, the code's `targets`),
    `prefix_var` (`make install PREFIX={prefix}`; found in the Makefile: `PREFIX` or `prefix`),
    `install_target`, `test_target` (default: the Makefile's `test` or `check`); `programs`,
    `libraries`, `headers` (files the build makes, relative to its directory) are copied into
    `{prefix}/bin`, `lib`, `include` at install, also without an install target. No configure step.
    A long command is written a part per line.
  - Several Makefiles: `[codes.C.make.dirs.DIR]`, one make call per directory (`make -C DIR`), one
    after the other in the order they are first written; the top of `[make]` is what every directory
    gets, a directory's table adds its own (`file`, `targets`, `variables`, flags, `programs`, its
    install and test). In a layer, a directory's own settings win over the top of that layer's
    `[make]`; a later layer wins over an earlier one; `skip = true` leaves a directory out
    (`[codes.C.variants.V.make.dirs."devel/quda"] skip = true`). With directories, `dir`, `file`,
    `targets` and the copied files belong to each directory, not the top. A Build of some targets
    (the code's `targets`, a study's, a *Build target*) runs each in the directory whose `targets`
    name it, and studies offer those targets. E.g.
    openQxD:

    ```toml
    [codes.openqxd.make]
    variables = { QUDA_BUILD = "{quda.build}" }

    [codes.openqxd.make.dirs.main]
    variables = { USE_QUDA = "yes", PRIMME_HOME = "{primme.prefix}", PRIMME_INCLUDE = "{primme.prefix}/include" }
    targets = ["meson_new"]
    programs = ["meson_new"]

    [codes.openqxd.make.dirs."devel/quda"]
    targets = ["check2"]
    programs = ["check2"]
    ```

    On the page every Makefile is a block of its own, also a single one: *+ Add directory with
    Makefile*, its directory (`.`: the source itself; offered: those of the clone with a Makefile),
    then its targets (the Makefile's, click to add), variables and programs, the rest behind
    *+ links*; with several, *Settings for every Makefile* holds what all of them get. A code written
    with one Makefile at the top of `[make]` shows as such a block, and is saved so (the same
    commands).
  - `[autotools]`: `enable = { shared = true, fast = false }` (`--enable-shared --disable-fast`,
    a value: `--enable-x=value`), `with = { mpi = "/opt/mpi", blas = false }` (`--with-mpi=/opt/mpi
    --without-blas`), `variables` (`CC=mpicc` as arguments of configure), the flags (`fflags` is
    `FCFLAGS`) and `args`. configure runs in `{build}` (out of the source) with
    `--prefix={prefix}`; `bootstrap` (`autoreconf -fi` first if the source has no configure script;
    default: if the repository has none); then `make`, `make install`, `make check`.
  - `[meson]`: `options` (`-Dname=value`), `c_args`, `cpp_args`, `fortran_args`, `c_link_args`,
    `cpp_link_args`, `args`, `backend`; `build_type` becomes `--buildtype` (Release: `release`,
    RelWithDebInfo: `debugoptimized`, …); `meson setup` (with `--reconfigure` once configured),
    `meson compile`, `meson install`, `meson test`.
  Without `install`/`tests`, the project decides (an install target or `install : true`, a test
  target or `test()`). The form offers the names the project declares: the variables its Makefiles
  assign, configure's `--enable`/`--with`, meson's options.
- **Why a command looks as it does:** `shipyard explain quda@daint [-c configure]` lists the build's
  layers in order (a later one wins: which table, which file, what each decided), the layers that
  do not apply and why (another var value, machine or variant), how each value came about (set,
  changed, appended, reset, unset, layer by layer), and each command: generated or written where,
  each part with the key and layer it comes from, and every placeholder's value and source.
  On the page: a build's *Commands* tab (the next build's commands, each part in the colour of its
  layer, its history on hover; a click on a placeholder goes to its row under *Placeholders*, where its
  value comes from, highlighted), and *Commands* in a code's form: the same for any of its builds,
  with the form as it is (not saved yet), updated as you type; a layer's table there jumps to its
  block, and *Write by hand…* copies a generated command into `on M%E` of that build to change it.
  Beside the code's form, as beside a study's, every placeholder its builds have, with its value in one
  of them (chosen there) and the step that defines it (⚙ the machine, · shipyard); a click writes it
  where the cursor is. On top of each step: the placeholders it defines, and those it can use.
  It also shows what the project declares (options, install rules, tests, presets) and CMake's
  cache: `CMakeCache.txt` in the build directory, read after every configure (also of codes whose
  commands are written by hand, and with *Read again*): each option asked for, as asked or not
  (another value: the project forces its own, or the cache is older; *not declared*: misspelt or
  unused; a click on one, or on its name, says what it means and what to do; a compiler by its name
  is as asked when CMake found it at a full path, and CMake's own `CMAKE_*` need no declaration),
  and all its entries.
  And the build's *Environment*: its `env` lines layer by layer, and what becomes of the variables
  compilers and build tools read (`CXXFLAGS`, `CC`, `LDFLAGS`, `HIPCC_COMPILE_FLAGS_APPEND`,
  `NVCC_APPEND_FLAGS`, `CMAKE_PREFIX_PATH`, …): read on every call, taken only at the first configure,
  or lost (CMake given `-DCMAKE_CXX_FLAGS`, make given `CXXFLAGS=…`): a warning then, also at the top.
  Likewise machine flags that a command written by hand does not use. A changed `env` makes the builds
  stale, but make and ninja do not notice a changed variable: *Clean* to recompile everything.
- **Study builds:** a study that changes what is compiled (its patches, CMake flags, make variables,
  markers, scripts on the source: e.g. the local lattice in `include/global.h`, see *Build* under
  Studies) or pins a commit gets builds of its own: *instances* `default[+HASH]#COMMIT`, in
  `<root>/params/{src,build,install}/C/V/p-HASH`, built like any other build and listed in their
  variant's cell (`+3 study builds`), not as rows of the matrix.
- **Running studies** (of machines, environments and codes; `[… .run]`): the *scheduler* (`scheduler =
  "slurm"`, job arrays, or `"none"`: one run after the other on the whole machine, every study's
  runs share it, so nothing runs beside a timed run; *runs at once* (`parallel`, default 1) allows more),
  the *launcher*, the launch command a job script gets as `{launcher}` (`launch = "…"`: default `srun` with
  Slurm, none without; e.g. `mpirun -n {ntasks}`, with `{nodes}` and `{ntasks}` of the job script's
  `#SBATCH` lines and these sbatch options; plus a rank wrapper), env lines before a run,
  sbatch options that come before the job script's own (`--account=s1234`; `{sbatch:account}` in the job
  script is its value; `--nodes`, `--ntasks-per-node`, `--time` … count for the run's `{nodes}`, `{ntasks}` and
  node-hours where the script sets none), variables the run must have, and run vars (`vars = { ranks_per_gpu = 2, input = "{root}/inputs" }`: placeholders of the
  job script, input files and run settings; they may use the build's and the run's placeholders, also the sbatch
  options, `{ntasks}` and arithmetic (`threads = "{sbatch:cpus_per_task * 2}"`; a text in braces that is nothing of
  the run, `{print}`, stays as it is, `{{n}}` is `{n}`), win over a build var of the same name, and may not have the name of one of shipyard's).
  With Slurm, Slurm places the jobs: `--exclusive` in the sbatch options gives each one whole nodes,
  so no other job shares them. Machine, environment, the codes it
  needs, then the code: env lines and sbatch options add up, run vars are merged (the more specific
  wins), the others are replaced. In a run group (several codes in one job) the codes' sbatch options are over the
  machine's whichever code comes first, and what a code sets is filled with its own run and build vars; the job script
  itself has the first code's.
- **`studies = ["~/studies/*/study.toml"]`:** where the studies are (set from the page the first
  time; relative to the configuration).
- **Names** of variants and environments may contain `/` and `:` (`[codes.C.variants."feature/x"]`);
  on the machines they become `+` and `=`. `code:variant@machine%env` is the unambiguous spelling.

## Code

Always from the local clone; shipyard never checks anything out there. Per code or variant:
- nothing set: the commit checked out, plus a commit of its own for uncommitted changes to tracked
  files (`git add -u` into a temporary index; kept under `refs/shipyard/snapshots/`);
- `current = true`: the same with untracked files too (not the ignored ones);
- `branch = "develop"`, a tag or a commit: exactly that, nothing of the working tree. A branch
  without a local branch comes from `origin/…` as of the last `git fetch` (shipyard does not fetch).

It is pushed over ssh into `<root>/repos/C.git` and checked out per environment in
`<root>/envs/E/src/C/V`. Nothing goes through GitHub and no machine pulls; the machine needs `git`.

## Builds

Per environment, `<root>/envs/E/{src,build,install}/C/V`; the build directory is kept, so rebuilds
are incremental, and `{prefix}` is the install directory: shipyard chooses it (one per build, and per
build of a study), so the install step copies into it (`mkdir -p {prefix}/bin; cp app
{prefix}/bin/`, `cmake --install {build} --prefix {prefix}`, `make install PREFIX={prefix}`; also
`$SHIPYARD_PREFIX`). Studies run what is there; an install step that leaves it empty is a warning
of the build. Without an install step, studies run the build directory (`{build}`). The resolved
`env.sh`, `configure.sh` and `build.sh` are also written there, to rerun a phase by hand.

- **Update** does what is needed: the codes it needs first if they are stale (`--no-deps`: as they
  are), configure only when needed (first time, after one that did not finish, or when it, the
  environment or the wrapper changed), build, install, and the tests with `test_on_build`.
- **One stage alone** (*Configure*, *Build*, *Install*, *Test*, *Clean*), never the codes it needs.
  *Build* refuses an unconfigured build directory; *Clean* removes the build directory and untracked
  files of the checkout; the install prefix only if asked (the dialog's *Also the install directory*,
  `shipyard clean --install`): what an earlier install left there stays otherwise, and a configure
  may find it again instead of building it (`find_package` searches the install prefix, so a
  dependency FetchContent would build is taken from there). Buttons show each stage's state (✓ ✗ ⚠ ●) and are
  greyed out, with the reason, when the stage cannot run or is already under way. Jobs of a cell run
  in the order asked for (*Clean* then *Update*: a build from scratch).
- **Build target** (*build only*, or `shipyard build -t check2 C@M`): the code's `build_target`
  command with the targets typed in or picked (the dropdown offers the code's `targets`, what
  `list_targets` printed in the build directory, the rules of the Makefiles the command runs, e.g.
  `make -C devel/quda`, and the targets the CMake files declare), in the
  same build directory, nothing else. The build stays as it was (up to date or not): only a *Build*
  of all, or an *Update*, counts.
- **Test only** (or `shipyard test -t 'dslash_.*' C@M`): the code's `test_target` command with a test
  name or regex, typed in or picked (the dropdown offers `test_targets`, the tests that failed in the
  last run, what `list_tests` printed, and the tests the CMake files declare, `add_test`). Its result is not the build's; a filter
  that matches no test fails. Test runs test the build directory as it is: also after a Build of
  some targets only.
- **Jobs** run detached on the machine (`<root>/jobs/<id>`: heartbeat, exit code, timestamped log;
  the 30 newest are kept), survive the ssh connection and shipyard itself, and are picked up by the
  next shipyard process. Up to `max_builds` per machine, one per code and variant; a build whose
  dependency failed is *skipped*.
- **Install and test:** `install` runs after a successful build. `test` runs on demand (*Test*,
  `update --test`, or `test_on_build`), inside `test_wrapper` if set (e.g. `srun … --`). Failing
  tests don't fail the build: `✓ 42` or `✗ 2/42` (from ctest's summary, else the exit code).
- **Build types:** read from the configure command and shown in the matrix (`Debug → Release` when
  the next build changes it); set with `build_type` or `shipyard build-type quda@daint STRICT`,
  which lists the project's own types from its CMakeLists.
- **Stale or not:** each build records the commit, the resolved scripts, the builds it was built
  against and a fingerprint of the environment (modules, compilers, MPI, CUDA/ROCm, cmake, uenv). A
  cell is stale when the code changed, the recipe changed, a code it needs was rebuilt or is stale,
  or *Check* found the environment changed (e.g. maintenance changed default modules). On the page
  the *stale* badge (the matrix, a cell, a study's builds) opens what changed, reason by reason: the
  commits between the one built and the clone's now, the scripts as built against as they would be
  now (env.sh, configure.sh, build.sh, install.sh, the wrapper), the environment's difference, the
  build of a code it needs then and now (stale itself: its own badge).
- **Logs** are split into *Preparation*, *Configure*, *Build*, *Install*, *Test*; a part the shown
  job did not run comes from the last job that did, older versions can be chosen, and outdated parts
  are marked. Colors are forced (`CLICOLOR_FORCE`, `CMAKE_COLOR_DIAGNOSTICS`, `FORCE_COLOR`; plain
  make needs `-fdiagnostics-color=always`). The view links the part shown and the whole log as plain text
  (`/api/build/ID/log.txt`, `?part=build`) and says where the file is.
- **config.log** (autotools): the one a configure step writes (in the build directory, or the source's),
  also of one that failed, is copied back with the log; the build view shows it in its own tab (from its
  end, why configure stopped in red), for a build whose configure was skipped the last one before it.
- **Warnings and errors** (gcc, clang, gfortran, nvcc, the linker, CMake) are counted per part,
  distinct and new ones (against the last successful job), in badges and the *Warnings & errors*
  tab, each with its line in the log (a click; *first error* in the log itself);
  `shipyard warnings quda@daint [-p build] [--new]`.
- **Progress:** from cmake's `[ 48%]` or ninja's `[123/456]`, with the time remaining, plus the
  build's memory (and its peak) and the machine's free memory; not when it builds on another node.

## The page

`shipyard serve`'s address opens **Activity**, the start page (the nav: *Activity · Builds · Runs · Configuration*;
links of before, `#?q=…`, `#code@machine`, `#/build/ID`, go where they went). *Needs attention* first: a Run that
ended with attempts that failed (that count: each until a later attempt of its repeat is there; *Open*, *Run…*: those
repeats chosen, its dialog then), one done and not looked at (*Open*), a build that failed or was lost (*Log*; until that cell is built
again), the builds done and not looked at in one line (each of them folded out, *All looked at*), a study's outdated data
points (*Plan*), files *Fetch* could copy back (its dialog), Verify failed or outdated where attempts wait (*Verify*), a machine
not connected with attempts or builds under way there (*Connect*), attempts pending for over a day (*Settings*: after how many hours), a machine whose last test of its
saved settings failed (*Test again*). Worked out each time from what shipyard knows (a study's: its last summary; *not worked
out yet* for some seconds after a start), no machine asked; each goes by itself once dealt with. Looked at: a Run once
its study's Data points showed it, a build once its log was shown (also `shipyard log`),
or by *Open*; the matrix's *Mark as unread* undoes it. *Dismiss* hides one until it changes (another attempt of it failed, more
outdated …), *N dismissed* shows them, *Show again*. Kept by the server, the same in every browser (`GET /api/attention`,
`POST /api/attention/dismiss`, `/api/activity/looked`). What ended before this version is no item. The number beside
*Activity* counts them; a study's, machine's or code's number in its list is red while it has one (none new: a red *!*).

*Under way now*: each Try and Run with a run under way, by its study (a link to its runs of that one), how far
(*12 of 32 runs: 3 running, 17 pending, 10 ✓, 2 failed*), its machines, Slurm's estimated start of those pending, and under
it each run running with its point, machine, since when and at which job step; the builds under way, each a link to its log
(`GET /api/active`, of the database: no machine is asked).

*Since you last looked*: the log of everything (the History's actions, outcomes and changes of every study, machine
and code), newest first, by day, a line *where you left off*; *Mark all as seen* moves it to the top. Where you left off is
kept by the server, the same in every browser; your own actions are never new. Filtered by a study, machine or code and by
whom (*you*, *shipyard*, *outside*), in the URL (`#/activity?study=2&who=shipyard`); *older…* the ones before. Nothing
configured yet: the first steps there. Beside each study (the list of Runs), machine and code (Configuration) a small number:
its events in the log since you last looked; the study's Overview (once you leave it, or its *Mark as seen*), or the machine's
or code's editor, takes them as seen, in every browser (`POST /api/activity/seen`); opening Activity takes nothing as seen by
itself. A study's Overview has its own *Since you last looked*: its events, those new bold above the line where you left off
(until you leave it: what was new stays bold while you read), a few seen before them, *All of the study's history →*
(Settings → History).

*Notify me on this computer* (Activity's head, *Configuration* → *Settings*) asks the browser for desktop notifications, then is a toggle, per browser:
while a shipyard tab is open, also in the background, a Run done, a build done or failed, something new in *Needs
attention* (not what one of these said already) pop up; never what you did (nor what is new of a study, machine or code you
just did something to: its attempts outdated by your save). More than three at once are one (*4 builds done, 1 build failed*); a click
opens what it is about, e.g. the very job, marked among its study's (`#/runs/S/jobs?job=ID`; a Run: `?run=ID`). What was there when the page came is no news, and another tab or a reload does not say it again. A tab in the
background says it with its counts, up to a minute late. The browser allows them on localhost or https only: shipyard on
another computer through a tunnel, `ssh -L 8766:localhost:8766 HOST`, then `http://localhost:8766`.

**Which ones** is chosen in *Configuration* → *Settings*, each a tick: a Run done, all of it succeeded, or with failures; a job
started, done, failed; attempts pending for long; a build started, done, failed or lost, skipped; data points outdated by a build,
Verify failed, files to fetch, a Fetch done; a machine's connection lost, back, its test failed. At first those are on that are said
above; not each job, a build's start or skip, a Fetch done and a connection that is back. Each browser has its own choice, and each phone.

*Settings* (`#/config/settings`, below *Clean up*) has what is of shipyard itself, no machine or code: the theme, the notifications (*Show
one* tries them), the phones signed in (*Open on a phone…*, *Remove*), how a log opens (its times, line numbers, wrap, autoscroll), after how many
hours pending is long (kept by the server, for every browser), where its files are, and *Forget it*: how tables are sorted, filters,
widths and help folded out as at first in this browser. The header's buttons for a phone and the theme do the same as before.

From a terminal: `shipyard activity` is the log, newest last, a line each (when, who, what it is about, what happened), the
newest 50 (`-n`); `--since last` (after where you left off, your own too), `2h`, `1d`, `2026-12-16`, `"2026-12-16 14:00"`;
`--study`, `--machine`, `--code` (an id or title); `--changes`, `--actions`, `--outcomes` (none: all); a line where you left
off; `--seen` moves it to now, the same the page has (alone: nothing shown). `shipyard attention` is *Needs attention*,
numbered, each with the command that deals with it (`shipyard study status 2 --batch 82`, `shipyard connect beverin`,
`shipyard machine test beverin`), outdated data points, files to fetch and Verify worked out there and then (a second or so);
`--dismiss 2 3` hides those of the list it printed last, also when it changed since.

*Builds*: the matrix (codes × machines or swapped), *Update* per cell and *Update all stale*.
A cell opens its live log, scripts, fingerprint, warnings and history. A cell where a build finished since you last
clicked it has a yellow border (done or failed) until you click it (kept in the browser).
The tabs *Builds* and *Runs* show what is running (▶) and queued (◷), and how many finished since you
last looked (✓ done, ✕ failed): for builds, the cells with a yellow border; for runs, the studies marked in
the list of studies until you look at their Overview (kept by the server, as where you left off: *Mark all as seen* counts them seen too).
A click on these numbers shows *Under way now*. A study with all the data it asks for is marked *✓* in the list,
*✓ done* in its header: each data point has its repeats (but the warm-up ones) collected
(*Run…* would add none; attempts under way do not make it done).
The page updates when something changes: the server tells it (server-sent events, `/api/events`; a proxy in
between must pass them through unbuffered) and it fetches the new state. Without them it asks every 2.5 s.
A commit or an edit in a code's clone shows within some seconds: while a page is open, the server looks at the
clones in the background; what a build or a run is made from is looked at when it is asked for, as ever.
Whether the connection to each machine is open is looked at in the background too, every 5 s (a pale dot: not
looked at yet); no page waits for a machine to know it.
What the page asks a machine (a run's output and files, a running build's log, Verify, Connect, Cancel, Delete …)
is asked in the background: the pane says whom it waits for (*asking eiger… 4s*) and the rest of the page goes on;
what it showed before stays, the error above it. A pane waits 20 s for the machine; one that did not answer is asked
again by what only shows a minute later (*asked again at …*; *Retry now* asks at once), an action of yours always asks.
The browser tab's title starts with what runs and what failed since you last looked (*▶2 ✕1 …*), also while
the tab is in the background: it then asks for these counts alone, once a minute (no machine is asked for
them), and nothing counts as looked at until you are back.
Every text box, the script editors too (job script, input files, scripts, TOML), can be made taller or
smaller by its corner, as a textarea; it keeps that height while the page is open, and a double click on the
corner makes it as tall as its text again.
Every table with column headers sorts: click a header to sort by it, again for the other way, a third
time for the order it came in (an arrow shows which). The target column of
Post-process → Runs is a select: the runs of one target only (with how many each has); each column of a study's Results has a filter. In the tabs Runs (its first
column's header) and Builds (target) it is the study's *on* beside the buttons: they show the runs or
builds of that machine only, and Build, Run and the others act on it only. Numbers, sizes and times sort by value, text by
its numbers too (`r2` before `r10`), empty cells last; in the matrix, builds by state (failed first). It
is kept while the page refreshes, and in the browser.

- **Filtering:** the CLI's spelling (`quda`, `@daint`, `@*%gnu`, `*`, `?`) and state chips (new: a build
  finished since you last clicked the cell, in this browser; stale, failed, running, never built, remote ahead); click a name to filter to it. Below them a chip per
  machine and per code (with how many builds each has within the other filters): click some to see
  only them (none: all), kept in the browser like the rest of the view. Codes' variants and
  machines' environments can be collapsed; *compact* shows a square per build. `description`s are
  tooltips on the names. The description of a machine, a code and a study is Markdown, GitHub
  flavored (a line break stays one; `**bold**`, `~~struck~~`, `` `code` ``, nested lists, `- [ ]` tasks, `>` quotes,
  tables, fenced code, rules, links; no HTML of its own, an image a link to it, no formulas), written in the form under the tab
  *text*, seen under *preview* in its place (the tab is no change of the form), shown so in the
  Summary and on the study's page (as plain text in tooltips, its first line in lists and the CLI).
- **Configuration:** add, change and delete machines and codes, as a form or as TOML (which
  keeps comments). The form goes in steps, as a study's: a machine's *Machine* (host, root),
  *Build settings* (wrapper, jobs, build vars, flags), *Build environments*, *Runs*, *Run environments* (the
  build environments again, each with how runs start in it); a code's *Code* (path, commit), *Where*,
  *Environment*, *Build* (the build system and its settings, the commands, tests), *Tunnel*, *By property*
  (machines whose var has a value), *On a machine*, *Variants*, *Runs*; each ends with a *Summary*: what it will be, what is
  still missing, and the TOML it is saved as (checked against the whole configuration). Each is kept in its own `machines/ID.toml` or `codes/ID.toml`; every change is
  checked against the whole configuration first. A new one's id is the next number (one made as TOML:
  the table's key); the form asks for its *title*, the name shown, any text, unique among machines
  (codes), changed any time: nothing moves. The id is shown read-only beside the heading (*Copy*). A machine's tab *Test*
  (Form · TOML · Test · History; *Test* in its header goes there and starts it) checks ssh, the root, `git`, that each
  environment loads, and the variables the codes built there require, of the settings as they are in the form or TOML
  (saved or not; a new one's before *Add*): on the server, in the background (the page may go elsewhere meanwhile, or be
  reloaded; *Cancel*), each check ✓ or ✗ as it comes, with its output and time. The tab's title says how it went (*Test …*,
  *Test ✓*, *Test ✗*); a result of other settings than those shown says so (*From before your changes*, *Test again*).
  The last test of the saved settings is kept as the machine's status (a restart too): beside each machine in the list
  (`✓ 2 h`, `✗ 1 d`, `–` never, `✓?` of older settings, `…` while tested; a click: its *Test* tab), and *disconnected:
  Connect* for one not connected. *Test all* there tests every machine with its saved settings, on the server, 4 at a
  time; one not connected is not tested (nor connected). The same from a terminal: `shipyard machine test NAME…` or
  `--all`, a block per machine as it ends (exit 1: one failed or was not tested).
- **History:** each save of a machine, code or study is a version of it, kept in shipyard's
  database (`versions`, the texts in `blobs`, each once): a machine's or code's TOML; a study's
  study.toml, job scripts and the files it names (not its results). Whenever shipyard reads them
  anew (a file changed) and before a save, what is there is compared with the last version: the
  first time it is kept *as found*, a change made outside shipyard (an editor) as *changed outside
  shipyard*, one removed outside shipyard as *deleted* (a study: only if its study.toml is gone, not
  if it is only no longer in the studies globs). Tab *History* (of a machine or a code; a
  study's *Settings* → *History*) lists them, newest first: when, how (form, TOML, Post-process,
  Plot, build type, restored, …) and what changed, key by key (`targets: + benchmarks`,
  `vars.n: "4" → "8"`, `job.sh: +2 −0 lines`); a version shows what it changed (against the one
  before it), itself against now or against any other version (*against v…*), as diffs (long lines wrapped; *line numbers*: the file's, the same
  choice as the logs'). *Restore…* loads a version into the TOML tab (a
  study: into its form; into its TOML if only study.toml differs, its comments stay), not saved:
  *Save* makes it the current one, checked as a whole as any change. A *note for History* beside a
  machine's or code's Save (Summary, the TOML tab) is kept with the version it makes. A machine or code renamed by
  hand takes its history along with `shipyard renamed` (a version from before is restored under its id now). A removed one's
  history ends with *deleted*; *Deleted* at the end of the configuration's list (machines, codes)
  and of the studies' list shows it, and *Restore…* there loads a version into a new one, not
  saved: creating it makes it again, its history going on. A machine or code made again under its
  name goes on in its history too; a new study that gets a removed one's id starts its own.
  What was made from them says which versions: a build (as it starts) the versions of its code,
  machine and the codes it is built against (the build's details: *made from code grid v7 (now
  v9), machine qbig18 v3*); a run (as it is submitted) its study's (the run's details: *study v5
  (now v7)*). A click shows that version against now, *Open in History* goes there. A study's version
  can be given a name (*added Q*, in its History), shown wherever its runs say which they ran with.
  The History tab is the log of that study, machine or code: between its versions what was done (*Actions*: *Run… → #5:
  2 attempts on local (with v14 added Q)*, Cancel, Delete, Build, Test, Connect, Clean up, …) and what came of it (*Outcomes*:
  *#5 done: 10 ✓, 2 failed (exit 15), 3 h 12 min, 41 node-hours*, once its last attempt ended, its files copied back or not;
  *update 521 on beverin%mi200 failed: configure step failed: exit code 2*, done, skipped, a test run's tests; *Fetch from
  beverin: 3 files copied, 1 not there*; *Verify failed on jureca: not set: QUDA_HOME*; a machine's connection lost for a
  minute and back, while runs or builds are under way there; *grid rebuilt on beverin%mi200: 31 runs outdated* (not after a
  save: the save says it); runs pending for over a day (or as *Settings* says). Noted by the server every few seconds, also what ended while it was
  stopped, at its start (*(ended 03:12)*); with the command line beside it each is written once), newest first, each Run
  under the version it ran with; a study's version says what ran with it (*2 Runs · 64 attempts*). The toggles *Changes ·
  Actions · Outcomes* on top choose what is shown (all on, kept in the browser; only *Changes*: the versions alone). A machine's or code's History has the actions of the
  studies on it too, said whose (*study 2: Run… → #82*). A click on one shows its detail (counts, what was deleted,
  its runs and builds); its link goes to its Run (the study's Data points, that Run chosen), build, attempt or version, to
  the study once that is deleted; *older actions and outcomes…* the ones before. The arrows go over all of them.
- **Renaming** a variant or environment takes its builds along; the next build of a renamed variant
  starts in the new directories. An environment takes its runs along too, and the codes and studies
  that name it (`daint%gnu`, `envs = ["gnu"]`) are rewritten in the same Save, their comments kept
  (the Summary lists every file; not while builds or runs are under way there). A code or machine is
  renamed by its title (its id stays). After
  renaming by hand in the TOML (a code's or machine's id too, and every file that names it):
  `shipyard renamed quda:old quda:new`, `renamed old new`, `renamed @old @new`,
  `renamed @daint @daint%gnu`.
- **Cleaning up:** directories a machine no longer builds stay until you remove them. *Configuration* →
  *Clean up* (beside Machines and Codes) is one page for all machines: a table grouped by machine of what
  is there (codes and variants renamed, removed or not on it any more, study builds, snapshots, the core dumps
  of a study), its paths,
  size, files and last build, the totals per machine and overall. Opening it looks at every connected
  machine not looked at yet, side by side, on the server in the background (the page may show something
  else meanwhile); one not connected says *disconnected: Connect* and is not looked at; *Look again* per
  machine or for all. **Nothing is ticked**: tick what goes, or *Select all of beverin*; *Remove selected
  (4, 41 GB on 2 machines)…* lists them by machine first. A machine where builds are queued or running
  refuses (said in its group, the others go on). Removing shows a bar, the files and directories removed
  of those found (and about how much of the size), and the path it is at; *Cancel* stops it (what is
  removed by then is gone, the rest stays: *Look again* for the sizes now). A machine's *Clean up…* opens
  the page for that machine only (`#/config/cleanup?machine=NAME`). From a terminal: `shipyard prune
  MACHINE` lists them and removes all of them (asked first, or `-y`); `shipyard prune --all` lists every
  connected machine's, each with the name to give (`beverin:kronos:v12`, `beverin:kronos` the whole code,
  `beverin:b312` a snapshot, `beverin%gpu:kronos:v12` in an environment), and removes only what
  `--only NAME…` names or what is typed at its question (`-y --all` only with `--only`).
- **Remotes:** *⟳ Check remotes* (`shipyard remote`) asks each code's remote with `git ls-remote`,
  on demand: commits on the remote (↓), not pushed (↑), local changes (✎). While it runs, each code's
  badge says *checking…* until its remote has answered (a few codes at once; *checking remotes: 2 of
  5…* beside the button), then what it found. *Fetch* fetches that branch
  only. git logs in as in your terminal; https logins fall back to `gh` or `glab` (hosts in
  `[forges]`).
- **Keyboard:** Tab stops once in a list, a row of tabs and the matrix, the arrows go on from there (*Home*, *End*),
  Enter opens. `/` goes to the filter (Builds) or the search of the studies (Runs), Ctrl+S saves (a machine, a code, a
  study's Settings, Post-process, Plot), Escape closes what is open (in a text editor it leaves it: then Tab goes on).
  What is open is in the address: Back, Forward and a link kept show it again. *◐* in the header: as the system's
  colours, light or dark.
- **While it loads:** every view is there at once, its headings, filter and tabs; each part says *loading…* until it is in
  (the first time, and right after `shipyard serve` started, when nothing is known yet). A study opened: its title, what it
  is, its tabs. One seen before shows its runs as they were then, *being worked out…* beside its title (since when: hover
  it), then the new ones; so does the list, its counts as last known dimmed, *…* where none are known yet. Builds: the
  chips off until the matrix is in; a cell opened shows what the matrix knows of it (its state, why, its buttons), one seen
  before its builds as they were, each of its parts (log, scripts, remote, builds of studies) with its own *loading…*; a
  link to a build *loading build 12* until its cell is known. Configuration: the list and the machine or code as last seen,
  drawn anew when it changed meanwhile (not over what you typed).
- **What is kept, what is looked at when:** what the page shows is kept by the server while nothing it was made from
  changed (the database, the files, the clones, the connections), and given again as it is: a page that polls costs next
  to nothing. One answer is worked out at a time, the last known given meanwhile. Kept in memory only: after a start the
  first answer of a large study takes a second or two. A commit or an edit in a clone shows within about 5 s; a machine
  that does not answer is asked again after a minute. A browser has six connections to one server for all its tabs, and
  each window shown keeps one open for the updates: more than five windows of shipyard side by side wait for each other.
- **Security:** listens on 127.0.0.1, checks the `Host` header, takes JSON posts only, and needs the
  access token (`~/.shipyard/token`).
- **From a phone:** press the phone in the page's header (*Open on a phone*), or run `shipyard phone`, and scan the QR code with
  the phone's camera; the link opens in its browser. After *Open shipyard* the phone shows a number of 4 digits: type it on the computer,
  where the code was, and the phone is in. The server stays on 127.0.0.1 of the
  computer it runs on; [Tailscale](https://tailscale.com), on it and on the phone (the same account, switched on), passes the
  page on, encrypted, to your own devices only. Once, on the computer:
  ```
  tailscale serve --bg 8766    # https://pc.tail1234.ts.net → 127.0.0.1:8766; stays on (off: tailscale serve --https=443 off)
  ```
  shipyard asks Tailscale for that address (a [Service](https://tailscale.com/docs/features/tailscale-services)'s name too) and takes requests for it; `--allow-host NAME` is only for a name
  Tailscale does not know, e.g. of another proxy. A code is good for one browser and 2 minutes. Who scans it off your screen before you is not in either: that phone's number is
  one you do not type (yours then says the code was used: take a new one).
  Each phone has a key of its own, not the token, and stays signed in until it is removed: *Remove* in the same dialog (`shipyard phone --list`,
  `--remove ID`) signs it out at once, `shipyard serve --new-token` every phone and browser. Its browser keeps the key 400 days
  after shipyard was last opened there, and loses it with the site's data. The icon *Add to Home Screen* makes may have to be
  signed in by itself, without a code: *show a number here* on its page, typed on the computer as above. By hand: `https://pc.tail1234.ts.net/` and the token (`cat ~/.shipyard/token`).
  Whoever is signed in runs commands as you: a phone lost while signed in may have been used to read the token as well, so
  `--new-token` then. An address open to the whole internet (`tailscale funnel`) gets no code, and what
  comes in by it is refused; not so one as TCP (`tailscale funnel --tcp`), which shipyard cannot tell from this computer: never
  lead one to it. With `--no-token` only a name given by `--allow-host` is taken.
- **On a phone** (a window up to 700 px wide, or a phone held sideways) the page is the same, everything in it, laid out for the
  screen: only the header stays as it scrolls, tabs and commands are lines that scroll sideways, *Save* and the commands on
  what is chosen are at the bottom of the screen. The list of the studies (the machines, the codes) is a line, open on a tap.
  Tables are cards, a row each (sorted by the strip above them); the filters of Results' columns are in a sheet (*Filter*).
  *Builds* has the whole matrix on one screen: a column per machine, a small square per environment, always in the same place
  (more than 6 environments: how many of each state; more machines than fit: it scrolls sideways; *⋯* says what the colours mean, and has *Check remotes*). Tap a cell: a sheet with each of its builds, the environment's whole name, its state, error and *Update*; a line
  opens the build, *‹ Builds* goes back to where you were. Tap a code's or variant's name: its commit, its remote and its builds on every machine. Tap a
  machine's name: that machine alone, a column per environment; its name at the left, or *‹ all machines*: all of them again. *Filter* has the field, the machines and codes to pick, and rows and columns
  swapped; codes and machines without a match are left out, the other squares of a cell dimmed. *Recent builds* are the last five, then *more*.
  Data points: a card each, a line per machine; tap a square, a machine's name or a tick to choose, *Select range* for what
  Shift does (the first, then the last), *Open* for what a double click does. **What the mouse is told by hovering, a finger held half a second
  on it is told** (a tablet too), of a button that is off a tap. In Settings and Configuration the placeholders are folded below the form; in *Plot* a plot's
  settings and downloads are below its figure, and a tap on a point lists its attempts. **Pull the page down** from its top
  and let go to load it again: in a tab the browser does that, opened by its icon on an iPhone's Home Screen shipyard does (not
  while the server does not answer; changes not saved are asked about first).
- **As an app:** the browser's *Add to Home Screen* (Safari: in the share menu; Chrome: *Install*) puts shipyard's icon there. Opened by it,
  shipyard has a window of its own, without the browser's bars, and its menu is tabs at the bottom of the screen (held sideways: in the
  header); changes of a study's settings not saved, and the commands on what is chosen, take their place until they are saved, reverted or ended. When the computer cannot be
  reached, shipyard says so in place of the browser's error, and opens by itself once it answers (over https, as Tailscale has it, and
  after it was opened once). A log as text has no link there: the window has no way back from one; on an iPhone a download goes to the phone's
  own sheet (*Save to Files*, AirDrop, Mail).
  An icon added before shipyard could do this: remove it, add it again.
- **Notifications on a phone**, also with shipyard closed there: in the app, Activity or Settings → *Notify me on this phone* (an iPhone has them only for an
  app opened by its icon, iOS 16.4 on). The same as on a computer (*Notify me on this computer*, above), its own choice of which: *Settings*, in the app; more than three at once are one. The first one comes at once, to
  show that they work; a tap opens the very thing it is about: that job among its study's, marked, its attempts listed; that Run, build, machine
  (an iPhone may bring the app to the front only: it then goes there by itself, a second later). Several as one: the study they are all of, else Activity. *Open on a phone* and `shipyard phone --list` say which phones have them on;
  one that is removed gets none any more. The computer must be awake and online, with `shipyard serve` running; what ended meanwhile is said once it is.
  Such a notification has to pass the push service of the phone's browser (Apple's, Google's, Mozilla's). shipyard sends an **empty signal** there: it learns when,
  and for which phone, nothing of your work. The phone then asks your computer what is new, by Tailscale; with that off it can only
  say that something is. The signals are signed (`~/.shipyard/push.pem`, made by `openssl`, which must be installed); a phone's switch says why one did not go out.

## Studies

A study measures a program many times and collects what it prints: a strong or weak scaling, a parameter scan, a
comparison of variants or machines. It is a set of **data points**: each is one value of everything that varies × a code
and its variant × a **step script** × a machine (`M%E`), and runs as one job step (one `{launcher}` line) in a directory of
its own. Its **repeats** are its slots: the warm-up repeats first (`w1`), then `r1` … `rN`. One execution of a repeat is an
**attempt** (`#8812`); shipyard packs attempts into Slurm **jobs** (one shape of allocation each, its steps one after
another), and each request to run some is a **Run** (`#106`).

How one goes: **+ New** and its *Settings* (what runs where, what varies, the step scripts, the files to copy back);
**Verify** (do the step scripts find their programs and libraries there); **Run…** with *only the next of each* (a
repeat of each data point, to try); *Post-process* (take the values from their output); change what is wrong and run
again; **Run…** the rest; *Plot*. Change the study later and *Run…* again: the attempts that are still as they would
run now count, the others stay, marked outdated. Every attempt is kept until you delete it (*Running*, below).

It is made and changed on the page (*Runs* → *+ New*, then *Settings*); shipyard keeps it as a directory of its
own (the files the form writes, later the outputs and results), under the directory chosen the first time
(`studies = ["~/studies/*/study.toml"]` in the configuration), numbered: `~/studies/3/`. The number
is its id (the directory, its runs, its paths on the machines, `shipyard study run 3`, the
page's address) and never changes; its *name* is only what is shown (`title = "…"` in study.toml),
any text, changed whenever you like, attempts or not. The study's page and *What runs where* show its
directory, with *Copy* (to the clipboard). Paths, on the page and in what the CLI prints, are escaped as Tab in
a shell types them (`runs/beverin\@gpu/n\=2/7`; one with a newline `$'…'`), shown and copied: pasted into a shell,
it is the file's (`shipyard study results` so in its first line; the filter of an attempt's *Files* takes a name pasted so). *Settings* is a form, or (*Form* | *TOML* | *History*, as a
machine's and a code's) its study.toml as text: comments stay, *Save* checks it as a whole first (nothing is
written if it is wrong; its id stays) and takes the values anew from the attempts' files; a study.toml
that does not read as TOML opens there, to put it right. Older studies keep their directory's name as their id.
**Copy…** (in a study's header and beside its Settings' *Delete*; `shipyard study copy 2 [--id 4] [--title "…"] [--location DIR]`)
makes a new study of one's settings as saved and its pinned commits, nothing else: study.toml (its title *… (copy)*, its
comments kept) and the files it names (a file outside its directory: named, not copied); the commits pinned, so it builds
and measures the same code, with the builds there are. No attempts, Runs, results, saved selections (a plot that takes one:
the current attempts), nothing on the machines; its history starts anew, *copied from 2 (v14)*, a link to that version. The
dialog asks its title, id (the next free one) and location, and says what it copies; the copy's Settings open then. With
changes not saved it asks first: *Save first*, or *Copy saved v14* (the changes stay, and so does the page: the toast opens the copy).
The form is a row of numbered tabs
(*← / →* go through them in order; a dot marks a tab changed since the study was saved), with
examples:

1. **What runs where:** the code, its variants, the machines (or `M%E`) where they are built, and the
   commit: *pinned* (the one at the first Run) or *follow* the code. A pinned study whose clone has moved
   on since says so by its commit (*the clone has moved on: SHA*); *Run…* and *Build* then offer, per code
   and variant, to use the clone's newer commit (pinned anew: the attempts of the older one are then outdated,
   kept; *Run…* fills them with the newer one, and Plot can set them side by side by `commit`). *Advanced:* the scheduler (Slurm or none; the launcher, `{launcher}`, is per machine), an
   array limit, Python hooks (skip or check points, extract more).

   **Several codes** (tick several under *codes*; `code = ["kronos", "quda"]` in study.toml): each code
   gets its own data points, as a value of them (`{code}`, a column of the results, `code=kronos_…` in
   a data point's name); several variants (of one code or more) are a value `variant` the same way.
   Each code has its variants (`variant = { kronos = "benchmarking", quda = ["a", "b"] }`; a code
   left out: its `default`) and step scripts of its own where they differ (`code = "kronos"` on a `[[step]]`; a
   step without one runs with every code's builds; tab Steps). `code = "…"` on a `[[patch]]`, `[[files]]`, `[[extract]]` or `[[derive]]` makes it
   that code's only (a value taken, or a derived column, under the same name of each code is one column when they are
   all in the same unit in the results (`show`, below): `unit = "MFlop/s"` of grid with `show = "GFlop/s"`, read
   in MFlop/s, `× 0.001`, is one column with kronos's in `GFlop/s`; in different units, one column of each,
   `Gflops_M [GFlop/s]` and `Gflops_M [MFlop/s]`, a run's in its code's, the others `-`); a patch must name
   its code. Each data point builds and runs only its own code. On the form: the
   variants of each code under *variants*; *Steps* has a code select on each step script;
   a file of *Input* and a value taken (Post-process) have a *code* (every code by default);
   *Build* has the changes to the build of each code, a section each, and one list of patches (the source of the
   code chosen above its file list; each edit shows its code).

2. **What varies between runs:**
   - *Strong scaling* (the same problem on more resources) or *weak scaling* (the problem grows with
     them): the scaled resource (`nodes`, `ntasks`, `gpus`, `threads`, any name; renaming it, or one
     of your values, renames what uses it: `{nodes}`, `{nodes_grid[0]}`, `$nodes` in the
     step scripts, files and output paths), how many
     (`1, 2, 4, 8`, or grids `1x1x1, 2x1x1, 2x2x1` for a problem split per direction), and the
     problem size: the whole problem (strong) or per one of the resource (weak), one or several
     (a curve each): `{global_size}` (strong) or `{local_size}` (weak), the one you give. Shipyard
     works out the other, shown below it as *derived*: `{local_size}` = global size / count (per
     direction for grids; it must divide), or `{global_size}` = local size × count; `{size}` is
     `{global_size}` too (its name of before: the points' keys, run names and the columns of
     results.csv keep `size`), and the count under the resource's
     name (`{nodes}`, and `{nodes_grid}`: the grid, `2x2x1`, or the count alone). The parts of a
     value like `2x3x4` (a grid, a size `64x64x32`, a value of your own) are `{NAME[0]}`,
     `{NAME[1]}`, … counted from 0, wherever placeholders are filled in (`--px {nodes_grid[0]}`);
     the placeholders panel lists them under the value. A placeholder can also be arithmetic of
     values and their parts, worked out for each run: `{nodes_grid[0] * node_ranks[0]}`,
     `{global_size[3] / nodes_grid[3]}`, `{max(nodes, 2)}` (`+ - * / // % **`, `( )`, min, max, round …).
     Grids go part by part: `2x3x4 * 3` = `6x9x12`, `2x3x4 * 5x6x7` = `10x18x28` (grids of
     different lengths: an error); `/` must divide (`//` rounds down); `prod(g)`, `sum(g)`,
     `len(g)`, `mean(g)` give one number, `min`, `max` of a grid or part by part, `g[0]` a part.
     They nest as deep as needed: `{max(1, min(ntasks, prod(node_ranks)) // (gpus + 1))}`.
     The same arithmetic works in output file paths and the files values are taken from
     (`out_{prod(lattice)}.txt`), plot titles and labels (`V = {prod(lattice)}`) and derived
     columns (Post-process: `volume = prod(lattice)`, there `/` as usual).
   - *Computed values* (`[computed]` in study.toml): named arithmetic, worked out for each run
     from the others (one may use another), a placeholder `{NAME}` wherever placeholders are
     filled in and a column of the results. E.g. the grid of the MPI ranks when each machine puts
     a different number of ranks on a node: a run var `node_ranks = "1x1x2x2"` in each run
     environment (how one node's ranks split), and
     ```toml
     [computed]
     ranks_grid = "nodes_grid * node_ranks"
     local_lattice = "size / ranks_grid"   # (a point where it does not divide: a problem, in red)
     ranks = "prod(ranks_grid)"
     ```
     with `--rx {ranks_grid[0]}` … in the step script. One may use `{nodes}` and `{ntasks}`.
   - The table of the points at the end of the tab: what varies, then, set apart under *derived*, what
     is worked out of it (the scaling's other size and `{nodes_grid}`, each computed value: its expression
     in the tip of its head); one not known before the attempt runs says why (`{repeat}`, `{run_dir}`).
     Computed values that differ by machine (a run var of each): a row per machine, with it. A point
     with a problem: its values, and the problem. Above it a filter: words, each somewhere in a row
     (`cg 16x16`), and a value by its name, `NAME=a,b` (one of them), `!=`, `<`, `>`, `<=`, `>=`
     (`n>=2 n<=8`; `size` is `global_size`; grids part by part, against a number by their product);
     *only with a problem*; how many points it leaves. A head sorts by its column (again: down, a
     third time: as the study has them); numbers as numbers, grids part by part. More than 25 rows:
     pages, of 25, 50, 100 or all (kept in this browser). How you look at it is not the study's:
     nothing to save, kept while you edit the study.
   - Under each value (the scaling's, yours, each computed value) where it is used, as links: a line of a step
     script, *Build: CMake arguments (kronos)*, *patch of solver.cpp* …, each to its line or field (a change to the build:
     its block opened); at most three, *and 4 more* to its row in the Summary; *used via {C}* (a link to C's row);
     *not used*. One used in a change to the build has the badge *a build per value*.
   - Other values: a description (optional: what it is, shown with it), a name and its values
     (`SOLVER`: `cg, gmres`); every combination is a point. Whole numbers also as a range,
     `start:stop:step` or `start:stop` (step 1), the stop included: `L`: `4:16:4` is 4, 8, 12, 16,
     `16:4:-4` the same downwards, `1, 2, 8:32:8` is 1, 2, 8, 16, 24, 32 (the form shows what a range
     gives under it; `"4:16"` in quotes is a text). study.toml keeps it as written, `L = "4:16:4"`
     (in `[axes]` or `[zip]`; a list, `L = [4, 8]`, as before). Values *paired* in a group (*paired A*,
     *paired B* …) go through their values together (1st with 1st …), and the groups are crossed
     with each other and with the rest: `v1, v2` in A and `v3, v4` in B run each pair of v1, v2 with
     each pair of v3, v4. In `study.toml`: `[zip]` (one group) or `[zip.A]`, `[zip.B]`. The scaling's fields are rows of the same table: description, placeholder, values.
   - **How each value gets into the data points:** by its placeholder `{NAME}`, wherever you write it: at run time,
     with one build for every value, in the step scripts (`--solver {solver}`; an environment variable: `export
     SOLVER={solver}` before the launch, or in *setup*) and the input files (`steps = {steps}`); at compile time, with a build per value,
     in the changes to the build (tab *Build*, below): a *CMake argument* (`-DPROBLEM_SIZE={size}`, added to the
     cmake call of the code's configure command, or where it has `{study_cmake_args}`), a *make argument*
     (`PROBLEM_SIZE={size}`, given to make by `MAKEFLAGS`, or where the build command has `{study_make_args}`), a
     *marker in a file of the code* (`@BLOCK@` in `include/config.h.in`, written to `include/config.h`; other files
     are changed in place), the lines a *patch* adds (tab Build: `{NAME}` or `{NAME[i]}`), a *script on the source*
     (shell or Python, run in the checkout before configuring, in the build's environment, each value it is given
     as `$NAME`, the first also `$VALUE`): written in the form, or a script of the code itself, its path in the
     repository (`tools/set_size.py`) and its arguments, as on a command line, with the values filled in
     (`--size {size} --verbose`: `--size 16 --verbose`). *How it is called* under it shows the call for each value.
     Shipyard looks for the script at the commit the study builds (a missing one keeps the data points from being
     collected); a *branch, tag or commit of the code* (`BRANCH` = `main, feature-a, v1.2`, e.g. for a
     performance regression; *+ Compare branches* adds it, and the form lists the clone's branches and tags): each
     is a build of its own commit (the local branch, else `origin/…`), pinned when the study is first collected
     (`commit = pin`) or as it is at each Run (`follow`); the results table has the commit of each attempt.
     The study's changes to a build are kept by their hash: its build is
     `VARIANT[+HASH]`, shared by every study
     that changes the build the same way.
     In study.toml the changes to the build are `[build]` (several codes: `[build.CODE]`, `[[build.CODE.marker]]` …):
     `ref = "release/{V}"` (the branch, tag or commit), `cmake_args = ["-DPROBLEM_SIZE={size}"]`, `make_args =
     ["BLOCK={block}"]`, `target = ["check2"]`, `[[build.marker]]` `file`, `marker`, `text = "{block}"`, `[[build.script]]`
     `text` (or `file` of the code and its `args`) and `values = ["size", "block"]` (`$size`, `$block`, `$VALUE` the first);
     `values = ["N"]` on a `[[patch]]`: only these are filled into it (`[]`: none). A value in any of them is a build per
     value; they take the study's values and the computed ones worked out of them, not the code, the variant, the
     repeat or what a run has of its own (`{nodes}` of its `#SBATCH` lines): what is built is the same for each.
     A study of before (`[[use]]`, `build_target`, `{args}` in the job script) runs as it did. Opened in the page it is
     converted, each to its placeholders (the Summary says where each went: `{args}` becomes the flags, an
     environment variable an `export` after `{env}`, a line of a file that line, the others `[build]`), and *Save*
     writes it so: the same builds and runs, but for a value that was an environment variable (its runs become
     outdated). `{args}` left where the flags of the codes differ (a job script of some machines, the profiler's
     command) is for you to write: *Save* refuses it until then.
   - A table shows the points with every value they have, and how many builds they need.
3. **Repeats:** how many repeats each data point has (`repeats`; `{repeat}`: 1, 2, …), and the *warm-up repeats*
   (`warmup`, e.g. 1, when the first tunes and writes what the others use). A Run puts the warm-ups of a shape (a
   machine and its sbatch options) into its *warm-up job*, each followed there by its `r1` only if the warm-up's step
   exited 0; `r2` … `rN` go into one Slurm array submitted with it (`--dependency=afterany`), task k a repeat of every
   data point, and each step there runs only if its data point's warm-up exited 0 (else *not run: warm-up failed*). A
   data point whose warm-up is collected and current is not warmed up again; one whose build changed gets a new warm-up.
   The shell launcher runs a machine's jobs one after another, in that order. Warm-ups are left out of `summary.csv`
   (still in `results.csv`, column `warmup`); the page shows them apart (`w1`, `▪|▪▪▪▪`).
   Plot, Results and Post-process have two boxes, *warm-up runs* and *repeat runs* (the same for the
   three; by default repeat runs only): the attempts they use, e.g. to plot the warm-ups alone or
   together with the others (each data point then combines them; the summary in Post-process too). Plot's
   *Save* keeps the choice with the plots (`show_repeats = "repeats" | "warmup" | "both"` in study.toml;
   repeats, the default, is not written); `summary.csv` and `results.csv` stay as they are.
   Each attempt has a directory of its own, named by its number. What attempts pass on to each other (a tune cache)
   goes into `{shared_dir}`: by default the directory the attempts of a data point share on its machine, a new one for
   each build (`<root>/studies/NAME/shared/TARGET/b<build>/POINT`), e.g. `export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat`
   in *setup*, with `warmup = 1` (the warm-up writes it, the others read it; without warm-up repeats the page warns).
   `[shared]` `scope = "point" | "target" | "study"` (who shares it: the attempts of a data point, the data points of a
   machine, the study's attempts there) and `per_build = false` (one for every build). The job makes it
   (`$SHIPYARD_SHARED_DIR`, also in `shipyard.env.sh`); shipyard never empties it and does not copy it back. *On the
   machines…* (Repeats) lists them with their sizes, to delete old ones; so does *Run…* (*Shared data*: those on the
   machines it runs on, ticked ones deleted first), and an attempt's *shared directory* in Files (*Delete…*: the directory
   shown). Not while attempts of the study are under way on that machine: they may use it.
4. **Build:** the changes to the build and the builds they give, in one place. At the top what they come to:
   the values compiled in and how many each has (`size (2) × solver (2) → 4 builds per machine`), or *No changes*.
   Then each code's changes (a section of each code, its name, for several codes), each a block that is open when it
   has something: *the branch, tag or commit* (`{BRANCH}`: a build per branch; *+ Compare branches* fills it in),
   *markers in files of the code*, *scripts on the source* (the values each gets, its call per value), *CMake
   arguments*, *make arguments* and *targets to build*; beside each field what it gives per value, the chips of the
   study's values above them (a click puts `{NAME}` where the cursor is). They are `[build]` in study.toml (above, under
   *How each value gets into the runs*). *Patches* (the tab Patch of before; its address, `…/settings/patch`, opens
   Build): edits of the code's files. Choose a file of the source at the commit the study's builds use (its first
   variant's, pinned or as it is now): *Browse…* its tree of folders, or find it by a part of its path. Edit it in the page, *Save edit*: the edit is its
   `git diff`, listed with its diff to edit again or remove. Each build of the study applies them to
   the checkout (`git apply`) before anything else changes it (markers, scripts); one that no longer
   applies (the code changed) stops the build with a message. Kept in the study's `patches/`
   (`[[patch]]` in study.toml); a build with edits is a build of its own. A value of the study in a
   line the edit adds or changes, `{N}` or a part of one like `8x4x2`: `{size[1]}`, is filled in for
   each point (the chips above the editor insert them): a build per value (*Where each value is used* lists the
   patch); `values = ["N"]` on its `[[patch]]` fills only these into it. Only those
   lines are filled, and only the names of the study's values; other braces stay as they are. A
   marker in a file of the code (`@NAME@`) is the other way, for text already in the code.
   *The builds:* the builds the runs need on each machine, one per combination of
   the values used at compile time (and per commit, for branches), or one per machine: their state
   (up to date, building with its progress, stale and why, failed with the error), warnings, a log
   each and a link to the build view. *Build target* (if the code has `build_target`): the targets to
   build instead of all (`[build] target = ["check2"]` in study.toml; empty: the code's `targets`, if any), much faster for a study that
   runs one program; such a build is a build of its own, without an install step unless the code has
   `install_target` (run the programs from `{build}`). A study of several codes has a list per
   code, a field each (`[build.demo] target = ["check2"]`, a code left out
   builds everything); the table has a row per code. *Build* builds what is not up to date (all, or one), with the
   codes it needs, while you go on editing; the study need not be saved. Collecting later uses
   these builds (a build is named by its compile-time values and its commit); once one is done, *Programs in the
   build* (tab Steps) lists its programs.
5. **Input:** input files the program reads, written into the attempt's directory, with
   the placeholders filled in (or exactly as written). The Summary warns of an input file nothing names (the job
   script, another input file).
6. **Steps:** the step scripts, a tab each (*+ Step*, *Copy from* another). A step script is what one data point runs:
   its program's launch, one job step. Its *name* is `{step}`, a value of the data points (a column of the results,
   `step=NAME` in a data point's name), its *time* the limit of one data point (`srun --time`; hours, minutes and seconds, as every time limit in the
   page: seconds and minutes past 59 carried over), of its repeats and of its warm-ups (*as the repeats*, or *their own*:
   `warm_time`; a first run can take longer). **limit** not ticked (`00:00:00` in study.toml): **no limit of its own**,
   no `srun --time`: it runs as long as its job lets it, and *Run…* counts on it taking 1.5 × what it took the last time
   (a warm-up: what a warm-up took, else a repeat; a repeat likewise), else as long as the longest job, else a job without
   `--time`, the machine's limit. **Times…** beside it: what the step's data points took on each
   machine and environment it ran on, a lane each (each attempt that completed a dot, warm-ups and repeats each ticked or
   not, one that ran out of its time a ✕, the middle half a box, the limits dashed lines) and a row each (n, min, median,
   mean, 95th percentile, max, how many ran out of time, 1.5 × the longest with *use*: that as the time of the kinds
   ticked: the repeats', the warm-ups' own, or both), its *code*
   (optional: only that code's builds run it; none: every code's), its own *tasks* (else the study's, tab Job), *only if*
   (optional: `when = "L % 4 == 0"`, a condition of the point's values, its code and variant, as an output file's: the
   step's data points are only the points where it holds, the others are none of it; one it cannot be worked out for,
   a division by zero, stays, with that problem), the script (or a file of the study: `file = "steps/WilsonDirac.sh"`), its outputs (of this step only; those of *Output* are
   of every step) and *versions for other machines* (another script for the machines ticked, where the program differs
   there). *Setup*, above the steps, runs before every step: what all of them share.
   ```toml
   setup = '''
   export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat
   '''

   [[step]]
   name = "WilsonDirac"
   time = "00:10:00"
   code = "kronos"
   script = '''
   shipyard_capture -f WilsonDirac.log -t -- {launcher} {build}/benchmarks/WilsonDirac \
     --nx {global_grid[0]} --ny {global_grid[1]} --nz {global_grid[2]} --nt {global_grid[3]}
   '''

   [[step.output]]
   name = "wd"
   path = "WilsonDirac.log"

   [[step.machines]]
   machines = ["qbig18%gpu"]
   script = '''…'''
   ```
   Exactly one line launches (`{launcher}`: `srun` with the step's own name, `sy<ATTEMPT>`, and time limit); none or two
   is a problem of the study (its data points are not collected). Lines before it run first (`export`, `mkdir`); a line
   after it is allowed and warned of (its failure is not the data point's). Shipyard writes the rest: no `{env}`, no
   `#SBATCH` lines, no `# shipyard: for` blocks, no `cd`. Before each step the job loads the data point's build
   environment (its build's `env.sh`, of its snapshot; the run settings of machine, environment, code and study,
   Configuration → *Runs*; the profiler's setup lines; a stop if a variable of `requires_run_env` is not set; a record of
   the environment, `shipyard-run.txt`), then *setup*, then the step script, in the attempt's own directory (`{point_dir}`;
   `{run_dir}` is the same). `bash step.sh` there runs it again by hand. A study of several codes needs no `{kronos.env}`:
   a data point is one code's. *Programs in the build* looks on the machine what the build of the data point picked has
   in `{prefix}` (without an install step: `{build}`); a click writes `{prefix}/bin/app` into the script. A value a step
   script does not use (nor its outputs, the input files, setup, the build) is warned of: *{P} is not used in step
   sendrecv: its data points with P = 1, 2 are the same*. Values taken, derived columns and input files may have `step =
   "…"`: of that step's data points only (the same name in several steps is one column). What differs between machines
   (an account, a partition, modules, the launch command: `mpirun -n {ntasks}` on a machine without Slurm) goes in the
   configuration (the machine's or its environment's run settings, Configuration → *Runs*), in a version of the step for
   those machines, or in *What some machines have instead* (tab Job).
   Before running, shipyard looks on the machine whether what a step script names in a build (`{prefix}/bin/app`,
   `{build}/…`, with the data point's values) is in the build used: a program in a `bin/` an executable file, anything
   else there at all. An attempt whose script names one that is not fails before it is submitted, with what the
   directory has instead (a path with a shell variable, `$EXE`, is not checked); the others go in.
7. **Job:** what the jobs ask for. *Longest job* (`job_time = "04:00:00"`; hours, minutes and seconds): shipyard puts as many data points of a shape (a
   machine and one set of filled-in sbatch options) into a job as fit (each step's time, or 1.5 × what it last took), more
   into further jobs (each with its warm-ups and repeats); empty: no limit (the machine's is yours to know). A data point
   longer alone is left out of a Run, said; *Run…* can give a Run a time limit of its own. *Core dumps*
   (`core_dumps = "all"`): off, the default, a job's steps run after `ulimit -c 0` (srun gives its tasks the same), so a
   step that crashes writes no core file (one per rank, gigabytes each); all: as the machine has them. Those written are
   listed in *Configuration* → *Clean up*, a study each. *Tasks per
   data point* (`tasks = "{gpus}"`, a number or arithmetic with the values: `{nodes} * 4`, `min({n}, prod({grid}))`): the
   tasks (MPI ranks) of a data point's step, `{ntasks}` (`srun --ntasks`). Empty: from the sbatch options (the study's and
   the configuration's: machine, environment, codes), as Slurm counts them: `--ntasks`, `--nodes × --ntasks-per-node`,
   `--gpus` (or `--gpus-per-node × --nodes`) / `--gpus-per-task`, or one per node with `--nodes` alone. When nothing gives it
   and something uses `{ntasks}`, the data points are not collected (the preview says why) — never a guess. *Sbatch
   options* (one per line, with placeholders; `sbatch = ["--nodes={nodes}", "--gpus-per-node=4"]`): what every job asks for;
   the configuration's come first and these win. Shipyard sets `--time` (the sum of its steps', at most the longest job),
   `--job-name`, `--output` and `--array` itself. `{sbatch:NAME}` is the value of an sbatch option of the configuration
   (machine, environment, codes; the more specific wins), the `-` of its name as `_`: `{sbatch:ntasks_per_node}`,
   `{sbatch:cpus_per_task}`, `{sbatch:account}`, wherever placeholders go, in arithmetic too; an option the machine does
   not set, or one without a value (`--exclusive`), is an error. With several machines the Summary warns about
   `--account`, `--partition`, `--qos`, `--constraint`, `--reservation` among the study's options (every machine gets them).
   *What some machines have instead* (`[[machine]]`, `machines = ["beverin"]`: targets, or a machine and so each of its
   environments): their own longest job, core dumps, tasks, sbatch options, setup or profiler; each one given replaces the study's
   there, the others stay.
   ```toml
   [[machine]]
   machines = ["beverin"]
   setup = "export HSA_XNACK=1\n"
   tasks = "prod(grid)"
   [machine.profile]
   tool = "rocprofv3"
   ```
   *Profiling* (optional; the study's `[profile]`, or of some machines): NVIDIA Nsight Systems (`nsys`), Nsight Compute
   (`ncu`), AMD ROCprofiler (`rocprofv3`, ROCm 6.2 and later), the ROCm Systems Profiler (`rocprof-sys`, was Omnitrace)
   and Compute Profiler (`rocprof-compute`, was Omniperf), or another tool, and its *command*, the tool and its options
   (`perf record -o perf.data --`; choosing one of those fills in its usual one, to adjust). `{profile}` is the command in
   every attempt, warm-ups too (empty without a profiler): `{launcher} {profile} {prefix}/bin/app --n {n}`. A report per
   MPI rank: `%p` in its name, the process's id (the default of `nsys` and `ncu`: `--output=profile.%p`; of `rocprofv3`:
   `-d rocprof/%h.%p`, a directory per host and process; `rocprof-sys` and `rocprof-compute` name theirs per rank
   themselves), with any launcher; `%q{SLURM_PROCID}` (the rank) only with `srun`. Warned of: a command that names
   `SLURM_PROCID` on a machine without Slurm, and steps of several tasks whose report has no part per rank in its name.
   A study that profiles and has repeats, or a plot of times (strong, weak, throughput, speedup, efficiency), has a note
   in the Summary and the plan's warnings: "every attempt is profiled: its times include the profiler's overhead" (times
   to measure: a study of their own, without a profiler); the results' `profiled` column says which attempts had one.
   Setup lines make the tool available (`module load nsight-systems`); *Check on the machines* looks for it on a login
   node of each machine, in the environment an attempt has there before its launch, inside its uenv if it runs in one.
   The reports (`*.nsys-rep`, `*.ncu-rep`; the AMD tools' directories: `rocprof/`, `rocprof-sys/`, `workloads/`) are
   copied back with the outputs, on a machine with a profiler of its own that one's too. **A warm-up's stay on the machine**
   (they are large, and what is looked at is a repeat's), are not missing, and its tab says so; one that is to have them here too
   asks for them itself: `collect = ["*.nsys-rep"]` in study.toml, then *Fetch* for the attempts there are.
   **`shipyard_capture`** (in a step script; optional: one that does not use it runs as written): a command's stdout
   and/or stderr into a file, each line marked as one or the other and, if asked, timed:
   ```bash
   shipyard_capture -f FILE [-o | -e | -b] [-a] [-t] [-u] -- COMMAND [ARGS…]
   shipyard_capture -f {point_dir}/binary1.log -t -- {launcher} {prefix}/bin/binary1 --n {n}
   ```
   `-f`/`--file` (required): the file, relative to where the script is (or `{point_dir}/…`); `-o`/`--out`,
   `-e`/`--err`, `-b`/`--both` (the default): which streams; `-a`/`--append`: as `>>`; `-t`/`--timestamp`:
   each line begins with its time, in seconds since the start; `-u`/`--unbuffered`: asks
   the program to write line by line (`PYTHONUNBUFFERED`, `GFORTRAN_UNBUFFERED_PRECONNECTED`, and
   `stdbuf -oL -eL` for a program file; a program's own buffering decides). Its exit code is the
   command's. The file:

   | call | the file |
   |---|---|
   | `-o`, `-e` | exactly as `> FILE`, `2> FILE` |
   | `-o -t` | `1.904 setup done` |
   | `-b` | `out\| setup done`, `err\| warning: …` |
   | `-b -t` | `1.904 out\| setup done` |

   With both streams a line one of them had begun when the other wrote is written as a line of its
   own, its rest on the next (`out+|`, `err+|`); lines the two write within the same moment (well under
   a millisecond) may come in either order: two streams have no common order. Shipyard puts the function
   into the attempt's `step.sh` when the step script calls it (it does not count for
   whether an attempt is outdated); a small perl program (in any perl 5.8 or newer) writes the file.
   Without perl on the node it is a plain redirect (`> FILE 2>&1`, `>>` with `-a`): no marks, no times,
   and the view of the file says so. Each call is recorded in the attempt's `shipyard.capture` (copied back, one of
   its files: its start and end in seconds, exit code, file and flags), and the attempt's view shows a
   capture file without these marks: stderr's lines red, the times in a column beside them, as seconds
   since the step's start, as the time of day (that start and the seconds; the day where it changes) or
   not at all. It is an ordinary file otherwise: an output (Output), read by
   Post-process with a regex like any other (`^([0-9.]+) out\| solve done` for a time; a derived column
   for the time between two lines). A call without `-f`, with an unknown option, two of `-o -e -b` or
   no `--` before the command is a problem of the study, as is a function of that name of its own.
8. **Preview and test:** an attempt's `step.sh` and the job it would be in, its files with the values filled in, the node-hours,
   and *Test with Slurm*: `sbatch --test-only` on the machine (whether Slurm accepts it and when it
   would start; nothing runs). It is what is submitted, for the data point picked, on each of the study's
   machines: the job (as if the attempt were alone in it) with its sbatch options, each in the colour of where it
   comes from (the machine, its environment, the codes, the study; hover: how), and the attempt's `step.sh`: its
   environment, setup and step script with its placeholders (click one: its value and where it comes from), and its
   files exactly as written on the machine. Copying the script leaves out the badges and notes. *Changes to the source* (a
   patch, a marker or a script on the source; also *Preview the change* beside one) tries them for the data point
   picked on a throwaway copy of the code at the commit its build uses (a shared clone, in a
   temporary directory: the code's clone is not changed), here, not on the machine, and without the
   build's environment: a marker's file before and after, a script's output and its `git diff`.
9. **Output:** the files each attempt writes that you want (they don't exist yet): a name, what
   is in it, and its path relative to the attempt's own directory (where its step runs, one per
   attempt: `<root>/studies/NAME/runs/MACHINE/POINT/ID`, ID its number): `out/timings.json`, with wildcards
   as bash has them (`bench_out/*.csv`: `*` and `?` within a directory; `**/*.csv`: in any
   directory; `*`: every file the attempt writes), a directory (`bench_out`: all of it) and the attempt's
   values (`out_{N}.json`). **`{point_dir}`** (and `{run_dir}`) is the attempt's own directory, where its step runs.
   A file kept in `results/` lands in the point's folder there. Shipyard's own files (`job.sh`, `shipyard.*`) and hidden ones are not
   taken. Under each path the page shows what it matches in an attempt (the last finished, or the one
   picked: its files copied back, or *look on the machine*: its directory there, also of a running
   run), and marks files of 100 MB or more
   (copied back after every attempt). In Post-process, a value is read from stdout, stderr, an output file
   whose path names one file per attempt (`run.log`, `out_{N}.json`), or one of the files a path with
   wildcards (or a directory) captured in the ended attempts, listed by the output's name and the
   file's (`bench: bench_out/schur_4.csv`); or any path in the attempt's directory typed into the field,
   with wildcards and the attempt's values (`bench_out/*.csv`, `out_{N}/*.json`): then a second select says which of the files it matches, in order of their names,
   the value is read from: the first, the last, the n-th (from 0) or all (`files = "first"`,
   `"last"`, `2` or `"all"` in study.toml; *if several* then picks among the values of those
   files). An attempt with fewer files has the problem *matches 2 files, so there is no number 2*, and
   the file shown below says which files a value reads when it is not one of them. A file a value reads is
   copied back even when no output captures it (no longer made an output of its own: the Output tab
   names it, with the values reading it; it is not in `results/`). **Written elsewhere** (a path that
   begins with `/`, `~/` or a shell variable: `$SCRATCH/out_{N}.json`, wildcards and a directory too): when the
   step ends, however it ends, shipyard copies what the attempt wrote there into its directory, by the
   file's name (`out_4.json`), from where it is
   copied back as any other; its exit code stays, and a `trap … EXIT` of the script's own runs after the
   copy. The path is as the step script has it at its end (its shell variables; `{repeat}` too). Not taken: a file
   older than the attempt, one whose name another file of the attempt's directory has (said in the attempt's stderr); two
   outputs whose names may be the same are an error. The plan warns of attempts that write the same file (the
   repeats of a point: `{repeat}` in the path and in the step script gives each its own) and of a step script
   that ends in `exec PROGRAM` (nothing runs after it). The copy is made by lines shipyard adds to the attempt's
   `step.sh` (`# shipyard: outputs` … `# shipyard: end`): what is copied back is not what runs, so adding, changing
   or removing such an output does not outdate an attempt. Each is copied back once the attempt ended (completed, failed, timeout,
   out of memory: at once, its job still running; cancelled, not run: once the job ended), with `stdout`, `stderr` (always)
   and the profiler's reports; one added later, from the attempts there are: *Fetch*, below. **Only if** a condition
   holds (*only if* under the file's row, `when = "code == kronos and nodes > 10"` in study.toml; empty: always;
   while it is typed, the names it can read below it, a click writes one; then *expected of 12 of 40 attempts* of the
   plan, or what is wrong, at the field; a value renamed is renamed in it too): of a point where it is false
   the file is not copied back, not fetched, not missing, and a value taken from it is none without a problem;
   It has `and`, `or`, `not`, `( )`, `=` (the same as `==`),
   `!=`, `<`, `>`, `<=`, `>=` (`1 < nodes <= 16`), `in [1, 2]`, `not in (…)` and on each side the arithmetic
   of the placeholders (`prod(lattice) == 256`, `lattice[0] * 2 > 8`; `/` as usual), of the names: the
   study's values (and computed ones), `code`, `variant`, `branch`, `machine`, `target` (`daint%gpu`),
   `env`, `nodes`, `ntasks` (of the job; a run of before: of its sbatch options) and `repeat`; a value of
   the study of one of these names is that value. A code or machine by its id or title (one that is not
   there, renamed in the configuration: an error of the study's settings, not of its loading: its head says
   to put it right, with a link to the field, red there and in the Summary; Run… refuses until then,
   and nothing is worked out of the condition: expected of each attempt, never missing); a word that is no
   name is a text opposite a name (`code == kronos`, `code in [kronos, tmlqcd]`), in quotes where it has
   `-`, `/`, `:`, `%` or spaces (`env == "prgenv-gnu/25.07"`). Numbers compare as numbers, grids whole
   (`lattice == 8x8x8x8`), the rest as texts; `<` of a text or a grid is an error. A name an attempt has not
   (a run of before without its nodes): the file is expected there but never missing; a point where it
   cannot be worked out (a division by zero): expected, and the plan says so, as it says of a condition no
   run fits. It is read as the study is now: changed, it outdates nothing, an attempt it is now true of misses
   the file (*not asked for then*: Fetch), and a file copied back before stays (the attempt's files mark it
   *output, not expected*; what a path matches, below it, is of the newest run it is expected of: *not expected
   here* of the attempt picked). *In results/* (default: each): also in the results folder
   (`files/MACHINE/POINT/ID/…`, hard links where it can), its path a column of `results.csv`
   (`keep = [...]` in study.toml). The values are taken from these files afterwards, in the study's
   *Post-process* tab. The results folder (default `results`) is chosen here too. *▾* beside a path
   lists the files the step script (and the input files) write: each `shipyard_capture -f FILE` and
   each redirect (`> FILE`, `2> FILE`, `>> FILE`, `2>> FILE`, `&> FILE`; not `/dev/…`, a shell
   variable's or an absolute path), with its line, in the directory the script is in there as its `cd`
   lines have it: after `cd {point_dir}` a `> out.txt` is `{point_dir}/out.txt` (`cd out`, `cd ..`,
   `cd {run_dir}` too; a subshell's `( … )` its own), not after a `cd` to an absolute path or a
   variable's (not known).
10. **Summary:** the study as it will be saved (what runs where, how many data points, the sbatch options
   and node-hours of a job, files, results), what is still missing or wrong, and the changes since
   it was saved (the scripts and files as line diffs); a click on a line goes to its tab. A warning
   lists the study's placeholders that nothing uses (its values, the scaling's: not in a step script,
   an input file, an output path, a build
   parameter, profiling or the hooks): data points that would differ only in their names. Each is listed;
   for `{nodes_grid}` or `{global_size}` (or `{nodes}`, `{local_size}`; `{size}` counts as `{global_size}`) a note says when the other of the
   pair is used (enough if the program needs only that). Another warning lists values like
   `1x2x3x4` of which only some parts are used (`{NAME[1]}`), never the whole value nor all parts.
   *Where each value is used* lists, for each of the study's values (its own and
   the scaling's), every place that uses it: the lines of the step
   scripts and input files, output paths, profiling, the changes to the build and hooks (each a link to
   its line or field), or that it is not used. A value in a computed value is *used via {C}* (a link to C's row;
   A → B → C: A via B, B via C), beside its own places: used if C is. If C is not used, neither is
   it (*via {C}, which is not used*, and in the warning).
   With several step scripts (or versions of one for some machines) a value of two or more values that one of them does
   not use, nor anything else its data points get (an input file, an output written elsewhere, a patch, the hooks, the
   run settings of its machines), is said of that one: *{P} is not used in step sendrecv: its data points with P = 1, 2,
   4 are the same*, a link to it, here and in the tab *Steps*. One used in none: once, as above. `shipyard study plan`
   says it too.

**Problems and warnings** (in the study's Data points, Builds, Preview, or when it is saved or does not load) end with a
link to where they are: *→ env lines on daint*, *→ output file out*, *→ computed value vol*,
*→ shared directory*, *→ warm-up repeats*; an unknown `{placeholder}`: the field that has it. It opens Settings at
that field, the line or the placeholder selected (from the TOML: the form); a One in the configuration (a machine's or code's run
settings) says so.

**Placeholders**, listed beside every tab with the tab that defines each and the values of the
previewed attempt (click one to insert it; each tab says which it defines and which it can use): the scaling's and your values, `{nodes}` and `{ntasks}` (from the sbatch options, the study's and the configuration's, and tasks per data point, unless a value
of yours has the name), `{launcher}`, the attempt's `{study}`, `{target}`, `{repeat}`, `{point}`, `{step}`,
`{run_dir}`, `{point_dir}` (the attempt's own directory: Output), the build's `{prefix}`, `{src}`, …, the machine's `{machine}`, `{root}`, flags and sbatch options (`{sbatch:NAME}`), the build vars and the
run vars (each with where it is set). `{NAME[0]}` is the first part of
a value like `64x64x32`, `{a[0] * b[0]}` arithmetic of them, `{{NAME}}` writes `{NAME}` itself, `${VAR}` is the shell's.

- **Running** (*Run…* on the page, of the repeats chosen, or of the whole study with nothing chosen; `shipyard study
  run NAME [SEL] [--next | --up-to N] [--job-time TIME] [--note TEXT] [-d]`): the repeats that are *to do*, *failed* or *not run*; the others are left
  out, each said with why (collected already, under way, never run). *Only the next of each* (`--next`, what a Try was): the
  first missing repeat of each data point, its warm-up first. *Up to N repeats of each* (`--up-to N`, 1 to the study's
  repeats, its warm-ups among them as Settings counts them: up to 2 of w1 r1 r2 is w1 r1): those past them are left out. It shows its plan first (`shipyard study plan NAME [SEL]`;
  nothing goes in):
  ```
  Run 1,395 repeats of 186 data points on 3 machines: 18 warm-ups, 1,377 repeats; 24 jobs; ~38 node-hours; 2 builds
  jureca%a100 · P=2 (16 nodes): 93 data points
    job 1    warm-up + r1    186 steps  ~1h40
    job 2-6  r2 … r6         93 steps   ~50m each, after job 1
  left out: 12 never run · 40 collected already
  ```
  each shape's jobs, steps, time and node-hours, what is left out and why, the builds still to make, the problems, and
  the machines not verified (*Verify first* / *Run anyway*). Above the plan, the *time limit of each job* of this Run
  (hours, minutes and seconds; `--job-time TIME` for `study plan` and `study run`): every job and array task gets it as its `--time`, as many data
  points in each as fit; changed, the plan is made again (longer: fewer jobs). Empty: the study's longest job of each
  machine (Settings → Job), each job its steps' sum. A data point that alone needs more than a job may take is left out,
  said, with *raise to …* (what it needs); a warm-up and its r1 longer together, each not, run apart (r1 in the array
  after it). Beside it the time from which there are fewest jobs, a link. The study keeps its own. Data points of different codes, variants, builds and step
  scripts share a job when their shape is the same; a warm-up collected and current is not run again, and one queued or
  running in another Run's job is waited for. Then it requests the builds the data points need (with the codes they
  need), and, once a build is done, freezes it into a snapshot (`<root>/snapshots/b<id>`, with an `env.sh` pointing at
  its dependencies' snapshots) so that later builds don't change what queued jobs run. Each is made in a directory of its
  own and moved in whole, and a snapshot that lacks a program the build itself has (one cut short) is made again before
  the attempts go in. Meanwhile its attempts are *waiting* (for which build: each linked to Builds, how far it is:
  building 45% · ~7m left), then *submitting*. Each job has its directory, `<root>/studies/NAME/jobs/jID` with its
  `job.sh`, and each attempt its own, `<root>/studies/NAME/runs/MACHINE/POINT/ID`, with its `step.sh` (its step script
  filled in) and `shipyard.env.sh`: the environment it had before its launch, to `source` by hand on the machine, on a
  login node or in an allocation of your own (it runs nothing; a uenv it ran in, `--uenv` among the sbatch options, is
  named in it: start it first). The attempt's view shows the line to source, with *Copy*. The job script is shipyard's:
  ```bash
  #SBATCH --nodes=16 --ntasks=16 --time=01:40:00 --job-name=… --output=…
  # attempt 8812: code=kronos step=WilsonDirac L=4 P=2, warm-up
  … its step (srun --job-name=sy8812 --time=10 …) in 8812/, its exit and times into 8812/shipyard.step
  # attempt 8813: its r1, only after its warm-up
  [ "$(cut -d' ' -f1 …/8812/shipyard.step)" = 0 ] && { … sy8813 … }
  ```
  A submission refused (sbatch's error) fails its attempts: *submission failed*, with sbatch's message. A submission goes
  in once: cut off (shipyard stopped, ssh broke), its job is looked for on the machine first, and only if it is not there
  are its attempts submitted anew. A directory there already that is another shipyard's is never written into: the
  attempt fails and says so. Nothing goes in by itself: a failed, not run or outdated repeat is run again by *Run…* of it.
  *Run…* takes the repeats **to do, failed, not run and outdated** (of the chosen, else of the study), in one Run; its
  dialog has a tick per state, with how many (one unticked: left out, e.g. outdated ones you would rather *Accept…*). Of
  the chosen it also offers **collected** and **files missing**, not ticked: ticked, a new attempt of each that replaces
  the one that counts once it succeeds (if it fails, the old one still counts, *rerun failed* beside it; `shipyard study
  rerun NAME SEL` the same in a terminal). **N more…**
  (`shipyard study more NAME SEL -n N`): N more repeats of each data point chosen, run at once.
  Each Run has a number, `#106` (going on from the Tries and Runs of before), and a note of yours (*after the OpenMP
  fix*); *Since you last looked* on the Overview has each, and `shipyard study runs NAME` lists them (`--note K TEXT`,
  `--dont-count K`, `--count K`).
- **Verify** (the study's tab between *Builds* and *Post-process*; `shipyard study verify NAME [--on M]`, `--show` only
  shows it): a row per machine, build and step script (its version there), checked on the machine as an attempt runs it,
  once what it runs is built, without running it. On a login node, in the attempt's uenv (`--uenv`, `--view`): the build's
  env.sh and the run environment are loaded, the variables of `requires_run_env` checked, *setup* and the step script
  read, and every program of a line with `{launcher}` found and `ldd` run on it: a library *not found* (or a `version …
  not found`) fails it, of a script its interpreter. After the launcher's options the program, what it goes through
  (`env`, `bash -c '…; exec "$@"' --`, `numactl`, `nsys profile …`, a wrapper script; `a : b` of `srun` both) and the words
  that are the path of an executable file there (another, an input, is an argument, no error); lines continued with `\`
  as one; the script's own variables and functions followed, each value one may have (`if`, `&&`). Also of a line that
  begins with `{prefix}/…`, `{build}/…`. Nothing of it is run. Libraries often only on compute nodes (`libcuda`,
  `libnvidia-*`, `libcxi`, `libpmi`) are noted, not failed. The launcher (the first word of `{launcher}`: `srun`, `mpirun`
  …) must be found there, and Slurm is asked whether it accepts the job (`sbatch --test-only`, outside the uenv; nothing is
  submitted; the shell launcher: not asked). Each build's environment is compared with the one it was built with
  (`shipyard check`): a change is a warning (⚠). The state is a badge (checking …, verified, failed, outdated, not
  verified, disconnected: the machine not connected); clicking it shows all of the check. A program given by a path
  relative to the attempt's directory is not checked (said so); a `{launcher}` with no program to be found (`{launcher}
  $(which x)`) is said with its line, and never verified. What was verified is remembered per machine, build and step
  script, until what it launches, the environment, the uenv, the sbatch options, the launcher or the build changes
  (*outdated*). Below a check, *In a shell there* (open if it failed; `study verify` prints it for those that fail,
  `--commands` for all) says how to do it by hand, numbered, each with its *Copy* and *Copy all*: `ssh`, the uenv,
  `source` of its `env.sh`, `command -v` of the launcher, `ldd` of each program (those that failed first), `sbatch
  --test-only`, and on a compute node `salloc` with the job's options, then the program as the step launches it. Verify
  leaves these files on the machine, `<root>/studies/NAME/verify/MACHINE@ENV/…`, written over by each check. **Run…**
  asks first while a machine it runs on is not verified (*Verify first*, *Run anyway* or *Cancel*); `study run`
  prints a notice and goes on.
- **The state of a repeat** is the same everywhere (the Overview, Data points, Results, the CLI, Needs attention):

  | state | when | look |
  |---|---|---|
  | collected | the attempt that counts exited 0, its outputs are here, it is current | green |
  | files missing | it exited 0, but an output is not here (*Fetch*) | green, marked |
  | outdated | collected, but what it ran changed since: the step script, setup, an input file, the run environment, the sbatch options, its build | striped |
  | failed | its newest attempt failed: exit ≠ 0, out of memory, its step's time ran out, cancelled not by you, submission failed | red |
  | not run | its attempt never started: its warm-up failed, the job's time ran out before it, a node failed, the job cancelled by you | grey-red, with why |
  | queued | its job pending (the reason, the expected start) | blue |
  | running | its step running (*step 12 of 93* of the job) | purple |
  | to do | no attempt, or none that counts | empty |
  | never run | a `[[never]]` rule catches its data point (an attempt there stays shown) | grey |

- **Which attempt counts:** of each repeat the newest that exited 0 and is current (or accepted), unless you say *Don't
  count* (of the attempts chosen, or in an attempt's view; unticked in Post-process; `shipyard study dont-count NAME
  ATTEMPT…`; a whole Run: `study runs NAME --dont-count K`). *Count* (`study count`) takes it back. The repeat's
  other attempts stay, *N other attempts*, each with why it does not count. Those that count are what the results have;
  the first *warm-up repeats* of a data point are its warm-up (`w1` …), the others `r1`, `r2` ….
- **What an attempt is now** is worked out against the study as it is now, whenever either changes:

  | | an attempt that exited 0 | what to do |
  |---|---|---|
  | (nothing said) | is as it would run now | |
  | **outdated** | what it ran changed since: its step script, setup, an input file, the run environment, the sbatch options, its build | *Run…*, or *Accept as current…* |
  | **files missing** | the study copies back a file the attempt has not here | *Fetch*; it counts all the same |
  | **accepted** | outdated, but you said this change does not matter | *Undo* |
  | **no longer in the study** | its data point or machine is gone | it stays; *Give them a value…* |

  What is copied back, what is read from it, post-processing and plots never make an attempt outdated.
- **Accept as current…** (of the attempts chosen, or an attempt's; `shipyard study accept NAME --attempt ID | --run K`):
  for a change that does not matter (a comment, an `echo`). It shows of each change how it is (as the attempt ran it
  against now, a diff of each part: the step script, setup, input files, the run environment, the sbatch options; built
  anew: the environment of each build, − then, + now; the changes to the build or its commit, with the commits between),
  the attempts of the same change together, each ticked. Once accepted they count, and say *accepted*; another change
  makes them outdated again. *Undo* (`--undo`) takes it back. Attempts submitted before shipyard kept what they ran (the
  converted ones): their why only.
- **A file forgotten?** Add it under *Output*: the attempts that exited 0 say *files missing* and why (not asked for when
  it ran, not written …), and **Fetch…** (of the attempts chosen, an attempt's, a click on its badge *N files missing* or its
  repeat's *files missing*; `shipyard study fetch NAME [--attempt ID] [--point P] [--on M] [--run K]`) copies
  it from their directories on the machines and takes their values anew. It first shows what each attempt misses, then,
  looked at on each machine (side by side; one not connected is said, with *Connect*), whether it is there and the files
  it would copy (size, time); its button: *Fetch 12 files (34 MB) of 5 attempts* (`--look`: the same, nothing copied).
  Nothing runs again and nothing here is replaced. One written elsewhere (`$SCRATCH/…`) is taken only if it was written
  while that attempt ran. *directory gone*: it was deleted there. Only by hand: shipyard does not fetch by itself.
- **A value added** (*What varies*) that the attempts there are did not have: the form asks below it: *The 4 attempts there
  are had:* (`Q = 1`). They are then attempts of the data points with `Q = 1`, current if they would run the same now. Left
  empty (or added in the TOML) they are *no longer in the study*, until *Give them a value…*, or `shipyard study assume
  NAME Q=1`.
- **Attempts no longer in the study** (of a data point or a machine the study no longer has: `L = 6` no longer one of the
  values of `L`) are not in results.csv; *Data* can take them. They cannot be run again.
- **Selecting the data** (*Data* above Results, Post-process and Plot, one choice for the three; kept while the page is
  open, in its address): *Current*, the attempts that count (the default: what `results/` has); *Latest*, the newest
  attempt that exited 0 of each repeat, of any version; *Runs…*; *Versions…* of the study; *All*; and *+ Filter…* by a
  column of the results or a value of the study. *Save as…* keeps one under a name. With *Current*, beside it how many
  data points are outdated; *Show* takes *Latest*. So the attempts of before a change and after it are side by side in
  Plot: *All*, with `version` or `collect` as the series. As text, for `shipyard study results NAME --data SPEC`
  (`--summary`) and the `data = "…"` of a `[[plot]]`:
  ```
  latest
  runs:12,14
  versions:3-5,7 where machine=daint state=completed|failed
  all where current="files missing" L=8|16
  before the OpenMP fix              # (the name of a saved one)
  ```
  (`batches:` is still read.) Saved ones are in shipyard's database, not in study.toml (`shipyard study select NAME
  [--save NAME SPEC] [--delete NAME]`); a plot that names one not there draws the current attempts and says so.
- **The Results tab:** above its table how many data points, repeats (of other *Data* than *Current*: attempts) and values taken from
  them it has (*336 data points → 1,077 repeats → 13,428 values of `time`*; of several metrics: hover, how many of each); a
  value that is the same in all rows is said there, not a column. `#` numbers the rows as they came: a row
  keeps its number however the table is sorted or filtered. The table shows 100 rows at a time (or 50, 500).
  The funnel in a column's head filters by it: its values to tick, each with how many rows it has as the other columns
  are filtered; what a text contains; a number *from* – *to* (a time: `10m`, `1h 30m`); of a metric how its values spread, and the rows with or without one
  where some are missing. The search field looks for each word in all columns (also a repeat's state), and takes
  conditions by a column's name: `grace nodes>=8 Kernel=M,Mdag time<0.1` (`=`, `!=`, `<`, `>`, `<=`, `>=`; a comma: one of them). What is
  asked is beside it, each with its ✕, and the counts say *42 of 336 data points*. *Download these N rows*: those rows of `results.csv`,
  in the order shown. This is of the table only: what Post-process and Plot take is *Data*'s.
- **The study's tabs:** **Overview** (first): the repeats as a bar (collected · failed · not run · queued/running · to do ·
  outdated · never run), by machine; *Since you last looked*: each Run since, by state (*#105 Thu 17:35: 2,790
  collected, 93 failed, 1,302 not run (warm-up failed), 1,116 queued (daint)*); a count chooses those repeats on Data
  points; the node-hours its jobs used, of each machine and environment and in all (each job's as Slurm has it,
  its elapsed × its nodes; one not ended yet: its attempts' that did; a run converted to data points: its job's, its steps'
  own times were never kept); *Storage*, what it takes on disk, by machine and environment too: here (its files copied back,
  with what scripts made of them here, e.g. a profiler report exported to `.sqlite`; its results and own files; as `du` counts
  it, a file with several links once) and, once asked (*Measure on the machines*: `du` of its directory there, of many files a
  minute or more; kept, with when it was), on its machines (its attempts' directories, its shared data and jobs). **Data points**: a row per data point (grouped by their values, then step;
  *+ Filter…*: a value's dropdown, the data points of the values ticked, as Results, Post-process and Plot have; or
  *machine*: the columns of the machines ticked), a
  column per machine (the machine over its environments); a cell is the data point's repeats as small squares, the
  warm-ups apart (`▪|▪▪▪▪▪`), coloured by state; hover: the repeat, its attempt, why. Click chooses (a square, a cell, a
  row, a column, Shift a range), or choose by state (the chips) or by Run; arrows, Space, Shift and Enter on the
  keyboard; the choice is kept per browser tab. A double click (or Enter) opens the data point's tab. The bar acts on
  what is chosen, each command with how many it does and what it leaves out and why: *Run…*, *N more…*,
  *Count* / *Don't count*, *Accept as current…*, *Fetch…*, *Cancel*, *Clean up…*, *Delete…*, *Never run…* (a rule per machine that
  catches them; their attempts stay). **Jobs**: the study's jobs by Run: shape, Slurm job, state, once it started
  its progress (a bar of its steps: completed, failed, not run, the one running; *12 of 80 steps ended · step 13
  running, 6m 46s of 15m*), how long it took, or so far, of its time limit (*took 12m 19s of 1h*; its limit alone before it
  starts), node-hours, its attempts by state, *Cancel*. Its caret ▸, or a click anywhere in its row, opens it, several at
  once: its *Attempts* (a line each: its data point, repeat, how long it took, or so far, of its step's time limit, a
  warm-up's its own, its state), its *History* (made,
  submitted, queued and why, running, how it ended, cancel asked), the job's own `job.sh`, stdout and stderr, a tab each
  (`shipyard study jobs NAME [--run K]`). A job `sacct` says ended has ended,
  also while `squeue` still has it *completing* (its nodes not cleaned up yet). A job pending with nothing left to run
  (its attempts all cancelled, also while it was being submitted) is cancelled (`scancel`) and shown so; one cancelled
  before it started is *cancelled*, though Slurm keeps no record of it.
  In a terminal: `shipyard study status NAME` (repeats by state, by machine; `--run K`, `--all`) and `study points
  NAME [SEL]` (a line per repeat). SEL, in every command that takes one: `--attempt ID`, `--point P`, `--on M`,
  `--run K`, `--state S`, `--values NAME=V,V` (each may repeat).
- **A data point's tab** (several open, ✕, in the address: `#/runs/S/point/TARGET/SLUG?att=ID`): its repeats, each with
  its attempts (the one that counts first); *Times…*: what it took on each machine and environment (or every data point of
  its step), as Settings → Steps shows a step's. An attempt's view: its Run and job (its step's name), each a link to
  the tab Jobs (its Run unfolded, the job marked and its attempts listed; Back: the attempt again), the version of the
  study it ran with, whether it counts and why not, what it misses, its **history** (each state it went
  through, with its time: asked for by its Run, waiting for its build, submitting, queued, running (its nodes), how it
  ended and why, copied back, fetched, accepted, to count or not …; `shipyard study history NAME POINT|#ID`), its errors
  (below), *Cancel*, *Fetch…*, *Accept as current…*, *Count* / *Don't count*, *Delete…*. It has tabs for
  stdout, stderr, the files opened and **Files**: a browser of the attempt's files, one directory at a time (its
  directories first, each with how many entries; each file with its size and when it was modified), marked: *output* (an
  output file of the study), *shared* (of its shared directory); a path to go back up, the directory's full path with
  *Copy*, a filter of the names (*below too*: the names below it, the first 500); *copied back* (the files here; what
  shipyard did not copy back marked *made here*, a file copied back but changed since *changed here*), *on the machine*
  (its directory there: all it wrote, those not copied back marked *machine only*; a running attempt's default) or its
  *shared directory* (*Delete…*: the directory shown, with all in it). A file opened is a tab of its own (✕ closes it): a text file its end (20 kB; *the start*, *more*),
  another what it is (as `file` says); a file copied back can be downloaded. `shipyard study log NAME POINT|#ID [--bytes N]`: the
  end of its stdout and stderr.
- **Deleting** is always by hand: **Delete…** of the attempts chosen (or an attempt's) lists them with what each takes here
  and on its machine; their files copied back, their rows and history go, their directories on the machines only if
  ticked too (`shipyard study delete NAME SEL [--there]`, `study reset NAME POINT|#ID` one attempt); those under way cannot
  be. The shared directories stay (*Repeats* lists them).
  **Clean up…** (beside *Run…* in the head: of the chosen, else of the whole study; in the bar: of the chosen) deletes
  only the attempts that ended and do not count: a tick per kind (failed, timed out, out of memory, node failure,
  submission failed, cancelled, not run; *completed, replaced*: a newer attempt of its repeat counts, not ticked at
  first), with how many and their size here. By default only of repeats that succeeded (one of their attempts counts);
  *also of the repeats still to do* (they are to do again, why they failed gone with them); of the whole study *also of
  the data points the study no longer has*; *also their directories on the machines*. Never the attempt that counts,
  nor one under way (`shipyard study clean NAME [SEL] [--kind K] [--open] [--gone] [--there] [-y]`).
- **Studies of before** (a job script, Tries and Runs): every one is converted at the start of `shipyard serve` and of
  every command (but `drive`), once: its study.toml written anew with step scripts (each launch of its job script a
  step), its runs as attempts (in their Tries and Runs, now Runs of the same numbers; one current stays current, one
  outdated stays outdated), their files here moved to the attempts' directories. Runs under way then are marked failed
  (*under way when it was converted*): run them again. Backups first: `~/.shipyard/shipyard.sqlite.before-points`, and
  in the study's directory `study.toml.before-points` and its job scripts (`job.sh.before-points`). A study that cannot be
  converted (its study.toml has a problem, say a value its job script needs that is not defined) is said (stderr, the
  log) and stays as it was: its page shows only *Settings*, with a banner; put it right there, then **Convert…** (in its
  header: the changes as a diff, its runs as attempts by state; `shipyard study convert NAME [--show]`).
- **Following:** `squeue`/`sacct` per machine, every 20 s while something runs and 90 s while pending (the pending reason
  and expected start shown); node-hours from the elapsed time and nodes. Each machine is followed by itself, its attempts'
  files copied back beside that, one after the other: one that does not answer holds up its own only (its builds and
  attempts stay as last known; its dot says why). `sacct` asks of a job's steps by their names (`sy<ATTEMPT>`), during the
  job at the polls and once more when it ended: a step's state and exit code are Slurm's; `shipyard.step` where Slurm has
  none (the shell launcher). A running job says at which step it is (`squeue -s`: *step 12 of 93*). When a warm-up job
  ended, the tasks of its repeat array left with nothing to run are cancelled. Steps a job did not reach (its time ran out,
  a node failed, cancelled) are *not run*, with why. `serve` does it, else `shipyard study run` (without `-d`) keeps at
  it until its attempts are final. `shipyard study cancel NAME [SEL]`: queued ones are skipped (a job left with none:
  `scancel`), a running step is cancelled.
- **Errors:** an attempt that failed shows its error messages, read from its files here (stderr, stdout, the files of its
  `shipyard_capture` calls, then the others it wrote): each once (the same but for numbers, nodes, tasks, addresses: how
  many times, in how many files), the program's own first and srun's last; a line with WARNING is none (unless it says
  ERROR or FATAL too). Each has a link to its line: the file's tab, loaded around it, the line marked. Its files not here:
  it says so (Fetch). The reason in one line (Data points, `study status`) is its first error. `shipyard study errors NAME
  POINT|#ID`.
- **Results:** an ended attempt's directory is copied back to `<study>/runs/MACHINE/POINT/ID` (stdout, stderr, the output
  files; failed ones too; meanwhile it says so, its files shown as they are on the machine; a copy cut short is done
  again), the values are extracted there, and the results folder (`<study>/results/`, or the folder chosen) gets them:
  `results.csv` has a row per attempt that counts (its warm-up rows too): target, the data point's values (`step`, `code`,
  `variant` among them), repeat, state, build, commit, parameters, environment fingerprint, job, nodes, elapsed,
  node-hours and metrics, then which attempt it is: `attempt` (its number), `collect` (its Run), `version` (the
  study's it ran with), `at`, `current` (`yes`, `accepted`, `files missing`); a value of the study with one of these names
  takes its place. `files/MACHINE/POINT/ID/…` has the files kept whole (hard links to the copied-back ones where it can).
  When the values taken change (saving the study, `shipyard study results`), they are taken anew from the attempts'
  copied-back files.
- **A result for each:** a CSV file with a row per Nf has several results of one attempt. `by = ["Nf"]` in its
  `[[extract]]` (*a result for each* in Post-process, which lists the file's columns with their values; of a CSV column
  only) takes the value once for each value of the column Nf (of several, `by = ["Nf", "Nc"]`, for each combination), of the
  rows where the condition holds. Nf is then a value of the results as those of the data points are: a row of results.csv for
  each, with a column Nf (an attempt's elapsed time and node-hours are in each of its rows: count them once), the repeats
  combined per data point and Nf, in Plot x, series, plot series or fixed. Ticking Nf takes what fixes it (`Nf==8`) out of
  the condition, unticking puts it back; *Save* fixes Nf to 8 in the plots of that value (and of what is derived from it):
  they stay as they were. Several rows for one Nf: it says in which columns they differ, and the first, last … of them is
  taken as said there. A step script or a code without Nf has one row per attempt as before; a plot with Nf fixed, or a plot
  or line for each Nf, has it still. A name the study or its results have already cannot be one. No attempt is outdated by
  it; an older shipyard refuses the key.
- **The page** (*Runs*): the studies, a study's plan (node-hours, builds, problems), its data points
  × machines with their repeats' states, their output, the results table and its settings;
  *Post-process* takes the values from the ended attempts' copied-back files: text patterns (a
  regular expression, its first `( )` the value, or the one chosen: `group`, a number, a name or 0 for
  the whole match), CSV columns (by name or number; ▾ lists those of the file in the attempt shown, each with
  its first value; optionally only the rows where a condition holds, `where = 'solver == "cg" and
  Nx*Ny*Nz*Nt == {prod(lattice)}'`: columns by name, `` `any name` `` or `` `3` `` (by number) in backticks,
  numbers, `"texts"`, the attempt's values as placeholders, `{lattice[0]}`, `{prod(lattice)}`, `{solver}` (also
  inside `"…"`), + - * / // % **, the functions below, == != < <= > >=, `and`, `or`, `not`; a number compares as
  a number, with a text as text; a list of conditions: each must hold; and *a result for each*, above), JSON keys (in stdout, stderr or an output
  file; the last, first, the n-th (from 0: `match = 2`) or all if found several times), derived columns (`gflops = flops / elapsed
  / 1e9`: numbers, the values, `elapsed_s`, `node_hours`, `repeat`, + - * / // % **, `x[0]`, `abs`,
  `min`, `max`, `round`, `sqrt`, `log`, `log2`, `log10`, `exp`, `len`, `sum`, `mean`, `prod`: the arithmetic of
  placeholders, `{…}`, with `/` as usual; a grid value, `16x16x8`, is its parts, part by part: `volume = prod(lattice)`,
  `lattice[0]`), each with an
  optional unit and code. Each value taken and derived column has two units: `unit`, the number as it is read (or
  as the expression gives it), and `show`, the unit it is in in the results (default: `unit`): the number is
  converted into it when it is read, so results.csv, summary.csv, the tables, the plots (`bw [GB/s]` on the axis)
  and the derived columns that use it all have it in `show` (`unit = "µs"`, `show = "s"`: `× 1e-06`; `s` and
  `GB/s` cannot be: an error). `code = "quda"`: worked out (or taken) for that code's attempts only; the same name
  of each code (values taken and derived columns: `time` taken from kronos's output, and of quda `time = iters *
  t_iter`) is one column when they all `show` the same unit, else one column of each unit, `time [s]` and
  `time [ms]`: Post-process says so at each, with a button per unit they can all be in (*all in s*: each
  `show = "s"`); a plot of `time` then plots neither (it says why: plot `time [s]`, or give them one unit). A
  derived column uses a name in one unit only: of every code, a name in several units is an error (its numbers
  would be of different units), of one code (`code = "grid"`) it is that code's. Values kept from before a name
  was in several units are taken anew once (results.csv). A name of every code, without `code`, is its only
  one. And the
  repeats of each point combined (mean with its standard deviation, median, min or max:
  `results/summary.csv`; the warm-up repeats left out). Live as you type, on the ended attempts: an attempt's file
  with each match marked (the `( )` and the match used in their own colours; a CSV column faint, the
  row(s) taken strong), a table of every attempt's values (what is not found, and why; a value with no name
  yet as `<unnamed>`: *Save* asks for one), the summary. A pattern that takes too long is stopped (6 s).
  Which attempts are in the results: those that count and match `only` (each a part of the repeat's name
  `MACHINE/POINT/rN`, rN its place, e.g. `SOLVER=cg`, or a pattern with `*` `?`; none: all). Unticking an attempt in the
  table is *Don't count* (above), at once. *Results* shows them, with *Download
  results.csv* (and *summary.csv*, *results.zip*: the files kept whole too); *Data* above takes others.
  *Save* writes `[[extract]]`, `[[derive]]`, `combine` and `only` into study.toml and takes the values anew
  from every ended attempt; attempts that finish later get them too;
  *Plot* draws the values of Post-process (as edited there, saved or not): the ended attempts in the
  results (or of *Data*), without the warm-up repeats; of the outdated and set aside only those a plot's *Data* takes. At
  most 20,000 attempts: more (by machine, then data point) are said above the plots, the plots lack the others. A missing value is simply not drawn: an attempt that failed (or
  timed out …) shows the values it has numbers of,
  noted under the plot and with its state where a point lists its attempts; elapsed time and node-hours
  only of completed attempts. The Results tab lists every point of the ended attempts, such
  attempts with their state beside the repeat; a value missing is `-` (hover: why, e.g. `no file n=3/out.txt`). Each plot opens and closes with its caret (the first open at first, a new
  plot or a copy open; closed: its name, what it plots and its downloads). Each plot has an x (a value of the attempts, or a number), one or
  more y on one axis, each axis with a scale as matplotlib's (`x_scale`, `y_scale`): linear, log (its
  base: `x_base`, 10, 2 or e; none: 10, on x 2 where the x are powers of 2), symlog (log both ways,
  linear within ± `x_linthresh`, none: 2; and a base), logit (fractions between 0 and 1) or asinh
  (like symlog, smooth; linear within about ± `x_linthresh`, none: 1); a scale its values cannot have
  (log of 0 or less, logit outside 0 to 1) is drawn linear, a series (a line and
  colour per value, or per machine, `commit` (of the attempt's build), `version` (the study's it ran
  with, vN of History or its name) or `collect` (its Run; `batch` is still read), those when they differ between the attempts: e.g. the
  attempts of before and after a change side by side, with *Data* All); a series of several (ticked in its dropdown, `series = ["code", "P"]`;
  one is written as before, `series = "P"`) draws a line per combination of their values there is in the attempts, labelled
  `code=kronos · P=1` in the order ticked; the other values are fixed to one each (a warning when a point would mix attempts that
  differ in a value, and when there are more than 20 lines). Values that vary together (paired in `[zip]`, a code with its variants) are fixed together:
  one fixed fixes the others to what goes with it, *all* frees them too; one that x, the series or the plot series decides is not offered. A plot series (`panels = "NAME"`, or several: `panels = ["machine", "P"]`, a plot per combination there is) draws a plot per value of NAME,
  side by side, `columns` of them in a row (none: up to 3; `columns = "Nf"`, a name of the plot series: a column for each value
  of Nf, a row for each of the others, e.g. per step script, a place without data empty; on a phone one below the other), each with the series' lines (one colour and
  marker per line in all of them; the legend in the first, or outside them all), titled `panel_title` (none: `NAME = {NAME}`)
  under the plot's title; `share_x`, `share_y`: one range on that axis in all of them, its numbers and
  label once (under the bottom row, in the left column), as matplotlib's `sharex`, `sharey`; the
  downloads have them all (the data a column per NAME, the script `plt.subplots`). A name is x, a series or a plot series, never two: the last one chosen.
  *Also under x* adds rows of labels under the x-axis, below its label: another value or number of the same points (e.g.
  `L` under `problem_size`), a thin axis each with a mark at each point and its value there (of several attempts or lines
  at one x: `16–24`, texts `a/b`; too close: those that have room, the last one always), its name below (none: the
  value with its unit; its own beside *x label*, `{NAME}` filled in); a figure 32 higher per row, the plot as large; of a
  plot series with *shared x* under the bottom row only. Saved as `x_also = ["L"]` and `x_also_labels = {L = "lattice
  size"}`; in the downloads too (a column each in the data, `annotate` in the script); an older shipyard refuses
  `x_also`, as each new key. Each point is the mean, median or minimum of its repeats,
  and its error bar is their standard deviation, standard error, 95% confidence interval
  (t-distribution) or min–max. A plot shows the value, the speedup `t₀/t`, the parallel efficiency
  (strong: `t₀·x₀/(x·t)`, weak: `t₀/t`; the relative errors of `t₀` and `t` are combined) or the
  value per x, with an ideal line (dashed). `t₀` is the time at the *baseline*, `x₀`: none chosen, the
  smallest x of each line; else an x of the points, e.g. `nodes = 2`, saved as `baseline = 2`. The plot (value,
  ideal line, axes, downloads) then has this x and the larger ones only; a line without a point there has
  no speedup, efficiency or ideal line, and is named. Another x chosen: no baseline. An older shipyard refuses the key. Templates:
  *strong scaling* (time, log–log, and the efficiency), *weak scaling*, *throughput*, *free*.
  Title, axis labels, legend, colours, lines and markers can be set, and the label of each line in
  the legend: one for all (*line label*, e.g. `{SOLVER} solver`) or a line's own (beside its colour).
  The legend is in a corner of the plot (of a plot series: of its first one; labels cut at 36 letters) or
  outside, on the right, on the left, above (under the title) or below (`legend = "outside right"`, `"outside left"`,
  `"outside above"`, `"outside below"`): one for all the plots of a plot series, its labels in full, the plots as large
  as without it, the figure and its downloads that much wider or higher. A phone always has it below. An older shipyard refuses these four.
  Where markers lie on top of each other, a line can be moved sideways by hand (*x-shift*, after
  its colour: pixels, negative to the left; saved as `offsets = {"BRANCH=main" = 6}` in `[[plot]]`,
  also in the matplotlib script); its values stay as they are. Each line can have a line of its own (solid,
  dashed, dotted, dash-dot, none: `line_styles = {"solver=cg" = "dashed"}`) and a marker of its own (circle, square,
  triangle, diamond, down, cross, none: `marker_styles`), beside its colour; unset, the plot's *lines* and
  *markers* hold. Each line has a box before its colour, ticked at first; one not
  ticked is not in the plot: its axes, texts and downloads are of the lines ticked, which keep their colours and
  markers (in every plot of a plot series; one with no line ticked is left out). *Show all* ticks them all again. Saved
  as `hidden = ["solver=cg"]`; an older shipyard refuses the key. **+ function** draws a line y = f(x) into the plot, e.g. `2x + 1`, `x^2`, `3*log(x)`
  (numbers, `x`, `+ - * / ^`, `2x` for `2*x`, `( )`, `pi`, `e`, `sqrt exp log log2 log10 abs sin cos tan min max
  pow`; `log` is the natural one), with its colour, line, markers (at the x of the plot's points), label (none:
  `y = …`) and x range (none: the points'); in each plot of a plot series, in the downloads too (the script
  evaluates it, a `lambda`). Saved as `[[plot.functions]]` (`expr`, `label`, `color`, `line_style`,
  `marker`, `from`, `to`) under its `[[plot]]`.
  In these texts `{NAME}` (or a part, `{GRID[1]}`) of a value is filled in: one with a single value in
  the plot (fixed, or the same in all its attempts; e.g. a title `N = {N}`), and in a line's label also its
  series value and `{y}`; `{nruns}` is the number of attempts in the plot (in a line's label: of the line, e.g.
  `{BRANCH} ({nruns} attempts)`); other braces stay as they are (the value buttons insert one at the cursor). Hover over a point for its value,
  error and repeats; click it for its attempts, where one can be left out (*Don't count*, as unticking it in
  Post-process). *Download* gives the plot as SVG, PNG or PDF, its points as CSV, or a matplotlib script
  with the data in it (`python3 STUDY-NAME.py` writes a PDF and a PNG). *PDF of all* (above the plots)
  gives all of them in one file, `STUDY-plots.pdf`, a page per plot in their order (closed ones too; those
  without points left out). A PDF is the figure as drawn, its size (570 × 330 pt a plot), vector, its text
  as text in Helvetica and Symbol, not embedded (a character they do not have is a `?`, and said); for
  embedded fonts, or a PDF made on the command line, the script. *Save* writes `[[plot]]`
  into study.toml; nothing is written to the results. A plot with its own `data = "…"` there (*Selecting the
  data*, above) draws those attempts whatever the others show;
  *Build* builds what the data points (or those chosen) need without running them (tab *Builds*: their
  state, progress, errors, and a link to each in the Builds view, `#/build/ID`: its log, scripts, diagnostics; tick some there and *Build* builds only those), so you can check them first; *Run…* submits (and builds what
  is still missing first), using those builds; the bar's commands act as said above, on the repeats chosen
  (`--on MACHINE` and the rest of SEL in the CLI). *Settings* → *Delete* removes the study:
  its directory here, with the results and the outputs copied back (the attempts' directories on the machines stay, and
  what Verify left there, `verify/`; not while attempts are under way). Every change is checked as a whole before it is saved.
- **Cleaning up:** `shipyard prune M --days 30` (and *Clean up*) also lists the study builds and
  snapshots no study has used for that many days, and snapshots cut short or replaced
  (`b<id>.tmp…`, `b<id>.old…`) that nothing is making now. And the core dumps of each study on the machine
  (`beverin:cores:NAME`): the files under its `studies/` named `core`, `core.*` or `*.core` that are an ELF core file
  (nothing else: an output named `core.dat` stays) and were not written to in the last 5 minutes; how many, their size,
  when the last was written, the paths behind a click; removed as ticked, only those files.

## ssh

No prompts (BatchMode) and one shared connection per host (ControlMaster, socket
`~/.ssh/plot_hub-%C`, also used by plot_hub). For a password or MFA, run `shipyard connect daint`
once: it asks in the terminal and keeps the connection open.

Everything goes through that one connection: each command is a session in it, and none logs in by itself (ssh would, wherever
the connection does not take one more: a machine's sshd lets 10 sessions into one by default, `MaxSessions`). If none is open,
the first command opens it, one login for all that wait (it ends 30 minutes after the last command; one connected by hand
stays). At most 6 commands of a shipyard are under way in it at a time, the others wait their turn: what submits jobs goes
first, and what may take long (files copied back, a Fetch, a push, a clean-up) never has more than 3 of the places. A
connection that is full all the same (another shipyard, plot_hub, a command that hangs on the machine) is waited for:
nothing has run there then, so no attempt fails by it.

### Tunnel

For servers that answer this computer but not the machines (e.g. a GitLab that turns away a
cluster's addresses: git fails with `remote-curl: bad line length character: <!do`), a code's
`tunnel` sends the build's downloads out through shipyard. shipyard runs a small HTTP proxy on
127.0.0.1 here and opens a port to it on 127.0.0.1 of the machine, on the shared connection
(`ssh -O forward -R 127.0.0.1:0:…`; the machine's sshd must allow it, `AllowTcpForwarding`, the
default). The build's environment points to it: hosts → git's `http.<url>.proxy` for those hosts
(through `GIT_CONFIG_COUNT`, git 2.31 or newer; FetchContent, ExternalProject, submodules), git only;
`"all"` → `http_proxy`, `https_proxy` (and upper case; `no_proxy` localhost), every program that heeds
them. The proxy lets through only what the tunnel names, and only with the build's random password,
which is in the build's environment only (not in its files, not on a command line): others on the
machine reach its 127.0.0.1 too. Each connection is in shipyard's log (`tunnel: build N: CONNECT
host:443`); the build's log says whether the tunnel answers where it runs (`[shipyard] tunnel: …`).
Only builds (update, configure, build, install) use it, on the node they start on: a wrapper that
moves the build elsewhere (`srun`) leaves it behind. shipyard must run while the build downloads (the
web page, or `shipyard update` following it). Not part of the recipe: changing it makes nothing stale.

## Tests

`python -m unittest discover -s tests -t .` runs the unit tests and the end-to-end tests (`shipyard serve`
and the CLI in a sandbox with a fake Slurm, the page in Chromium through Playwright); GitHub Actions runs
them on every push. See [tests/README.md](tests/README.md).
