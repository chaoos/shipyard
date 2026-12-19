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
shipyard study plan strong-daint   # a study: its runs, the builds they need, node-hours, problems
shipyard study try strong-daint --point nodes=1 --on daint  # one run first: does it run, do its values come back?
shipyard study verify strong-daint # its job scripts on the machines: run env loads, programs there, ldd finds their libraries
shipyard study submit strong-daint # builds what is missing, then submits the job arrays (--again, --point)
shipyard study status strong-daint # each point's run that counts, else its newest (pending, failed, outdated …), how many count; results: the table
shipyard study batches strong-daint # its Tries and Runs: which values, where, how their runs are now, their notes
shipyard activity --since last     # what happened since you last looked (--study, --machine, --code; --outcomes; --seen)
shipyard attention                 # what needs you, numbered, each with its command (--dismiss N)
shipyard serve                     # the same as a page: http://localhost:8766/?token=…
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
links of before, `#?q=…`, `#code@machine`, `#/build/ID`, go where they went). *Needs attention* first: a Try or Run that
ended with runs that failed (that count: each until a later run of its point is there; *Open*, *Try again*: those runs once
more, a new Try), one done and not looked at (*Open*), a build that failed or was lost (*Log*; until that cell is built
again), the builds done and not looked at in one line (each of them folded out, *All looked at*), a study's outdated data
points (*Plan*), files *Fetch* could copy back (its dialog), Verify failed or outdated where runs wait (*Verify*), a machine
not connected with runs or builds under way there (*Connect*), runs pending for over a day, a machine whose last test of its
saved settings failed (*Test again*). Worked out each time from what shipyard knows (a study's: its last summary; *not worked
out yet* for some seconds after a start), no machine asked; each goes by itself once dealt with. Looked at: a Try or Run once
its study's Runs view showed it (or all of the study's, none chosen), a build once its log was shown (also `shipyard log`),
or by *Open*; the matrix's *Mark as unread* undoes it. *Dismiss* hides one until it changes (another run of it failed, more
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

