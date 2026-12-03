# Shipyard

Gets code to the machines (this one, a GPU workstation, daint, a test system, ...) and builds it
there, in the machine's environments (modules, uenv, spack: whatever their `env` lines or
`wrapper` load) and against your other codes (e.g. openQCD against QUDA). It only builds: running
is not its business.
Standard library only, Python 3.11 or newer.

```bash
pip install -e ~/projects/shipyard     # in a venv, or: pipx install -e ~/projects/shipyard
```

The page, the icons and the example configuration are in `src/shipyard/`. `hub.py` (ssh,
jobs, the web server) is shared with `plot_hub.py` in the scripts repository, which has its own copy.

```bash
cp src/shipyard/shipyard.example.toml ~/.config/shipyard/shipyard.toml   # then edit (or add them on the page)
shipyard status                    # codes x machines: what is built where, what is stale and why
shipyard status @daint --stale     # only some (quda, @*%gnu, quda:debug; --failed --running --never); --by machine
shipyard update openqcd@daint      # what is needed: quda@daint first if it is stale; follows the log
shipyard update quda:debug@gpu7 -d # in the background (log -f, status or the page follow it)
shipyard configure quda@daint      # one stage alone: configure, build, install, test or clean
shipyard show openqcd@mi300        # the env.sh and build.sh it would run (--resolve: ask for the root)
shipyard remote -v                 # new commits on the remotes of the codes? not pushed, uncommitted (--fetch)
shipyard serve                     # the same as a page: http://localhost:8766/?token=…
```