*Notify me on this computer* (Activity's head) asks the browser for desktop notifications, then is a toggle, per browser:
while a shipyard tab is open, also in the background, a Try or Run done, a build done or failed, something new in *Needs
attention* (not what one of these said already) pop up; never what you did (nor what is new of a study, machine or code you
just did something to: its runs outdated by your save). More than three at once are one (*4 builds done, 1 failed*); a click
opens what it is about. What was there when the page came is no news, and another tab or a reload does not say it again. A tab in the
background says it with its counts, up to a minute late. The browser allows them on localhost or https only: shipyard on
another computer through a tunnel, `ssh -L 8766:localhost:8766 HOST`, then `http://localhost:8766`.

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
*✓ done* in its header: each point on each machine has its repeats (but the warm-up ones) of completed runs
that count (*Run…* would add none; runs under way do not make it done).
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
time for the order it came in (an arrow shows which). The target column of a study's Results and of
Post-process → Runs is a select: the runs of one target only (with how many each has). In the tabs Runs (its first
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
  The History tab is the log of that study, machine or code: between its versions what was done (*Actions*: *Try… → #5:
  2 runs on local (with v14 added Q)*, Cancel, Delete, Build, Test, Connect, Clean up, …) and what came of it (*Outcomes*:
  *#5 done: 10 ✓, 2 failed (exit 15), 3 h 12 min, 41 node-hours*, once its last run ended, its files copied back or not;
  *update 521 on beverin%mi200 failed: configure step failed: exit code 2*, done, skipped, a test run's tests; *Fetch from
  beverin: 3 files copied, 1 not there*; *Verify failed on jureca: not set: QUDA_HOME*; a machine's connection lost for a
  minute and back, while runs or builds are under way there; *grid rebuilt on beverin%mi200: 31 runs outdated* (not after a
  save: the save says it); runs pending for over a day. Noted by the server every few seconds, also what ended while it was
  stopped, at its start (*(ended 03:12)*); with the command line beside it each is written once), newest first, each Run
  under the version it ran with; a study's version says what ran with it (*2 batches · 64 runs*). The toggles *Changes ·
  Actions · Outcomes* on top choose what is shown (all on, kept in the browser; only *Changes*: the versions alone). A machine's or code's History has the actions of the
  studies on it too, said whose (*study 2: Run… → #82*). A click on one shows its detail (counts, what was deleted,
  its runs and builds); its link goes to its batch (the study's Runs of that Try or Run), build, run or version, to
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
  is there (codes and variants renamed, removed or not on it any more, study builds, snapshots), its paths,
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

## Studies

A study runs a program many times, once per *point*, and collects what the runs print: a strong or
weak scaling, a parameter scan, a comparison of variants or machines.

How one goes: **+ New** and its *Settings* (what runs where, what varies, the job script, the files to copy back);
**Verify** (does the job script find its programs and libraries there); **Try…** one run or a few; *Post-process*
(take the values from their output); change what is wrong and try again; **Run…** the rest; *Plot*. Change the study later
and *Run…* again: the runs that are still as they would run now count, the others stay, marked outdated. Every run is kept
until you delete it (*Try and Run*, below).

It is made and changed on the page (*Runs* → *+ New*, then *Settings*); shipyard keeps it as a directory of its
own (the files the form writes, later the outputs and results), under the directory chosen the first time
(`studies = ["~/studies/*/study.toml"]` in the configuration), numbered: `~/studies/3/`. The number
is its id (the directory, its runs, its paths on the machines, `shipyard study submit 3`, the
page's address) and never changes; its *name* is only what is shown (`title = "…"` in study.toml),
any text, changed whenever you like, runs or not. The study's page and *What runs where* show its
directory, with *Copy* (to the clipboard). Paths, on the page and in what the CLI prints, are escaped as Tab in
a shell types them (`runs/beverin\@gpu/n\=2/7`; one with a newline `$'…'`), shown and copied: pasted into a shell,
it is the file's (`shipyard study results` so in its first line; `shipyard study moved` takes one pasted inside quotes
too, and the filter of a run's *Files* a name pasted so). *Settings* is a form, or (*Form* | *TOML* | *History*, as a
machine's and a code's) its study.toml as text: comments stay, *Save* checks it as a whole first (nothing is
written if it is wrong; its id stays) and takes the values anew from the runs' files; a study.toml
that does not read as TOML opens there, to put it right. Older studies keep their directory's name as their id.
**Copy…** (in a study's header and beside its Settings' *Delete*; `shipyard study copy 2 [--id 4] [--title "…"] [--location DIR]`)
makes a new study of one's settings as saved and its pinned commits, nothing else: study.toml (its title *… (copy)*, its
comments kept) and the files it names (a file outside its directory: named, not copied); the commits pinned, so it builds
and measures the same code, with the builds there are. No runs, Tries, results, saved selections (a plot that takes one:
the current runs), nothing on the machines; its history starts anew, *copied from 2 (v14)*, a link to that version. The
dialog asks its title, id (the next free one) and location, and says what it copies; the copy's Settings open then. With
changes not saved it asks first: *Save first*, or *Copy saved v14* (the changes stay, and so does the page: the toast opens the copy).
The form is a row of numbered tabs
(*← / →* go through them in order; a dot marks a tab changed since the study was saved), with
examples:

1. **What runs where:** the code, its variants, the machines (or `M%E`) where they are built, and the
   commit: *pinned* (the one at the first submit) or *follow* the code. A pinned study whose clone has moved
   on since says so by its commit (*the clone has moved on: SHA*); *Run…* and *Build* then offer, per code
   and variant, to use the clone's newer commit (pinned anew: the runs of the older one are then outdated,
   kept; *Run…* fills them with the newer one, and Plot can set them side by side by `commit`). *Advanced:* the scheduler (Slurm or none; the launcher, `{launcher}`, is per machine), an
   array limit, Python hooks (skip or check points, extract more).

   **Several codes** (tick several under *codes*; `code = ["kronos", "quda"]` in study.toml): each code
   gets its own runs, as a value of the points (`{code}`, a column of the results, `code=kronos_…` in
   the run's directory); several variants (of one code or more) are a value `variant` the same way.
   Each code has its variants (`variant = { kronos = "benchmarking", quda = ["a", "b"] }`; a code
   left out: its `default`) and its own job script (`script = { kronos = "job.kronos.sbatch", quda =
   "job.quda.sbatch" }`, so two codes may ask for different `#SBATCH` options; one `script = "…"` is
   for all codes). `code = "…"` on a `[[patch]]`, `[[files]]`, `[[extract]]` or `[[derive]]` makes it
   that code's only (a value taken, or a derived column, under the same name of each code is one column when they are
   all in the same unit in the results (`show`, below): `unit = "MFlop/s"` of grid with `show = "GFlop/s"`, read
   in MFlop/s, `× 0.001`, is one column with kronos's in `GFlop/s`; in different units, one column of each,
   `Gflops_M [GFlop/s]` and `Gflops_M [MFlop/s]`, a run's in its code's, the others `-`); a patch must name
   its code. Each run builds and runs only its own code. On the form: the
   variants of each code under *variants*; *Job script* has a tab per code (*Copy from* another);
   a file of *Input* and a value taken (Post-process) have a *code* (every code by default);
   *Build* has the changes to the build of each code, a section each, and one list of patches (the source of the
   code chosen above its file list; each edit shows its code).

   **Run groups** (*Where*, under the codes and variants, once the study has two builds or more):
   the builds are each code with each of its variants, `CODE:VARIANT`; each has a run group (–, 1,
   2 …), and builds of the same run group share a run (one job, one job script that runs each), –
   runs alone. The line below counts them: `3 builds in 2 runs per point: [A:a1 + A:a2], [B:b1]`.
   In study.toml: `run_groups = [["kronos:default", "quda:default"]]`, or with a job script of its
   own per group, `run_groups = [{ builds = ["quda:a", "quda:b"], script = "job.group1.sbatch" }]`
   (a build is in one run group at most; one of `one_run = ["code"]`, of before, is all the builds
   in one). A run of a group is named after its builds (`run_group=quda-a+quda-b_…`). *Job script*
   has one job script for all of them (*one job script for all*, see below; the default while the study
   has one), or a tab per code with builds that run alone and one per group, *run group 1*, *run group 2* …
   (*Copy from* another of the same kind). A group's job script runs each of its builds:
   `{kronos.env}`, `{quda.env}` load each code's environment (its build's env.sh and run settings; each on a line of its own, before
   that code's first launch), `{kronos.prefix}`, `{quda.build}`, `{quda.src}` are each code's build
   (`{env}`, `{prefix}`, `{build}` alone: an error, which one's?). Each environment best goes in a
   subshell of its own, so the second does not mix with the first (the plan warns otherwise):
   ```bash
   #SBATCH --nodes=1
   set -e
   (
     {kronos.env}
     {launcher} {kronos.prefix}/bin/bench --size {n}
   )
   (
     {quda.env}
     {launcher} {quda.prefix}/bin/invert_test --dim {n}
   )
   ```
   Several builds of one code in a group (`quda:a` and `quda:b`): each by name, `{quda:a.env}`,
   `{quda:a.prefix}`, `{quda:a.build}`, `{quda:a.src}`, `{quda:a.variant}` (the same rules: each
   `{quda:a.env}` on a line of its own, before that build's launch, best in a subshell of its own):
   ```bash
   (
     {quda:a.env}
     {launcher} {quda:a.prefix}/bin/invert_test --dim {n} > out_a.txt
   )
   (
     {quda:b.env}
     {launcher} {quda:b.prefix}/bin/invert_test --dim {n} > out_b.txt
   )
   ```
   or, for many of them, a block written once per build of quda; it has no loop variable of its
   own: in each copy `{quda.env}`, `{quda.prefix}`, `{quda.build}`, `{quda.src}`, `{quda.variant}`
   are that build's (one or the other for a code, not both):
   ```bash
   # shipyard: for quda
   (
     {quda.env}
     {launcher} {quda.prefix}/bin/invert_test --dim {n} > out_{quda.variant}.txt
   )
   # shipyard: end
   ```
   is written as `# quda:a` ( … ), then `# quda:b` ( … ). A code with one build in the group needs no
   block (`{quda.env}`, `{quda.prefix}`), nor does a study of one code (`{env}`, `{prefix}`).

   **One job script for all runs** (*one job script for all*, or *a job script per code and run group*: a
   switch under the run groups and in the tab Job script, once the study has two kinds of runs; `script = "job.sbatch"`
   with run groups, or builds that run alone beside them): each code's lines in a block
   `# shipyard: for CODE` … `# shipyard: end`, written into the runs that have a build of the code
   and left out of the others. In a run group a copy per build (`{code}`, `{variant}`, `{CODE.env}`,
   `{CODE.prefix}` that build's, a comment `# CODE:VARIANT` before it); in the runs of a build alone
   written once, `{CODE.env}`, `{CODE.prefix}`, `{CODE.build}` its `{env}`, `{prefix}`, `{build}`.
   Lines outside the blocks go into every run; another code's `{CODE.env}` there is a problem of the
   study (its runs have no build of it). Grouping the builds differently, or adding a code that runs
   alone, then needs no change to the script:
   ```bash
   # shipyard: for kronos
   (
     {kronos.env}
     # shipyard: for L
     {launcher} {kronos.build}/benchmarks/WilsonDirac --nx {L} > kronos_{L}.out
     # shipyard: end
   )
   # shipyard: end
   # shipyard: for quda
   (
     {quda.env}
     # shipyard: for L
     {launcher} {quda.prefix}/bin/dslash_test --dim {L} {L} {L} {L} > quda_{L}.out
     # shipyard: end
   )
   # shipyard: end
   ```
   Unticked: a job script per code (its builds that run alone) and per run group, `script = { CODE = "…" }`
   and `run_groups = [{ builds = […], script = "…" }]`. Give each build its own output file; the
   placeholders on the right list each build's. Each build is a point of the run (a row of the
   results, `code` and `variant` its columns); a value taken with `code = …` comes from that code's
   lines (two builds writing to one stdout: patterns that tell them apart, or a file of each). The run
   waits for each of its builds and runs on the machines where all of them are built; the record
   `shipyard-run.txt` has each build's environment (the first in the job script begins it, the others add theirs). Not yet: flags or files of one code only.
2. **What varies between runs:**
   - *Strong scaling* (the same problem on more resources) or *weak scaling* (the problem grows with
     them): the scaled resource (`nodes`, `ntasks`, `gpus`, `threads`, any name; renaming it, or one
     of your values, renames what uses it: `{nodes}`, `{nodes_grid[0]}`, `$nodes` in the
     job script, files and output paths), how many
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
     with `--rx {ranks_grid[0]}` … in the job script. One may use `{nodes}` and `{ntasks}`.
   - The table of the points at the end of the tab: what varies, then, set apart under *derived*, what
     is worked out of it (the scaling's other size and `{nodes_grid}`, each computed value: its expression
     in the tip of its head); one not known before the run's job script says why (`{repeat}`, `{run_dir}`).
     Computed values that differ by machine (a run var of each): a row per machine, with it. A point
     with a problem: its values, and the problem. Above it a filter: words, each somewhere in a row
     (`cg 16x16`), and a value by its name, `NAME=a,b` (one of them), `!=`, `<`, `>`, `<=`, `>=`
     (`n>=2 n<=8`; `size` is `global_size`; grids part by part, against a number by their product);
     *only with a problem*; how many points it leaves. A head sorts by its column (again: down, a
     third time: as the study has them); numbers as numbers, grids part by part. More than 25 rows:
     pages, of 25, 50, 100 or all (kept in this browser). How you look at it is not the study's:
     nothing to save, kept while you edit the study.
   - Under each value (the scaling's, yours, each computed value) where it is used, as links: *used in: job script
     line 7 · Build: CMake arguments (kronos) · patch of solver.cpp*, each to its line or field (a change to the build:
     its block opened); at most three, *and 4 more* to its row in the Summary; *used via {C}* (a link to C's row);
     *not in job script 2* (of several); *not used*. One used in a change to the build has the badge *a build per
     value*; one in one run cannot be compiled in, and says so there instead (in a patch its `{NAME}` stays as it is).
   - Other values: a description (optional: what it is, shown with it), a name and its values
     (`SOLVER`: `cg, gmres`); every combination is a point. Whole numbers also as a range,
     `start:stop:step` or `start:stop` (step 1), the stop included: `L`: `4:16:4` is 4, 8, 12, 16,
     `16:4:-4` the same downwards, `1, 2, 8:32:8` is 1, 2, 8, 16, 24, 32 (the form shows what a range
     gives under it; `"4:16"` in quotes is a text). study.toml keeps it as written, `L = "4:16:4"`
     (in `[axes]` or `[zip]`; a list, `L = [4, 8]`, as before). Values *paired* in a group (*paired A*,
     *paired B* …) go through their values together (1st with 1st …), and the groups are crossed
     with each other and with the rest: `v1, v2` in A and `v3, v4` in B run each pair of v1, v2 with
     each pair of v3, v4. In `study.toml`: `[zip]` (one group) or `[zip.A]`, `[zip.B]`. The scaling's fields are rows of the same table: description, placeholder, values.
   - **In one run** (a box per value; `one_run = ["lattice"]` in study.toml; for paired values, their
     group): its values do not make runs of their own. Each run has all of them, and so is several
     points: `solver = cg, bicg` and `lattice = 4x4, 8x8, 16x16` in one run is 2 runs (per target and
     repeat) of 3 points each. The job script goes through them, either with a block that shipyard writes
     once per value, its placeholders that value's (also the computed values worked out of it):
     ```sh
     # shipyard: for lattice
     {launcher} {prefix}/bin/app --lattice {lattice} > out.{lattice}.txt
     # shipyard: end
     ```
     (blocks nest; `# shipyard: for a, b` goes through both; each copy starts with a comment naming its
     value; a block of a value not in one run is written once, with the run's value, so ticking or
     unticking *in one run* needs no change to the script), or with a loop of your own: outside a block `{lattice}` is all its values, separated by
     spaces (`for L in {lattice}; do …; done`). `{lattice[0]}` and arithmetic of it only where
     it has one value; the `#SBATCH` lines, *tasks per run* and the input files cannot use it (the job,
     its size and its files are the run's), nor can the changes to the build. A job script that goes through none of its values is a problem of the study
     (its runs are not submitted). Repeats are always runs of their own (each may land on other nodes).
     Each point is a row of the results, Post-process and Plot: its values are taken from the files of
     its run, the output paths filled with its values, so each needs its own (`out.{lattice}.txt` as an
     output file; the plan warns of a value taken from a file without it, e.g. stdout). Files kept whole
     that all the points share (stdout) are kept once per run. Post-process's file view shows one point
     (pick it as run `ID.N`, a point of run ID, or click its row): by default a point of the code of
     the value being written (a value of `kronos` reading `{point_dir}/bench_out/*.csv`: a kronos
     point's file). Elapsed time and node-hours are the run's
     (the plot warns of them over such a value). The table of runs has one row for them, with their number (*points*).
   - **How each value gets into the runs:** by its placeholder `{NAME}`, wherever you write it: at run time, with
     one build for every value, in the job script (`--solver {solver}`; an environment variable: `export
     SOLVER={solver}` after `{env}`) and the input files (`steps = {steps}`); at compile time, with a build per value,
     in the changes to the build (tab *Build*, below): a *CMake argument* (`-DPROBLEM_SIZE={size}`, added to the
     cmake call of the code's configure command, or where it has `{study_cmake_args}`), a *make argument*
     (`PROBLEM_SIZE={size}`, given to make by `MAKEFLAGS`, or where the build command has `{study_make_args}`), a
     *marker in a file of the code* (`@BLOCK@` in `include/config.h.in`, written to `include/config.h`; other files
     are changed in place), the lines a *patch* adds (tab Build: `{NAME}` or `{NAME[i]}`), a *script on the source*
     (shell or Python, run in the checkout before configuring, in the build's environment, each value it is given
     as `$NAME`, the first also `$VALUE`): written in the form, or a script of the code itself, its path in the
     repository (`tools/set_size.py`) and its arguments, as on a command line, with the values filled in
     (`--size {size} --verbose`: `--size 16 --verbose`). *How it is called* under it shows the call for each value.
     Shipyard looks for the script at the commit the study builds (a missing one keeps the runs from being
     submitted); a *branch, tag or commit of the code* (`BRANCH` = `main, feature-a, v1.2`, e.g. for a
     performance regression; *+ Compare branches* adds it, and the form lists the clone's branches and tags): each
     is a build of its own commit (the local branch, else `origin/…`), pinned when the study is first submitted
     (`commit = pin`) or as it is at each submit (`follow`); the results table has the commit of each run.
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
3. **Repeats:** how many times each point runs (`{repeat}`: 1, 2, …, the place a run goes in at), and the
   *warm-up repeats* (e.g. 1, when the first run tunes and writes what the others use): the first runs of each
   point run first, the others of the point start once those completed (Slurm: `--dependency=aftercorr`, so each
   point waits only for its own warm-up, also for one under way from an earlier Try or Run; one that fails
   cancels the runs waiting for it, *Run…* then submits both anew; the shell launcher runs them first). They are
   left out of `summary.csv` (still in `results.csv`, column `warmup`). Which of a point's runs are the warm-up:
   the first ones that count (*Try and Run*, below), so a Try can be it. The page marks them *warm-up*.
   Plot, Results and Post-process have two boxes, *warm-up runs* and *repeat runs* (the same for the
   three; by default repeat runs only): the runs they use, e.g. to plot the warm-up runs alone or
   together with the others (each point then combines them; the summary in Post-process too). Plot's
   *Save* keeps the choice with the plots (`show_repeats = "repeats" | "warmup" | "both"` in study.toml;
   repeats, the default, is not written); `summary.csv` and `results.csv` stay as they are.
   Each run has a directory of its own, named by its number. What runs
   pass on to each other (a tune cache) goes into `{shared_dir}`: by default the directory the runs
   of a point share on its machine, a new one for each build
   (`<root>/studies/NAME/shared/TARGET/b<build>/POINT`), e.g.
   `export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat` in the job script, with `warmup = 1` (the
   first run writes it, the others read it; without warm-up repeats the page warns; a point whose new build has
   a new one gets an extra warm-up run). `[shared]`
   `scope = "point" | "target" | "study"` (who shares it: the runs of a point, the points of a
   machine, the study's runs there) and `per_build = false` (one for every build). The job makes it
   (`$SHIPYARD_SHARED_DIR`, also in `shipyard.env.sh`); shipyard never empties it and does not copy it
   back. *On the machines…* (Repeats) lists them with their sizes, to delete old ones; so does *Run…*.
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
   codes it needs, while you go on editing; the study need not be saved. Submitting later uses
   these builds (a build is named by its compile-time values and its commit). Once the build of the
   run picked in the preview is done, *Job script* shows its programs by itself.
5. **Input:** input files the program reads, written into the run's directory, with
   the placeholders filled in (or exactly as written). The Summary warns of an input file nothing names (the job
   script, another input file).
6. **Job script:** the script of one run, with `#SBATCH` lines for what it needs (nodes, tasks, time,
   partition) and the commands, e.g. `{launcher} {prefix}/bin/app input.txt`. A new study starts with
   one that fits it, as does *Example* (and it follows the study while it is not edited): only the
   `{launcher} … PROGRAM` line is yours to fill in. With one code and no value in one run:
   ```bash
   {env}
   {launcher} {prefix}/bin/PROGRAM --var1 {var1} --var2 {var2} > out.txt
   ```
   otherwise (several codes, builds that share runs, values in one run) a block of each code and of
   each value, each point in its own directory, right however the runs are made:
   ```bash
   # shipyard: for kronos
   (
     {kronos.env}
     # shipyard: for var1
     # shipyard: for var2
     cd {point_dir}
     {launcher} {kronos.prefix}/bin/PROGRAM --var1 {var1} --var2 {var2} > out.txt
     # shipyard: end
     # shipyard: end
   )
   # shipyard: end
   ```
   (the output file then `{point_dir}/out.txt`). *Programs in the build*
   looks on the machine what the build of the run picked has in `{prefix}` (without an install
   step: `{build}`); a click writes `{prefix}/bin/app` into the script. It runs in the run's own
   directory. **`{env}`** loads its environment, on a line of its own before the first launch: the
   build's `env.sh` (of its snapshot), the run settings of machine, environment, code and study
   (Configuration → *Runs*, the profiler's
   setup lines), a stop if a variable they must set is not (`requires_run_env`), and a record of the
   environment as it then is (`shipyard-run.txt`). Nothing else loads it, so the run's `job.sh` is
   whole: `sbatch job.sh` (or `bash job.sh`) in its directory runs it as the job did. A script
   without `{env}`, with it in the `#SBATCH` lines, not on a line of its own, or after a line that
   launches (`{launcher}`, a program of a build) is a problem of the study: its runs are not
   submitted until it is fixed. Indented (`( {env} … )`, a subshell), each of its lines is. The
   environment's name (`MACHINE%ENV`) is `{env_name}` in the job script (`{env}` in the
   configuration's texts). The configuration's sbatch options come first: the script's win.
   Shipyard sets `--array`, `--job-name` and `--output` itself; its exit code is the run's.
   *Tasks per run* (`tasks = "{gpus}"`, a number or arithmetic with the values: `{nodes} * 4`,
   `min({n}, prod({grid}))`): the number of tasks (MPI ranks) of a run, `{ntasks}`, the same on every
   machine, e.g. in a launch command
   `mpirun -n {ntasks}` on one and `srun` on another; with Slurm shipyard asks for `--ntasks` unless the
   script does (if the script's `#SBATCH` lines give another number, that is an error). A strong scaling
   over GPUs fills in `{gpus}` (one task per GPU). Empty: from the `#SBATCH` lines and, with Slurm, the sbatch
   options of the configuration (machine, environment, codes) that the script does not set, as Slurm counts them:
   `--ntasks`, `--nodes × --ntasks-per-node`, `--gpus` (or `--gpus-per-node × --nodes`) / `--gpus-per-task`,
   or one per node with `--nodes` alone (`--nodes=2` in the script, `--ntasks-per-node=4` in the environment:
   8). `--nodes` and `--time` of the configuration count too, for `{nodes}` and the node-hours. An option of the
   configuration that needs the number itself (`--ntasks-per-node={min(ntasks, 4)}` without *tasks per run*
   or `--ntasks`) does not count; the preview says so. `--gpus` with `--gpus-per-task` and no `--nodes`: one task per so many GPUs,
   `--ntasks-per-node` then only how many nodes those tasks need. When nothing gives it and the launch command, a rank wrapper, the
   script, a run env line, an input file or an sbatch option uses `{ntasks}`, the runs are not submitted (the preview says why) — never a guess.
   The `#SBATCH` lines can use `{ntasks}` and `{nodes}` too, when tasks per run, another line or an
   option of the configuration gives them: with `tasks = 8`, `#SBATCH --ntasks-per-node={min(ntasks, prod(node_ranks))}`. With a number of
   tasks and `--ntasks-per-node` but no `--nodes` (wherever they are set), `{nodes}` is the nodes those tasks need; *tasks per run*
   wins over the configuration's `--ntasks` and `--ntasks-per-node` (a maximum per node then).
   `{sbatch:NAME}` is the value of an sbatch option of the configuration (machine, environment, codes; the more
   specific wins), the `-` of its name as `_`: `{sbatch:ntasks_per_node}`, `{sbatch:cpus_per_task}` (also of `-c 8`),
   `{sbatch:account}`. It goes wherever the run's placeholders do, in arithmetic too, also in the script's own
   `#SBATCH` lines (`#SBATCH --ntasks-per-node={min(ntasks, sbatch:ntasks_per_node)}`), tasks per run and computed
   values. It is always what the configuration sets, also when the script gives the option another value; an option
   the run's machine does not set, or one without a value (`--exclusive`), is an error.
   What differs between machines (an account, a partition, modules, the launch command: `mpirun -n
   {ntasks}` on a machine without Slurm) goes in the configuration, the machine's or its environment's run
   settings (Configuration → *Runs*), or in the script by `{machine}` (`case {machine} in …`), or in a
   job script of its own for some machines (below); a study's
   own `[on."MACHINE"]` tables are no longer read (a study.toml with one is an error saying so). With several machines, the
   Summary warns about `--account`, `--partition`, `--qos`, `--constraint`, `--reservation` in the
   job script (every machine gets them), and about a launcher chosen for the study that a machine is
   not configured for.
   Before submitting, shipyard looks on the machine whether what the script names in a build
   (`{prefix}/bin/app`, `{build}/…`, `{CODE.prefix}/…`, with the run's values) is in the build used:
   a program in a `bin/` an executable file, anything else there at all. A run whose script names
   one that is not fails before it is submitted, with what the directory has instead (a path
   with a shell variable, `$EXE`, is not checked); the other runs are submitted.
   *Profiling* (optional): NVIDIA Nsight Systems (`nsys`), Nsight Compute (`ncu`), AMD ROCprofiler
   (`rocprofv3`, ROCm 6.2 and later), the ROCm Systems Profiler (`rocprof-sys`, was Omnitrace) and Compute
   Profiler (`rocprof-compute`, was Omniperf), or another tool, and
   its *command*, the tool and its options (`perf record -o perf.data --`; choosing one of those fills
   in its usual one, to adjust; `[profile] command`, before `options`: still read). `{profile}` is the
   command in every run (empty without a profiler): `{launcher} {profile} {prefix}/bin/app --n {n}`; the form
   shows it as the job script has it (and the placeholders beside it). A report per MPI rank: `%p` in
   its name, the process's id (the default of `nsys` and `ncu`: `--output=profile.%p`; of `rocprofv3`:
   `-d rocprof/%h.%p`, a directory per host and process; `rocprof-sys` and `rocprof-compute` name theirs per
   rank themselves), with any launcher; `%q{SLURM_PROCID}` (the rank) only with `srun`. Warned of: a command
   that names `SLURM_PROCID` (only `srun` sets it) on a machine without Slurm, and runs of several tasks
   whose report has no part per rank in its name (the ranks would write one report, over each other).
   A profiler set profiles every run, as the job script says: a study that profiles and has repeats, or a plot
   of times (strong, weak, throughput, speedup, efficiency), has a note in the Summary and the plan's warnings: "every run
   is profiled: its times include the profiler's overhead" (times to measure: a study of their own, without a
   profiler). The results' `profiled` column says which runs had one, as each ran (runs of before in repeats 2, 3, …,
   when only repeat 1 was profiled: no; they stay as they are, and none of them misses the profiler's reports).
   `[profile] runs` (of before: `first`, `all`) is no longer used: a note, and the form leaves it out when the study
   is saved. Setup lines make the tool available (`module load nsight-systems`);
   *Check on the machines* looks for it on a login node of each machine, in the environment a run
   of the study has there before its launch (the build's `env.sh`, the run settings of machine,
   environment, codes and study, the setup lines), inside its uenv (`#SBATCH --uenv`, `--view`) if it
   runs in one. The
   reports (`*.nsys-rep`, `*.ncu-rep`; the AMD tools' directories: `rocprof/`, `rocprof-sys/`, `workloads/`) are copied back with the outputs.
   *Job script for other machines* (with several machines): another job script, for the machines ticked
   above it, each its own script, *tasks per run* and *Profiling* (e.g. `nsys` on the NVIDIA machines,
   `rocprofv3` on the AMD one); the first job script is that of the machines no other has (ticking a machine
   in one takes it from the one that had it; *Remove*: its machines run the first again). With several, each opens and
   closes by its caret (or its title): all closed at first, a new one open; the only one always open. In study.toml:
   ```toml
   script = "job.sh"            # the machines no [[job]] names

   [[job]]
   machines = ["beverin%rocm"]  # as in targets
   script = "job.beverin.sh"    # a file of the study (the form names a new one job.MACHINE.sh)
   tasks = "{gpus}"             # optional: else the study's

   [job.profile]                # optional: as [profile], for these machines only
   tool = "rocprofv3"
   ```
   A machine in two `[[job]]`, or not among the targets, is an error. The preview, Try, submitting,
   *Check on the machines* and the results' `profiled` column each take the job script of the run's
   machine; a run is outdated only when its own job script changes.
   **`shipyard_capture`** (optional; a script that does not use it runs as written): a command's stdout
   and/or stderr into a file, each line marked as one or the other and, if asked, timed:
   ```bash
   shipyard_capture -f FILE [-o | -e | -b] [-a] [-t] [-u] -- COMMAND [ARGS…]
   shipyard_capture -f {point_dir}/binary1.log -t -- {launcher} {prefix}/bin/binary1 --n {n}
   ```
   `-f`/`--file` (required): the file, relative to where the script is (or `{point_dir}/…`); `-o`/`--out`,
   `-e`/`--err`, `-b`/`--both` (the default): which streams; `-a`/`--append`: as `>>`; `-t`/`--timestamp`:
   each line begins with its time, in seconds since the job script started; `-u`/`--unbuffered`: asks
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
   into the run's `job.sh` below the `#SBATCH` lines when the script calls it (it does not count for
   whether a run is outdated); a small perl program (`IO::Select`, `Time::HiRes`, in any perl 5.8 or
   newer) writes the file. Without perl on the node it is a plain redirect (`> FILE 2>&1`, `>>` with
   `-a`): no marks, no times. Each call is recorded in the run's `shipyard.capture` (copied back, one of
   the run's files: its start and end in seconds, exit code, file and flags), and the run view shows a
   capture file with its streams (stderr red), its times under the timestamps box and the call above
   it (flags, exit code, how long). It is an ordinary file otherwise: an output (Output), read by
   Post-process with a regex like any other (`^([0-9.]+) out\| solve done` for a time; a derived column
   for the time between two lines). A call without `-f`, with an unknown option, two of `-o -e -b` or
   no `--` before the command is a problem of the study, as is a function of that name of its own.
7. **Preview and test:** any run's job script and files with the values filled in, the node-hours,
   and *Test with Slurm*: `sbatch --test-only` on the machine (whether Slurm accepts it and when it
   would start; nothing runs). *Job script* is the one view of what is submitted, for the run picked,
   on each of the study's machines (switch above it), and how it comes about, like a build's
   *Commands*: shipyard's own `#SBATCH` lines, then the options of the machine, its environment, the
   codes, the job script and the study's own on the machine, each in the colour of where it comes
   from (hover: how; *replaces* what an earlier one set); the run's directory; then the run's own
   script with its placeholders (click one: its value and where it comes from); with *placeholders
   filled in*, its `{env}` is the build's `env.sh` and the run environment line by line. Below: the layers in their order, each option's history, the
   placeholders, and the files exactly as written on the machine (the array's script, the run's task
   file, its `job.sh`). Copying the script leaves out the badges and notes. *Changes to the source* (a
   patch, a marker or a script on the source; also *Preview the change* beside one) tries them for the run
   picked on a throwaway copy of the code at the commit its build uses (a shared clone, in a
   temporary directory: the code's clone is not changed), here, not on the machine, and without the
   build's environment: a marker's file before and after, a script's output and its `git diff`.
8. **Output:** the files each run writes that you want (they don't exist yet): a name, what
   is in it, and its path relative to the run's own directory (where its job script runs, one per
   run: `<root>/studies/NAME/runs/MACHINE/POINT/ID`, ID its number): `out/timings.json`, with wildcards
   as bash has them (`bench_out/*.csv`: `*` and `?` within a directory; `**/*.csv`: in any
   directory; `*`: every file the run writes), a directory (`bench_out`: all of it) and the run's
   values (`out_{N}.json`). **`{point_dir}`**, the point's own directory: in a run of several points
   (values *in one run*, a run group) a directory of each point in the run's, named after the point
   (`code=kronos_L=8`), made before the job script runs; in a run of one point the run's own directory.
   The job script writes `> {point_dir}/WilsonDirac.out` (inside the `# shipyard: for` blocks that
   make the copy a point's: there `{point_dir}` is that point's; outside them it is all of them,
   separated by spaces), or `cd {point_dir}` in the block for a program that writes into its current
   directory; the output's path is `{point_dir}/WilsonDirac.out`, and each point reads its own. So
   the paths, and Post-process, stay the same however the runs are made: values in one run or not,
   builds grouped or alone. A file kept in `results/` lands in the point's folder there. Shipyard's own files (`job.sh`, `shipyard.*`) and hidden ones are not
   taken. Under each path the page shows what it matches in a run (the last finished, or the one
   picked: its files copied back, or *look on the machine*: its directory there, also of a running
   run), and marks files of 100 MB or more
   (copied back after every run). In Post-process, a value is read from stdout, stderr, an output file
   whose path names one file per run (`run.log`, `out_{N}.json`), or one of the files a path with
   wildcards (or a directory) captured in the finished runs, listed by the output's name and the
   file's (`bench: bench_out/schur_4.csv`); or any path in the run's directory typed into the field,
   with wildcards and the run's values (`bench_out/*.csv`, `out_{N}/*.json`): then a second select says which of the files it matches, in order of their names,
   the value is read from: the first, the last, the n-th (from 0) or all (`files = "first"`,
   `"last"`, `2` or `"all"` in study.toml; *if several* then picks among the values of those
   files). A run with fewer files has the problem *matches 2 files, so there is no number 2*, and
   the file shown below says which files a value reads when it is not one of them. A file a value reads is
   copied back even when no output captures it (no longer made an output of its own: the Output tab
   names it, with the values reading it; it is not in `results/`). **Written elsewhere** (a path that
   begins with `/`, `~/` or a shell variable: `$SCRATCH/out_{N}.json`, wildcards and a directory too): when the
   job script ends, however it ends, shipyard copies what the run wrote there into the run's directory, by the
   file's name (`out_4.json`; a run of several points: into each point's `{point_dir}`), from where it is
   copied back as any other; its exit code stays, and a `trap … EXIT` of the script's own runs after the
   copy. The path is as the job script has it at its end (its shell variables; `{repeat}` too). Not taken: a file
   older than the run, one whose name another file of the run's directory has (said in the run's stderr); two
   outputs whose names may be the same are an error. The plan warns of runs that write the same file (the
   repeats of a point: `{repeat}` in the path and in the job script gives each its own) and of a job script
   that ends in `exec PROGRAM` (nothing runs after it). The copy is made by lines shipyard adds to the run's
   `job.sh` (`# shipyard: outputs` … `# shipyard: end`): what is copied back is not what runs, so adding, changing
   or removing such an output does not outdate a run. Each is copied back after the run, with `stdout`, `stderr` (always)
   and the profiler's reports; one added later, from the runs there are: *Fetch*, below. **Only if** a condition
   holds (*only if* under the file's row, `when = "code == kronos and nodes > 10"` in study.toml; empty: always;
   while it is typed, the names it can read below it, a click writes one; then *expected of 12 of 40 runs* of the
   plan, or what is wrong, at the field; a value renamed is renamed in it too): of a point where it is false
   the file is not copied back, not fetched, not missing, and a value taken from it is none without a problem;
   of a run of several points each point is asked. It has `and`, `or`, `not`, `( )`, `=` (the same as `==`),
   `!=`, `<`, `>`, `<=`, `>=` (`1 < nodes <= 16`), `in [1, 2]`, `not in (…)` and on each side the arithmetic
   of the placeholders (`prod(lattice) == 256`, `lattice[0] * 2 > 8`; `/` as usual), of the names: the
   study's values (and computed ones), `code`, `variant`, `branch`, `machine`, `target` (`daint%gpu`),
   `env`, `nodes`, `ntasks` (of the job; a run of before: of its sbatch options) and `repeat`; a value of
   the study of one of these names is that value. A code or machine by its id or title (one that is not
   there, renamed in the configuration: an error of the study's settings, not of its loading: its head says
   to put it right, with a link to the field, red there and in the Summary; Try and Run refuse until then,
   and nothing is worked out of the condition: expected of each run, never missing); a word that is no
   name is a text opposite a name (`code == kronos`, `code in [kronos, tmlqcd]`), in quotes where it has
   `-`, `/`, `:`, `%` or spaces (`env == "prgenv-gnu/25.07"`). Numbers compare as numbers, grids whole
   (`lattice == 8x8x8x8`), the rest as texts; `<` of a text or a grid is an error. A name a run has not
   (a run of before without its nodes): the file is expected there but never missing; a point where it
   cannot be worked out (a division by zero): expected, and the plan says so, as it says of a condition no
   run fits. It is read as the study is now: changed, it outdates nothing, a run it is now true of misses
   the file (*not asked for then*: Fetch), and a file copied back before stays (the run's files mark it
   *output, not expected*; what a path matches, below it, is of the newest run it is expected of: *not expected
   here* of the run picked). *In results/* (default: each): also in the results folder
   (`files/MACHINE/POINT/ID/…`, hard links where it can), its path a column of `results.csv`
   (`keep = [...]` in study.toml). The values are taken from these files afterwards, in the study's
   *Post-process* tab. The results folder (default `results`) is chosen here too. *▾* beside a path
   lists the files the job script (and the input files) write: each `shipyard_capture -f FILE` and
   each redirect (`> FILE`, `2> FILE`, `>> FILE`, `2>> FILE`, `&> FILE`; not `/dev/…`, a shell
   variable's or an absolute path), with its line, in the directory the script is in there as its `cd`
   lines have it: after `cd {point_dir}` a `> out.txt` is `{point_dir}/out.txt` (`cd out`, `cd ..`,
   `cd {run_dir}` too; a subshell's `( … )` its own), not after a `cd` to an absolute path or a
   variable's (not known).
9. **Summary:** the study as it will be saved (what runs where, how many runs, the `#SBATCH` lines
   and node-hours of a run, files, results), what is still missing or wrong, and the changes since
   it was saved (the scripts and files as line diffs); a click on a line goes to its tab. A warning
   lists the study's placeholders that nothing uses (its values, the scaling's: not in the job script,
   an input file, an output path, a build
   parameter, profiling or the hooks): runs that would differ only in their names. Each is listed;
   for `{nodes_grid}` or `{global_size}` (or `{nodes}`, `{local_size}`; `{size}` counts as `{global_size}`) a note says when the other of the
   pair is used (enough if the program needs only that). Another warning lists values like
   `1x2x3x4` of which only some parts are used (`{NAME[1]}`), never the whole value nor all parts.
   *Where each value is used* lists, for each of the study's values (its own and
   the scaling's), every place that uses it: the lines of the job
   script and input files, output paths, profiling, the changes to the build and hooks (each a link to
   its line or field), or that it is not used. A value in a computed value is *used via {C}* (a link to C's row;
   A → B → C: A via B, B via C), beside its own places: used if C is. If C is not used, neither is
   it (*via {C}, which is not used*, and in the warning).
   With several job scripts (of some machines, of each code or run group) a value of two or more
   values that one of them does not use, nor anything else its runs get (an input file, an
   output written elsewhere, a patch, the hooks, the run settings of its machines), is said of that
   one: *{P} is not used in the job script for daint: its runs with P = 1, 2, 4 are all the same*, a
   link to it, here, in its row and in the tab *Job script*. One used in none: once, as above.
   `shipyard study plan` and the study's Runs say it too.

**Problems and warnings** (in the study's Runs, Builds, Preview, or when it is saved or does not load) end with a
link to where they are: *→ job script, line 7*, *→ env lines on daint*, *→ output file out*, *→ computed value vol*,
*→ shared directory*, *→ warm-up repeats*; an unknown `{placeholder}`: the field that has it. It opens Settings at
that field, the line or the placeholder selected (from the TOML: the form); a value read from the same file by each
point of a run: *→ value t (Post-process)*, that value opened. One in the configuration (a machine's or code's run
settings) says so.

**Placeholders**, listed beside every tab with the tab that defines each and the values of the
previewed run (click one to insert it; each tab says which it defines and which it can use): the scaling's and your values, `{nodes}` and `{ntasks}` (from the `#SBATCH` lines, the configuration's sbatch options and tasks per run, unless a value
of yours has the name), `{launcher}`, the run's `{study}`, `{target}`, `{repeat}`, `{point}`,
`{run_dir}`, `{point_dir}` (the point's own directory: Output), the build's `{prefix}`, `{src}`, …, the machine's `{machine}`, `{root}`, flags and sbatch options (`{sbatch:NAME}`), the build vars and the
run vars (each with where it is set). `{NAME[0]}` is the first part of
a value like `64x64x32`, `{a[0] * b[0]}` arithmetic of them, `{{NAME}}` writes `{NAME}` itself, `${VAR}` is the shell's.

- **Submitting** (`shipyard study submit`, *Run…* on the page) requests the builds each
  point needs (with the codes they need), and, once a build is done, freezes it into a snapshot
  (`<root>/snapshots/b<id>`, with an `env.sh` pointing at its dependencies' snapshots) so that later
  builds don't change what queued jobs run. Each is made in a directory of its own and moved in whole (one
  submission at a time makes a build's snapshot, the others wait for it), and a snapshot that lacks a program
  the build itself has (one cut short) is made again before the runs go in. A run cancelled while it is
  being submitted (or tried anew) stays so: that submission goes on without it (its array task, if it
  went in already, cancelled). While *submitting*, a run shows what the submission does and for how long:
  connecting, the snapshot of its build (copying the install, or the whole build directory of a build without
  an install step: on a parallel file system the step that takes long; waiting for one another submission
  makes; there already), checking the programs, writing the job scripts, submitting (`sbatch`). Then one Slurm array per target, build and set of
  `#SBATCH` options (an array limit throttles it), each task in
  `<root>/studies/NAME/runs/TARGET/POINT/ID` with its `job.sh` and files (`$SLURM_ARRAY_TASK_ID`
  picks the task) and a `shipyard.env.sh`: the environment the job had before its launch (the
  snapshot's `env.sh`, then the run environment), to `source` by hand on the machine, on a login
  node or in an allocation of your own (it runs nothing; a uenv the job ran in, `#SBATCH --uenv`, is
  named in it: start it first). The run's panel on the page shows the line to source, with *Copy*. A run
  *waiting* for its builds says for which (in its cell and its panel): each build of it, linked to Builds,
  how far it is (building 45% · ~7m left; queued, after the build of a code it needs; built: it goes in
  next). A submission goes in once: cut off (shipyard stopped, ssh broke), its job is looked for on the
  machine first, and only if it is not there its runs are submitted anew. A directory there already
  that is another shipyard's is never written into: the run fails and says so. `--repin` takes the clone's commit
  as it is now (all the study's pins; the runs of the older ones are then outdated).
- **Verify** (the study's tab between *Builds* and *Post-process*; `shipyard study verify NAME [--on M]`,
  `--show` only shows it): each machine's job script, once what it runs is built, checked on the machine without
  running it. On a login node, in the run's uenv (`#SBATCH --uenv`, `--view`): the build's env.sh and the run
  environment are loaded, the variables of `requires_run_env` checked, and every program of a line with `{launcher}`
  found and `ldd` run on it: a library *not found* (or a `version … not found`) fails it, of a script its
  interpreter. The programs are those of the job script as its runs get it: of every point (also in a `# shipyard:
  for` block), lines continued with `\` as one; after the launcher's options the program,
  what it goes through (`env`, `bash -c '…; exec "$@"' --`, `numactl`, `nsys profile …`, a wrapper script; `a : b` of
  `srun` both) and the words that are the path of an executable file there (another, an input, is an argument, no error).
  The script's own variables and functions are followed, each value one may have (`if`, `&&`).
  Also of a line that begins with `{prefix}/…`, `{CODE.prefix}/…`, `{build}/…`. Nothing of the job script is run. Libraries
  often only on compute nodes (`libcuda`, `libnvidia-*`, `libcxi`, `libpmi`) are noted, not failed. Also the
  launcher (the first word of `{launcher}`: `srun`, `mpirun` …) must be found there, and Slurm is asked whether
  it accepts the job array (`sbatch --test-only` of the array's script, outside the uenv; nothing is submitted;
  the shell launcher: not asked). Each build's environment is compared with the one it was built with
  (`shipyard check`): a change is a warning (⚠). The state is a badge (checking …, verified, failed, outdated,
  not verified, disconnected: the machine not connected); clicking it shows all of the check. A program
  given by a path relative to the run directory is not checked (said so, in the table too); a `{launcher}` with no program to
  be found (`{launcher} $(which x)`) is said with its line, and never verified. What was verified is remembered per
  machine, code and build, until what the job script launches, the environment, the uenv, the `#SBATCH` options, the
  launcher or the build changes (*outdated*). Below a check, *In a shell there* (open if it failed; `study verify` prints it for
  those that fail, `--commands` for all) says how to do it by hand, numbered, each with its *Copy* and *Copy all*: `ssh`,
  the uenv, `source` of its `env.sh` (the build's env.sh and the run environment, as the job loads them; a run group: one
  per build), `command -v` of the launcher, `ldd` of each program (those that failed first), `sbatch --test-only` of its
  `job.sh`, and on a compute node `salloc` with the job's options, then the program as the job launches it. Verify leaves
  these two files on the machine, `<root>/studies/NAME/verify/MACHINE@ENV/CODE.VARIANT/`, written over by each check;
  gone (a scratch emptied): Verify writes them anew. A check of before has none: Verify again. **Run…**, **Try…** and *Run again* ask first while a machine they run
  on is not verified: *Verify first* (the tab, verifying), *Run anyway* or *Cancel*;
  `study submit` and `study try` print a notice (and go on).
- **Try and Run** submit the same runs; only what goes in differs. A study has one pool of runs, and shipyard
  never overwrites nor deletes one by itself: each is a new one, in a directory of its own named by its number
  (`runs/MACHINE/POINT/ID`, here and on the machine), and stays as it ran until you delete it.
  - **Try…** (`shipyard study try NAME --point P --on M`): one run of each of the points on the machines you
    choose, to see that the study runs and its values come back before it runs as a whole (e.g. overnight).
    Change the study and try again as often as needed: the tries before stay, to compare. *Values* narrow it
    (`--values NAME=V,V`): the points of the values ticked only (paired values are ticked together, a box each
    pair; a value paired with others takes them along); of values in one run, and of a run group's
    builds, a run has only those ticked (the `# shipyard: for CODE` blocks of the others are not written; a code whose
    placeholders the job script uses outside its block cannot be left out: said).
  - **Run…** (`shipyard study submit NAME`) adds what is missing: each point on each machine up to the study's
    repeats of runs that count, tries too, the warm-up ones first. So after adding a value (`4` to
    `value = 1, 2, 3`), a code, a variant or a machine it runs only what is new; of a run of several points ("in one run",
    run groups) only the points short of runs. Or *N more of each* after W warm-up runs (`--again [--runs N]
    [--warmup N]`). It shows the points and machines with how many runs of each count (`2/3`; of a run of several
    points: hover) and how many go in, the node-hours, the builds still to make, how each machine went, the
    commits to pin anew, and the shared data still there, to delete or to run with.
  - *Try again* / *Run again* in a run's view: one new run of its point, with the study as it is now.

  Each click (or command) is one **Try** or **Run** with a number, `#12`. *Show* above the table of runs has them
  in a line each (which values, where, how its runs are now, when), and shows the runs of one only, with a
  note of yours (*after the OpenMP fix*) and whether they count. `shipyard study batches NAME` lists them
  (`--note N TEXT`, `--dont-count N`, `--count N`, `--delete N`).
- **Which runs count:** those under way, and those completed that are as they would run now (*current*), unless you say
  *Don't count* (one run: in its view or unticked in Post-process, `shipyard study dont-count NAME RUN…`; a whole Try or
  Run: *counts* beside its note). A run of a Try or Run that does not count can count by itself: *Count* in its view
  (ticked in Post-process, `shipyard study count NAME RUN…`); its Try or Run stays unticked, *(1 of its runs counts)*
  beside it. The Try or Run ticked again, that is forgotten: unticked once more, none of its runs counts.
  Those are the repeats of their point: what *Run…* counts and the results have. They are named `r1`, `r2` …, the oldest
  first (the first *warm-up repeats* of them its warm-up); any other run is `#ID`. The names move when an
  older one stops counting; the number stays, and so does the `{repeat}` a run was submitted with.
  The table (tab *Runs*) has a row per point and a column per machine: the run there that counts (the newest, a warm-up
  one only where no other counts; none counts: the newest, with what it is), how many count of the study's, and *n others*
  (newer ones that failed said in red), which opens all of them, the one shown first, each with why it is not.
  Under the study's buttons, how each machine went by that run of each point: *✓ ok* (completed as the study is now, values found), *no values*, *outdated*, *failed*, *under way*, *not run*.
  `shipyard study status NAME` says the same (`--batch N`, `--all`).
- **What a run is now** is worked out against the study as it is now, whenever either changes:

  | | a completed run | what to do |
  |---|---|---|
  | (nothing said) | is as it would run now | |
  | **outdated** | what runs changed since: the job script, an input file, the run environment, an sbatch option, its build | *Run…* runs it anew, or *Accept as current…* |
  | **files missing** | the study copies back a file the run has not here | *Fetch*; it counts all the same |
  | **accepted** | outdated, but you said this change does not matter | *Undo* |
  | **no longer in the study** | its point, machine or run group is gone | it stays, below the table; *Give them a value…* |

  What is copied back, what is read from it, post-processing and plots never make a run outdated.
  Click an *outdated* badge for what changed, of
  each reason: the job script and its files, the run environment and the sbatch options as the run had them
  against now (a diff; shipyard keeps them as submitted; of a run from before that, the files as written into
  its directory on the machine, else the study's files of the version it was made from); built anew: the
  environment of each build (modules, compilers, paths: − then, + now; a build on another login node with the
  same environment is not new); the changes to the build (patches, CMake and make settings) or its commit, with
  the commits between; pinned anew: the commits between. A study's job script or patch changed by hand (not through
  the page) is read anew.
- **Accept as current…** (an outdated run's, those of a Try or Run, or of the points chosen; `shipyard study accept NAME
  --run ID | --batch N`): for a change that does not matter (a comment, an `echo`). It shows what changed, the runs with
  the same change together; once accepted they count, and say *accepted*. Another change makes them outdated again. *Undo*
  (`--undo`) takes it back. Not for runs that did not complete (failed, cancelled …): they do not count either way.
- **A file forgotten?** Add it under *Output*: the runs that completed say *files missing* and why (not asked for when it
  ran, not written …), and **Fetch** (a run's, its badge *N files missing*, a Try's or Run's, of the points chosen; `shipyard study fetch NAME [--batch N]
  [--run ID] [--point P] [--on M]`) copies it from their directories on the machines and takes their values
  anew. It first shows what each run misses, then, looked at on each machine (side by side; one not connected is said,
  with *Connect*), whether it is there, the files it would copy (size, time) and what is in the run's directory there;
  its button: *Fetch 12 files (34 MB) of 5 runs* (`--look`: the same, nothing copied). Looking changes nothing.
  Nothing runs again and nothing here is replaced: a file of that name made here stays, said. One written elsewhere
  (`$SCRATCH/…`) is taken only if it was written while that run ran. *directory gone*: it was deleted there. Only by hand:
  shipyard does not fetch by itself.
- **A value added** (*What varies*) that the runs there are did not have: the form asks below it: *The 4 runs there are had:*
  (`Q = 1`). They are then the runs of the points with `Q = 1`, current if they would run the same now, and only the new
  values are to run. Left empty (or added in the TOML) they are *no longer in the study*, until *Give them a value…* there, or
  `shipyard study assume NAME Q=1` (`--run`, `--batch`). Kept in shipyard's database with each run; its own files and values stay
  as they ran.
- **Runs no longer in the study**, below the table, each with why: of a point, a machine or a run group it does not have now
  (`L = 6` no longer one of the values of `L`; a machine no longer a target). Not in results.csv; *Data* can take them. A
  click shows them as any run; they cannot be run again.
- **Selecting the data** (*Data* above Results, Post-process and Plot, one choice for the three; kept while the page is
  open, in its address): *Current*, the runs that count (the default: what `results/` has); *Latest per point*, the
  newest completed run of each, of any version; *Tries and Runs…*; *Versions…* of the study; *All*; and *+ Filter…* by a column
  of the results or a value of the study. *Save as…* keeps one under a name. With *Current*, beside it how many data
  points are outdated (a point on a machine, each of a run of several, with completed runs none of which is as it would
  run now; one with a run that counts is not), *Show* takes *Latest per point*; an empty tab says them, also those whose
  runs do not count and those no longer in the study, and `shipyard study results NAME` on stderr. So the runs of before a change and
  after it are side by side in Plot: *All*, with `version` or `batch` as the series. As text, for `shipyard study results NAME --data SPEC`
  (`--summary`) and the `data = "…"` of a `[[plot]]`:
  ```
  latest
  batches:12,14
  versions:3-5,7 where machine=daint state=completed|failed
  all where current="files missing" L=8|16
  before the OpenMP fix              # (the name of a saved one)
  ```
  Saved ones are in shipyard's database, not in study.toml (`shipyard study select NAME [--save NAME SPEC] [--delete NAME]`);
  a plot that names one not there draws the current runs and says so.
- **A run's view** (click it; under the Runs tab, there again on going back to it): its Try or Run, the
  version of the study it ran with, whether it counts and why not, what it misses, when it was queued, submitted … copied back
  (its caret opens its **history**, for every run you open until closed: each state it went through, with its time, the first on top: asked for by you
  (its Try or Run), waiting for its build, the build done, submitting, pending (its job), running (its nodes), how it ended (and why),
  copied back, fetched, accepted, to count or not …; as shipyard saw it, in that order: the time Slurm says, and when shipyard saw it
  where that was over a minute later. The database writes it, whoever changes the run (also the CLI, and a shipyard of before on
  the same database); of a run of before only its times kept are known, and said so. `shipyard study history NAME POINT|ID`);
  *Cancel*, *Try again* (*Run again*), *Fetch*, *Accept as current…*, *Don't count*, *Delete…*. It has tabs for
  stdout, stderr, the files opened (a failed run whose reason is in a file of
  it: that file, opened at first) and **Files** (a tab as the others): a browser of the run's files, one directory at a time (its directories
  first, each with how many entries; each file with its size and when it was modified (its title, and the head of a file
  opened: also when it was changed and created; of a file copied back those of the original there, as Linux sets only
  the modification time, which a copy keeps to the nanosecond; *–*: its file system keeps none), marked as the tabs
  are: *output* (an output file of the study), *shared* (of its shared directory); a path to go back
  up, and the directory's full path with *Copy* (copied back: here, on this computer); a filter of the names, *below too*: the names below it, the first 500), *copied back* (the files
  here; a finished run's default; what shipyard did not copy back marked *made here* (a script of yours
  wrote it there after the run; a directory: nothing in it copied back) and a file copied back but changed since
  *changed here*: shipyard keeps the size and time of each file it copies back; of runs copied back before it
  did, a file is *made here* when it was last written here, as its change time says), *on the machine* (its directory there: all it wrote, those not
  copied back marked *machine only*; a running run's default, listed anew while it runs) or its *shared
  directory* (read from the machine, as it is now). A file opened is a tab of its own (✕ closes it):
  a text file its end (20 kB; *the start*, *more*), another what it is (as `file` says); a file copied
  back can be downloaded (*Download*). The tabs stdout and stderr are that file opened (copied back,
  or on the machine while it is not), with all of it: its size, *the start*, *more*, *Download*;
  opening one in Files goes to its tab.
- **Deleting** is always by hand: **Delete…** of the study (or of the points and the machine chosen), of a Try or Run, or of one run lists
  the runs by Try or Run, the largest first, with what each takes here and on its machine. Nothing is ticked (of one run: it is); a click ticks the
  outdated ones, those older than N days, failed, not to count …; those under way cannot be. A run goes with its
  files copied back and its row in the results; its directory on the machine only if ticked too. `shipyard study reset NAME ID`
  (one run) and `study batches NAME --delete N` (a Try or Run) delete both. The shared directories stay (*Run…* and *Repeats*
  list them).
- **From before** (real runs, the trial and kept trials, each a place of its own): the first shipyard that opens such
  a database puts them into the one pool, once (no other may have it open then: it says so): the real runs as Runs,
  the trials as Tries that do not count (*counts* above the table changes that). Nothing is lost: the database as it
  was stays beside it (`~/.shipyard/shipyard.sqlite.before-one-pool`), and the files here move from `runs/…/r1`,
  `trial/runs/…/r1` and `trial/kept/K/runs/…/r1` to `runs/MACHINE/POINT/ID` (a further copy of the same files goes;
  one that differs, or a file that cannot move, stays where it was). A path of then in a note or a script of yours:
  `shipyard study moved PATH` says where it is now, and which other runs were there before it (links to a run,
  `#/run/ID`, find it by themselves). On the machines nothing moved. What else is in `trial/` (its results, and
  `<root>/studies/NAME/trial/shared` on the machines) is no longer used, and yours to delete.
- **Following:** `squeue`/`sacct` per machine, every 20 s while something runs and 90 s while
  pending (pending reason and expected start shown); node-hours from the elapsed time and nodes.
  Each machine is followed by itself, its runs' files copied back beside that, a run after the other: one
  that does not answer holds up its own only (its builds and runs stay as last known; its dot says why).
  `serve` does it, else `shipyard study submit -d` keeps a process at it until all runs are final.
  `shipyard study cancel` (scancel), `study log [-f]` (stdout and stderr), `study history` (each state of a run).
  **Job steps:** once a run ended, one `sacct` per machine for all that ended together asks Slurm of their steps (each `srun`;
  steps it still says are running are asked again at the next polls, three times at most); with the calls of `shipyard_capture`
  (`shipyard.capture`: also for `mpirun`, and runs of before, from their files here: no machine asked) each is put to its line
  of the job script. A run some of whose steps failed says how many, yellow: *15 of 93 steps failed* (a completed one counts
  all the same; a failed run too, not for its only step), the first five in its title; `study status` too. Some of them, not
  all: its state says *partially completed*, half red, half green; what it is as Slurm says it (completed, failed …, its exit)
  in its title, and a click on it in its view opens its failed steps; it counts as that (`study status`: *partially completed
  (completed · 15 of 93 steps failed)*). A step cancelled counts as failed (an abort is CANCELLED 0:6), not in a run that was
  cancelled; one that did not end in a run that completed not (a monitor in the background ends with the job). `GET /api/run/ID/steps`.
  A run running says at which step it is: *running 41m · step 12 of 93* (in its cell, its head, `study status`), *step 12 of
  about 20* where an `srun` is in a loop or an if (how many run is not known before); its title the step's program or file.
  The number of launches is counted when it is submitted (the runs submitted before: at their first poll); the step is asked
  in the poll's own call (`squeue -s` of the jobs with a run running: no further connection). Without Slurm steps (`mpirun`, the
  shell launcher), or one step in all: none said.
  **Errors:** a failed run's view shows all its error messages, read from its files here (stderr, stdout, the files of its
  failed steps, then the others it wrote; of each its first 256 kB and last 2 MB): each once (the same but for numbers, nodes,
  tasks, addresses and points: where else it was, behind its caret), under each failed step those of its file, the program's own
  first and srun's last, then the others. A line with WARNING is none (unless it says ERROR or FATAL too). Each has a link to its
  line: the file's tab, loaded around it (*around line 214 shown*; *the start*, *the end*), the line marked. A message of more than
  two lines or 240 characters is folded (its caret). A run that completed with failed steps: the same, yellow, behind its badge.
  Its files not here: it says so (Fetch). *Ask Slurm for its steps*: a Slurm job whose steps were not asked (a run of before, or
  Slurm could not tell when it ended), asked now. The reason in one line (the table, `study status`) is the first error of its
  first failed step (runs that fail from now on; those of before keep theirs). `shipyard study errors NAME POINT|ID`.
  `GET /api/run/ID/errors`, `POST /api/run/ID/steps`, `GET /api/run/ID/file?at=BYTE`.
- **Results:** a finished run's directory is copied back to `<study>/runs/…` (stdout, stderr, the
  output files; meanwhile the run says so, *completed · copying back*, its files shown as they are on
  the machine; a copy cut short, shipyard stopped, is done again), the values are extracted there, and the results folder (`<study>/results/`, or the
  folder chosen) gets them: `results.csv` has a row per finished run: target, point values, repeat,
  state, build, commit, parameters, environment fingerprint, job, nodes, elapsed, node-hours and
  metrics, then which run it is: `run` (its number), `batch` (its Try or Run), `submitted_as` (`try`, `run`),
  `version` (the study's it ran with), `at`, `current` (`yes`, `accepted`, `files missing`); a value of the study
  with one of these names takes its place. Its rows: the runs that count (above), the warm-up ones too
  (rewritten only when it changes); `files/MACHINE/POINT/ID/…` has the files kept whole
  (hard links to the copied-back ones where it can). When the values taken change (saving the
  study, `shipyard study results`), they are taken anew from the finished runs' copied-back files.
- **The page** (*Runs*): the studies, a study's plan (node-hours, builds, problems), its runs as
  points × targets with their state and metrics, their output, the results table and its settings;
  *Post-process* takes the values from the finished runs' copied-back files: text patterns (a
  regular expression, its first `( )` the value, or the one chosen: `group`, a number, a name or 0 for
  the whole match), CSV columns (by name or number; ▾ lists those of the file in the run shown, each with
  its first value; optionally only the rows where a condition holds, `where = 'solver == "cg" and
  Nx*Ny*Nz*Nt == {prod(lattice)}'`: columns by name, `` `any name` `` or `` `3` `` (by number) in backticks,
  numbers, `"texts"`, the run's values as placeholders, `{lattice[0]}`, `{prod(lattice)}`, `{solver}` (also
  inside `"…"`), + - * / // % **, the functions below, == != < <= > >=, `and`, `or`, `not`; a number compares as
  a number, with a text as text; a list of conditions: each must hold), JSON keys (in stdout, stderr or an output
  file; the last, first, the n-th (from 0: `match = 2`) or all if found several times), derived columns (`gflops = flops / elapsed
  / 1e9`: numbers, the values, `elapsed_s`, `node_hours`, `repeat`, + - * / // % **, `x[0]`, `abs`,
  `min`, `max`, `round`, `sqrt`, `log`, `log2`, `log10`, `exp`, `len`, `sum`, `mean`, `prod`: the arithmetic of
  placeholders, `{…}`, with `/` as usual; a grid value, `16x16x8`, is its parts, part by part: `volume = prod(lattice)`,
  `lattice[0]`), each with an
  optional unit and code. Each value taken and derived column has two units: `unit`, the number as it is read (or
  as the expression gives it), and `show`, the unit it is in in the results (default: `unit`): the number is
  converted into it when it is read, so results.csv, summary.csv, the tables, the plots (`bw [GB/s]` on the axis)
  and the derived columns that use it all have it in `show` (`unit = "µs"`, `show = "s"`: `× 1e-06`; `s` and
  `GB/s` cannot be: an error). `code = "quda"`: worked out (or taken) for that code's runs only; the same name
  of each code (values taken and derived columns: `time` taken from kronos's output, and of quda `time = iters *
  t_iter`) is one column when they all `show` the same unit, else one column of each unit, `time [s]` and
  `time [ms]`: Post-process says so at each, with a button per unit they can all be in (*all in s*: each
  `show = "s"`); a plot of `time` then plots neither (it says why: plot `time [s]`, or give them one unit). A
  derived column uses a name in one unit only: of every code, a name in several units is an error (its numbers
  would be of different units), of one code (`code = "grid"`) it is that code's. Values kept from before a name
  was in several units are taken anew once (results.csv). A name of every code, without `code`, is its only
  one. And the
  repeats of each point combined (mean with its standard deviation, median, min or max:
  `results/summary.csv`; the warm-up repeats left out). Live as you type, on the finished runs: a run's file
  with each match marked (the `( )` and the match used in their own colours; a CSV column faint, the
  row(s) taken strong), a table of every run's values (what is not found, and why; a value with no name
  yet as `<unnamed>`: *Save* asks for one), the summary. A pattern that takes too long is stopped (6 s).
  Which runs are in the results: those that count and match `only` (each a part of the run's name
  `MACHINE/POINT/rN`, rN its place, e.g. `SOLVER=cg`, or a pattern with `*` `?`; none: all). Unticking a run in the
  table is *Don't count* (above), at once. *Results* shows them, with *Download
  results.csv* (and *summary.csv*, *results.zip*: the files kept whole too); *Data* above takes others.
  *Save* writes `[[extract]]`, `[[derive]]`, `combine` and `only` into study.toml and takes the values anew
  from every finished run; runs that finish later get them too;
  *Plot* draws the values of Post-process (as edited there, saved or not): the ended runs in the
  results (or of *Data*), without the warm-up repeats. A missing value is simply not drawn: a run that failed (or
  timed out …) shows the points it has numbers of (a run of several points: those before it broke),
  noted under the plot and with its state where a point lists its runs; elapsed time and node-hours
  only of completed runs. The Results tab lists every point of the ended runs, such
  runs with their state beside the repeat; a value missing is `-` (hover: why, e.g. `no file n=3/out.txt`). Each plot opens and closes with its caret (the first open at first, a new
  plot or a copy open; closed: its name, what it plots and its downloads). Each plot has an x (a value of the runs, or a number), one or
  more y on one axis, each axis with a scale as matplotlib's (`x_scale`, `y_scale`): linear, log (its
  base: `x_base`, 10, 2 or e; none: 10, on x 2 where the x are powers of 2), symlog (log both ways,
  linear within ± `x_linthresh`, none: 2; and a base), logit (fractions between 0 and 1) or asinh
  (like symlog, smooth; linear within about ± `x_linthresh`, none: 1); a scale its values cannot have
  (log of 0 or less, logit outside 0 to 1) is drawn linear, a series (a line and
  colour per value, or per machine, `commit` (of the run's build), `version` (the study's it ran
  with, vN of History or its name) or `batch` (its Try or Run), those when they differ between the runs: e.g. the
  runs of before and after a change side by side, with *Data* All); a series of several (ticked in its dropdown, `series = ["code", "P"]`;
  one is written as before, `series = "P"`) draws a line per combination of their values there is in the runs, labelled
  `code=kronos · P=1` in the order ticked; the other values are fixed to one each (a warning when a point would mix runs that
  differ in a value, and when there are more than 20 lines). Values that vary together (paired in `[zip]`, a code with its variants) are fixed together:
  one fixed fixes the others to what goes with it, *all* frees them too; one that x, the series or the plot series decides is not offered. A plot series (`panels = "NAME"`, or several: `panels = ["machine", "P"]`, a plot per combination there is) draws a plot per value of NAME,
  side by side, `columns` of them in a row (none: up to 3), each with the series' lines (one colour and
  marker per line in all of them; the legend in the first), titled `panel_title` (none: `NAME = {NAME}`)
  under the plot's title; `share_x`, `share_y`: one range on that axis in all of them, its numbers and
  label once (under the bottom row, in the left column), as matplotlib's `sharex`, `sharey`; the
  downloads have them all (the data a column per NAME, the script `plt.subplots`). A name is x, a series or a plot series, never two: the last one chosen.
  *Also under x* adds rows of labels under the x-axis, below its label: another value or number of the same points (e.g.
  `L` under `problem_size`), a thin axis each with a mark at each point and its value there (of several runs or lines
  at one x: `16–24`, texts `a/b`; too close: those that have room, the last one always), its name below (none: the
  value with its unit; its own beside *x label*, `{NAME}` filled in); a figure 32 higher per row, the plot as large; of a
  plot series with *shared x* under the bottom row only. Saved as `x_also = ["L"]` and `x_also_labels = {L = "lattice
  size"}`; in the downloads too (a column each in the data, `annotate` in the script); an older shipyard refuses
  `x_also`, as each new key. Each point is the mean, median or minimum of its repeats,
  and its error bar is their standard deviation, standard error, 95% confidence interval
  (t-distribution) or min–max. A plot shows the value, the speedup `t₀/t`, the parallel efficiency
  (strong: `t₀·x₀/(x·t)`, weak: `t₀/t`; `t₀`, `x₀` are the smallest x of each line; the relative
  errors of `t₀` and `t` are combined) or the value per x, with an ideal line (dashed). Templates:
  *strong scaling* (time, log–log, and the efficiency), *weak scaling*, *throughput*, *free*.
  Title, axis labels, legend, colours, lines and markers can be set, and the label of each line in
  the legend: one for all (*line label*, e.g. `{SOLVER} solver`) or a line's own (beside its colour).
  Where markers lie on top of each other, a line can be moved sideways by hand (*x-shift*, after
  its colour: pixels, negative to the left; saved as `offsets = {"BRANCH=main" = 6}` in `[[plot]]`,
  also in the matplotlib script); its values stay as they are. Each line can have a line of its own (solid,
  dashed, dotted, dash-dot, none: `line_styles = {"solver=cg" = "dashed"}`) and a marker of its own (circle, square,
  triangle, diamond, down, cross, none: `marker_styles`), beside its colour; unset, the plot's *lines* and
  *markers* hold. **+ function** draws a line y = f(x) into the plot, e.g. `2x + 1`, `x^2`, `3*log(x)`
  (numbers, `x`, `+ - * / ^`, `2x` for `2*x`, `( )`, `pi`, `e`, `sqrt exp log log2 log10 abs sin cos tan min max
  pow`; `log` is the natural one), with its colour, line, markers (at the x of the plot's points), label (none:
  `y = …`) and x range (none: the points'); in each plot of a plot series, in the downloads too (the script
  evaluates it, a `lambda`). Saved as `[[plot.functions]]` (`expr`, `label`, `color`, `line_style`,
  `marker`, `from`, `to`) under its `[[plot]]`.
  In these texts `{NAME}` (or a part, `{GRID[1]}`) of a value is filled in: one with a single value in
  the plot (fixed, or the same in all its runs; e.g. a title `N = {N}`), and in a line's label also its
  series value and `{y}`; `{nruns}` is the number of runs in the plot (in a line's label: of the line, e.g.
  `{BRANCH} ({nruns} runs)`); other braces stay as they are (the value buttons insert one at the cursor). Hover over a point for its value,
  error and repeats; click it for its runs, where one can be left out (*Don't count*, as unticking it in
  Post-process). *Download* gives the plot as SVG, PNG or PDF, its points as CSV, or a matplotlib script
  with the data in it (`python3 STUDY-NAME.py` writes a PDF and a PNG). *PDF of all* (above the plots)
  gives all of them in one file, `STUDY-plots.pdf`, a page per plot in their order (closed ones too; those
  without points left out). A PDF is the figure as drawn, its size (570 × 330 pt a plot), vector, its text
  as text in Helvetica and Symbol, not embedded (a character they do not have is a `?`, and said); for
  embedded fonts, or a PDF made on the command line, the script. *Save* writes `[[plot]]`
  into study.toml; nothing is written to the results. A plot with its own `data = "…"` there (*Selecting the
  data*, above) draws those runs whatever the others show;
  *Build* builds what the runs (or the points chosen) need without running them (tab *Builds*: their
  state, progress, errors, and a link to each in the Builds view, `#/build/ID`: its log, scripts, diagnostics; tick some there and *Build* builds only those), so you can check them first; *Run* submits (and builds what
  is still missing first), using those builds;
  *Try…*, *Run…*, *Cancel* and *Delete…* act as said above, on all points or the chosen ones (*Cancel*,
  *Build* and *Delete…* on all machines or one: *on*, `--on MACHINE`). *Settings* → *Delete* removes the study:
  its directory here, with the results and the outputs copied back (the runs' directories on the machines stay, and
  what Verify left there, `verify/`;
  not while runs are under way). Every change is checked as a whole before it is saved.
- **Cleaning up:** `shipyard prune M --days 30` (and *Clean up*) also lists the study builds and
  snapshots no study has used for that many days, and snapshots cut short or replaced
  (`b<id>.tmp…`, `b<id>.old…`) that nothing is making now.

## ssh

No prompts (BatchMode) and one shared connection per host (ControlMaster, socket
`~/.ssh/plot_hub-%C`, also used by plot_hub). For a password or MFA, run `shipyard connect daint`
once: it asks in the terminal and keeps the connection open.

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