- **Configuration**: TOML (`-c`, `$SHIPYARD_CONFIG`, default `~/.config/shipyard/shipyard.toml`,
  plus every file in `machines/` and `codes/` next to it, plus `include = [globs]`; best in a git
  repository of its own), read again whenever it changes. Edit it by hand or on the page. `[machines.M]`: `host` (ssh host; none: this
  machine), `root`, `wrapper` (a command prefix the whole build runs inside,
  e.g. `uenv run --view=default prgenv-gnu/24.11:v1 --`, optionally with `srun ...` in front to
  build on a compute node), `vars`, `jobs`, `max_builds`, and at least one environment
  `[machines.M.envs.E]` with the `env` lines (shell) that load it (see *Environments*). `[codes.C]`: `path` (the local clone),
  `configure`, `build`, `install`, `test`, `test_wrapper`, `test_on_build` (see *Builds*), `env`, `vars`, `needs` (other codes, `["quda"]` or `{quda = "debug"}`),
  `build_type` (CMAKE_BUILD_TYPE, for `{build_type}`, and `{cmake_build_type}` =
  `-DCMAKE_BUILD_TYPE=…` or nothing: a command must use one of them, else the configure field is
  marked red, and the matrix and the detail say so; a `vars.build_type` counts too), `requires_env` (environment variables the environment must set, e.g. `["MPI_HOME", "MPI_INCLUDE", "GCC"]`
  for openQxD's Makefiles; they add up over the layers: a build checks them after loading its
  environment and stops before configuring if one is not set, the log lists their values; *Check*
  and a machine's *Test* report the missing ones beforehand),
  `machines`, `branch` or `current` (also per variant). Settings come in layers: machine, code, `[codes.C.on.M]`,
  `[codes.C.variants.V]` (another build of the same code, e.g. debug; a name may have slashes,
  `[codes.C.variants."feature/x"]`, `quda@daint:feature/x`, which become `+` in the directories and
  refs on the machines: `src/C/feature+x`), and between code and
  machine `[codes.C.by.VAR.VALUE]`: for the machines whose var VAR has that value, so that machines
  state facts (`vars = { gpu = "nvidia", kokkos_arch = "AMPERE80" }`) and codes choose by them (e.g.
  the Kokkos backend: OpenMP, CUDA or HIP; `default`: for the other machines; a machine without a
  table to choose is an error naming the missing one). The matrix shows the facts codes choose by
  on the machines, a build's detail the tables it was made from; `env` lines add up
  (including those of the codes it needs), `vars` are merged, `configure`, `build`, `wrapper` and
  `needs` are replaced. Placeholders: `{src}`, `{build}`, `{prefix}`, `{jobs}`, `{root}`, `{machine}`, `{env}`, `{code}`,
  `{variant}`, every var, and `{quda.prefix}`, `{quda.src}`, `{quda.build}` of the codes it needs;
  `${VAR}` stays a shell variable. A list var is joined with spaces, `true`/`false` become `ON`/`OFF`.
  `{name|pattern}` repeats the pattern for each element of a var, `*` standing for the element, and
  gives nothing if the var is empty or not set (a plain `{name}` must be set):
  `{kokkos_arch|-DKokkos_ARCH_*=ON}` with `kokkos_arch = ["ZEN2", "AMPERE80"]` on a machine gives
  `-DKokkos_ARCH_ZEN2=ON -DKokkos_ARCH_AMPERE80=ON`, with `[]` or none on another nothing.
  Unknown keys and placeholders are errors (typos). See `src/shipyard/shipyard.example.toml`. A repository with
  its own scripts needs no translation: `env = "source {src}/01-work/env.sh"`,
  `build = "bash 01-work/build.sh"`.
- **Code** always comes from the local clone (shipyard never checks anything out there), one of:
  - nothing set: the commit checked out there, and if the working tree differs, a commit of its
    own on top of it (`git add -u` into a temporary index: new files need `git add` or
    `git add -N`; the same changes give the same commit, kept under `refs/shipyard/snapshots/`);
  - `current = true` (the page: *the current state of the code*): the same with untracked files
    too (`git add -A`; not those `.gitignore` leaves out). `untracked = true` is the old name;
  - `branch = "develop"`, a tag, or a commit hash (also abbreviated): exactly that commit, nothing
    of the working tree. A branch the clone has no local branch of comes from `origin/develop` as
    of the last `git fetch` (shipyard does not fetch). A new commit on the branch makes the build
    stale.

  A variant's setting replaces the code's (`[codes.C.variants.dev] branch = "develop"` builds
  develop next to what is checked out; `current = true` on a variant, the working tree even if the
  code has a branch). It is pushed over ssh into `<root>/repos/C.git` on the
  machine and checked out in the worktree `<root>/src/C/V`. Nothing goes through GitHub and no
  machine pulls; the machine needs `git`.
- **Renaming** a code, variant or machine on the page takes its builds along (the history, warnings
  compared with the previous build, what other codes were built against). A machine's builds stay
  as they are; those of a renamed code or variant are in directories of the old name, so the cell
  is *stale* (renamed: built as quda:old) and a test run needs a build first; the next build starts
  from scratch in the new directories (CMake keeps absolute paths: a moved build directory would
  have to be configured again anyway). Renamed in the TOML by hand: `shipyard renamed quda:old
  quda:new` (a variant), `renamed old new` (a code), `renamed @old @new` (a machine, with its
  environments), `renamed @daint @daint%gnu` (a machine's builds into one of its environments, e.g.
  after giving it environments: stale, like a renamed variant).
- **Environments**: what is loaded on a machine (compilers, module sets, a uenv).
  `[machines.M.envs.E]` has `env`, `vars`, `wrapper`, `jobs`, `description`; every machine needs at
  least one (a machine has no `env` of its own: without an environment nothing is built there, which
  the page and `status` say). Each code is built in each environment, as the target `M%E` (Spack's
  spelling: `quda@daint%gnu:debug`; `quda@daint` is all of daint's). An environment's `env` lines
  are what is loaded (then those of the codes), its `vars` are merged over the machine's, its `wrapper` and `jobs` replace the machine's; `host`,
  `root` and `max_builds` stay the machine's (`max_builds` counts the builds of all its environments
  together). `needs` stay within the environment: `quda@daint%gnu` is built against
  `libx@daint%gnu`'s prefix. Each environment has directories of its own, `<root>/envs/E/{src,build,install}/C/V` (names of environments and variants may have `/` and `:`, `[machines.daint.envs."gnu:12"]`; on the machines they become `+` and `=`: `envs/gnu=12`. `quda@daint%gnu:12:debug` reads as the environment and variant that exist; if both readings do, write `quda:debug@daint%gnu:12`, which has one)
  (the repository `<root>/repos/C.git` is shared). A code chooses per environment like per machine:
  `[codes.C.by.compiler.gcc]` for the environments with `vars = { compiler = "gcc" }`,
  `[codes.C.on."daint%gnu"]` for one (`[codes.C.on.daint]`: all of daint's), and `{env}` is the
  environment's name. Which ones: all, unless `envs = ["gnu", "cray"]` (in a code, a variant or
  `on.M`, the most specific wins) narrows it, or `machines = ["daint%gnu"]` names one. The matrix
  shows a column per environment under its machine; on the page, a machine's form has its
  environments (renaming one takes its builds along, stale; the first one added to a machine that
  had none can take over its builds so far), a code's form which environments it is built in, and
  the machine's *Test* loads each of them.
- **Cleaning up**: the directories of codes and variants a machine no longer builds (renamed,
  removed, or no longer on it) stay there until *Clean up…* (a machine on the page's
  Configuration) or `shipyard prune MACHINE` removes them (also those of an environment it no
  longer has, or that a code is no longer built in): it lists them with their sizes and
  last builds first, removes the chosen ones (worktree, build directory, install prefix, ref; a
  code no longer built there at all with its repository), and not while builds are queued or
  running there.
- **Builds** run in `<root>/build/C/V`, which is kept, so a rebuild is incremental (only changed
  files are touched by the checkout); `{prefix}` is `<root>/install/C/V`. The stages: the
  optional *configure* step (e.g. `cmake -S {src} -B {build} ...`; none for plain make), *build*
  (e.g. `cmake --build {build}`), the optional *install* and *test* steps, and *clean*.
  - **Update** (`shipyard update`) does what is needed: the codes it needs first if they are
    stale (`--no-deps`: as they are), the configure step only when needed (the first time in the
    build directory, after one that did not finish, when it, the environment or the wrapper changed:
    a marker `.shipyard-configured` in the build directory remembers what it ran with; otherwise the
    log says it was skipped), build, install, and the tests with `test_on_build`. Its tooltip says
    what it would do (`quda first (stale) → configure (changed) → build → install`).
  - **One stage alone** (the buttons *Configure*, *Build*, *Install*, *Test*, *Clean*; `shipyard
    configure|build|install|test|clean`), never the codes it needs: *Configure* runs the configure
    step even if nothing changed; *Build* the build step only, with the code as it is now (like
    `make` in the build directory: it refuses to start in a build directory that is not configured,
    and says so if the configure step changed since, then the cell is stale with *configure
    changed*); *Install* installs what is built (the checkout is not touched: installed headers
    match the libraries); *Clean* removes the build directory (with the cmake cache: e.g. after
    changing the generator) and what is not tracked in shipyard's checkout (the objects of in-source
    builds), never the install prefix (other codes are built against it). A stage that cannot run
    is greyed out with the reason (no such step, not configured, nothing built), and so is one
    that is already under way: a stage queued or running, and while an update is queued or running
    *Update*, *Configure*, *Build* and *Install* (and *Test* if that update tests); *Clean* can
    still be queued behind it. Each stage
    button shows how its stage stands: ✓ its last run succeeded and is current, ✗ it failed (for
    Test: tests failed), ⚠ an earlier stage made it outdated (e.g. no Build since the last
    Configure), ● running; nothing: it never ran (the tooltip says which job and when).
  - The jobs of a cell run in the order they were asked for: *Clean* then *Update* is a build
    from scratch, *Configure* then *Build* a reconfigure, *Update* then *Test* a build and test; the
    detail shows them (`jobs: clean 25 (running) → update 26 (queued)`). A cell can also be
    *configured* (not built) or *cleaned*; a code with an install step is stale (*not installed*)
    until a build of it is installed, and the codes built against it go stale when what is
    installed changes (a *Clean* does not change it).

  A failure says in which phase (and what to do, e.g. *Clean*, then *Update* when the build
  directory was configured with another generator). The resolved `env.sh`, `configure.sh` and `build.sh` are also written into the
  build directory: `source env.sh` gives the environment the build was made with, `bash
  configure.sh` and `bash build.sh` rerun the phases by hand. Builds run detached on the machine, like
  plot_hub's jobs (`<root>/jobs/<id>`: heartbeat, exit code, timestamped log; the 30 newest are
  kept), survive this program and the ssh connection, and are followed again by the next shipyard
  process (the command line and the page share the database). Up to `max_builds` (default 1) run
  at a time per machine, one per code and variant. A build whose dependency failed is *skipped*.
- **Build types**: the build type a build was configured with (read from its configure command,
  `-DCMAKE_BUILD_TYPE=…`) is shown in the matrix and the detail, `Debug → Release` when the next
  build would change it. It is set with `build_type` in the configuration (the code's form on the
  page), or with `shipyard build-type quda@daint STRICT --only-here` (for all machines, only
  this one or the variant; it changes only that line of the code's TOML, comments stay; without a
  value: shows it and the choices: the project's own types from `set_property(CACHE
  CMAKE_BUILD_TYPE PROPERTY STRINGS …)` in its CMakeLists, e.g. QUDA's STRICT, DEVEL, and cmake's).
  The next build configures with it.
- **Warnings**: when a job ends, its log is scanned for compiler diagnostics (gcc, clang,
  gfortran: `file:line:col: warning:`; nvcc and other EDG front ends: `file(line): warning #…`; the
  linker: `ld: warning:`) and errors, and CMake warnings of the configure step. The badges (matrix,
  detail, recent builds, `status`) count the distinct ones (same file, line and message: a warning
  in a header seen by many files once; the lines in all in the tooltip) and those that are new (by
  file and message, against the same part of the last successful job that ran it); while a job
  runs, the warning and error lines so far. The *Warnings & errors* tab is split like the log
  (Preparation, Configure, Build, Install, Test, with the count of each): a part the shown job did
  not run comes from the last job that ran it (e.g. the configure step before a *Build*), older
  versions can be chosen, and an outdated part is marked; each lists errors and new ones first,
  filtered by flag (`-Wunused-variable`, …). `shipyard warnings quda@daint [-p build] [--new]` (or
  `errors`) prints them, by part. Jobs from before are counted from their logs when first shown.
- **Install and test**: after a successful build the optional `install` step runs (e.g. `cmake
  --install {build}`; `{prefix}` is only touched by a build that succeeded), then, if asked for,
  the optional `test` step (e.g. `ctest --test-dir {build} --output-on-failure`): *Test*,
  `update --test`, or every update with `test_on_build = true`; inside `test_wrapper` if set (e.g.
  `srun … --` for a node with GPUs). Failing tests do not fail the build: their result stays with it
  (ctest's summary gives the counts and the failing tests, else the exit code counts): `✓ 42` or
  `✗ 2/42` in the matrix, the detail, the recent builds and `status`. *Test* (`shipyard test
  quda@daint`) runs the tests against what is built, nothing rebuilt: a test run of its own in the
  history (`test of 61`); the badge shows the latest result of the build. ctest's `12/42 Test #12`
  lines give the progress while testing.
- **Logs** are written as one file per build, and shown in parts, split at shipyard's own lines:
  *Preparation* (checkout, clean, modules, required variables), *Configure* (or why it did not
  run), *Build*, *Install* and *Test*. The page follows the part the build is in until you choose
  one; `shipyard log --phase configure` (`prep`, `build`, `install`, `test`) prints only that
  part, also with `-f`. Each part has versions of its own: a part the shown job did not run (a
  *Build* alone has no configure part) shows the last job before it that ran it (*Configure · 32*,
  "configure 32 — build 33 did not run this part"), and a menu above the log chooses older versions
  of that part; a job picked in the history shows the parts as they were after it. A part is marked
  *not up to date* (⚠ on its label, and a note above it) when a later job ran an earlier stage or
  cleaned: after a *Configure*, the build, install and test parts from before are of a build that
  did not run on the new configuration; after a *Build*, the install and test parts. `log --phase
  configure quda@daint` likewise prints the configure part of the last job that ran it.
- **Progress**: while a build runs, its progress is read from the end of its log (cmake's `[ 48%]`,
  ninja's `[123/456]`): a bar in the matrix and in the detail (with the current step), the
  percentage in the recent builds and in `status`, and the time it needs still, at its pace since
  the first progress line; *configuring* during the configure step. Also the memory of the build:
  the resident memory of all its processes (its session: make or ninja and every compiler) and their
  number, and the machine's available and total memory (red below 10 %), every few seconds; the
  peak stays with the build (*peak memory*, e.g. to choose `-j`). Not visible when the build runs on
  another node (e.g. a wrapper with `srun`).
- **Colors**: build jobs set `CLICOLOR_FORCE=1` (ninja, make, cmake), `CMAKE_COLOR_DIAGNOSTICS=ON`
  (compiler diagnostics in cmake projects, cmake 3.24+, taken when configuring: *Configure* an
  existing build directory once) and `FORCE_COLOR=1`, although their output goes to a file; the
  page shows the ANSI colors of the log (other escape sequences are dropped), `shipyard log` passes
  them to the terminal. Plain make projects need `-fdiagnostics-color=always` in their compiler
  flags; `env` can switch any of it off again (e.g. `export CLICOLOR_FORCE=0`).
- **Stale or not**: every build records the commit (branch, uncommitted changes), the resolved
  scripts, the builds of the codes it was built against and a fingerprint of the environment
  (loaded modules, compilers, MPI, nvcc/hipcc, cmake, the paths and the variables of CUDA, ROCm,
  MPI, uenv). A cell is *stale* when the local clone moved (*code changed*), the configuration
  resolves differently (*recipe changed*), a code it needs was rebuilt or is stale, or *Check*
  (`shipyard check`) found the environment on the machine changed since (e.g. maintenance
  changed default modules). *Update* builds what it needs first if that is stale or was never built.
- **ssh** is plot_hub's: no prompts (BatchMode), one shared connection per host (the same socket,
  so a host connected for one hub serves both). For a password or MFA run
  `shipyard connect daint` once: it asks in the terminal and keeps the connection open.
- **Configuration page** (`serve`, *Configuration*): add, change, rename and delete machines and
  codes, as a form (including the settings per machine and the variants) or as TOML (which keeps
  comments; saving the form rewrites the entry's TOML without them). Each machine and code is kept
  in a file of its own, `machines/NAME.toml` or `codes/NAME.toml`; one still in a shared file is
  moved there when first saved (the rest of that file is left as it is, and checked to be
  unchanged). Every change is checked against the whole configuration before anything is written
  (names, types, unknown keys, machines and codes it refers to); a machine or code another one
  names cannot be renamed or deleted before that reference is changed. *Test* (machines) shows
  whether shipyard can work there: ssh, the root, `git`, and each environment its `env` and
  `wrapper` load. If the configuration is in a git repository, *Commit every change to git*
  commits each change (only the files it touched).
- **Page** (`serve`): the matrix, with *Update* per cell and *Update all stale*; a cell opens its live
  log, the `env.sh`/`build.sh` it used and those of the next build, its fingerprint and *Check*,
  and its history; the connections are in the header. Same protections as plot_hub: 127.0.0.1,
  the `Host` header, JSON posts, an access token (`~/.shipyard/token`).
- **A big matrix**: above it, a filter in the CLI's spelling (`quda`, `@daint`, `@*%gnu`,
  `quda:debug@mi300`, several separated by spaces; `*` and `?`) and state chips (stale, failed,
  running, never built, with their counts): rows and columns without a match go away, and *Update
  all stale* becomes *Update stale shown*. A click on a code, machine, environment or variant
  name in the matrix filters to it (codes per machine: click the machine; machines per code: the
  code). *codes × machines* / *machines × codes* swaps rows and columns. ▾/▸ collapses a code's
  variants or a machine's environments into one summary cell each (a dot per build, the worst
  state, *Update N* of its stale ones; a click expands it). *compact* shows a square per build,
  the details in its tooltip. The view is remembered in the browser (not in the link).
  `shipyard status` takes the same filter, `--stale`, `--failed`, `--running`, `--never`, and
  `--by machine`.
- **Descriptions** (`description` of a machine, environment, code or variant) are shown only as
  tooltips on their names in the matrix (so as not to crowd it), and after the names in `status`.
- **Remotes and local changes**: *⟳ Check remotes* (or `shipyard remote`) asks each code's
  remote for the branch or tag its variants build from (`git ls-remote`: nothing in the clone
  changes), on demand only. Under each code: `↓ 3 on origin` (blue: commits the branch here has not;
  `↓ origin moved` if the clone has not fetched them yet), `↑ 1 not pushed` (violet), `✎ 2 changed,
  1 untracked` (amber; dimmed when the variant builds a branch or tag, which leaves them out),
  `in sync`, `pinned` (a commit hash: nothing to follow). A cell whose build lacks commits that
  are on the remote gets a blue ↓ (the state chip *remote ahead* filters them). The detail lists
  the commits on the remote, the ones not pushed and the changed files, says what to do (`git
  pull`; diverged: `pull --rebase` or merge) and has *Fetch* (`git fetch` of that branch only: no
  pull, no merge). git logs in as it does in your terminal (ssh: your agent and keys, BatchMode,
  no prompts; https: its credential helper). If an https remote asks for a login, shipyard tries
  again with `gh` (github.com) or `glab` (gitlab.com, hosts with "gitlab" in the name, or a host
  set in `[forges]`, e.g. `"gitlab.cscs.ch" = "glab"`), when it is installed and logged in; if not,
  the page says which to install or that `gh auth login` / `glab auth login` is needed.
- State (SQLite database, build logs, token) lives in `~/.shipyard` (`--state-dir`).

## File validation and compression

### `check_files.py`

Check that a set of output files (e.g. per-configuration correlators) is
complete and consistent.

The script groups input files by configuration number, then verifies for every
configuration:

* all expected files exist,
* existing files have identical size,
* the number of files matches the requested amount (`--files-per-config`).

The expected configurations are given either as a count (`--nconfigs`) or as
a list of config numbers (`--configs`, brace notation and comma separated
lists allowed, parsed by `helpers.parse_int_list`). With `--configs`,
configurations without any file are reported as missing, and configurations
found but not listed are reported as unexpected; both count as errors.

It prints a color-coded status line per configuration and a final summary of
total files found vs. expected. With `--configs`, the summary also lists the
missing and unexpected config numbers in brace notation (e.g.
`{12..15} 40`), ready to paste back into `--configs` or a resubmit command.
The script exits with status 1 if any check fails.

**Example invocations:**

```bash
./check_files.py -i "data/run*/n*_t*_s*.dat" -n 24 --nconfigs 50 -v
./check_files.py -i "data/run*/n*_t*_s*.dat" -n 24 --configs "{100..296..4}"
```

In the examples above the glob is expanded with brace expansion support
(`helpers.braced_glob`) and each configuration should contain 24 source files.
