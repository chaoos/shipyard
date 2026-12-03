# Shipyard

Gets code to the machines (this one, a GPU workstation, daint, a test system, ...) and builds it
there, in the machine's environments (modules, uenv, spack: whatever their `env` lines or `wrapper`
load) and against your other codes (e.g. openQCD against QUDA). A CLI and a web page share one
database. It only builds: running is not its business.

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
shipyard remote -v                 # new commits on the remotes? not pushed, uncommitted (--fetch)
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

- **`[machines.M]`:** `host` (ssh host; none: this machine), `root`, `wrapper` (a command prefix the
  whole build runs inside, e.g. `uenv run --view=default prgenv-gnu/24.11:v1 --`, optionally after
  `srun …` to build on a compute node), `vars`, `jobs`, `max_builds` (default 1), `description`.
- **`[machines.M.envs.E]`, environments** (compilers, module sets, a uenv): `env` (shell lines that
  load it), `vars` (merged over the machine's), `wrapper` and `jobs` (replace the machine's),
  `description`. Every machine needs at least one; without one nothing is built there. A code is
  built in each environment as the target `M%E` (Spack's spelling: `quda@daint%gnu:debug`;
  `quda@daint` is all of daint's). `needs` stay within the environment.
- **`[codes.C]`:** `path` (the local clone), `configure`, `build`, `install`, `test`, `test_wrapper`,
  `test_on_build`, `env`, `vars`, `needs` (`["quda"]` or `{quda = "debug"}`), `build_type`,
  `requires_env` (variables the environment must set, e.g. `["MPI_HOME", "GCC"]`; checked after
  loading it, before configuring), `machines`/`envs` (where it is built), `branch`/`current`,
  `description`. A repository with its own scripts needs no translation:
  `env = "source {src}/01-work/env.sh"`, `build = "bash 01-work/build.sh"`.
- **Layers**, from general to specific: machine, environment, code, `[codes.C.by.VAR.VALUE]` (for the
  machines or environments whose var VAR has that value, e.g. the Kokkos backend by
  `vars = { gpu = "nvidia" }`; `default` for the rest), `[codes.C.on.M]` or `[codes.C.on."M%E"]`,
  `[codes.C.variants.V]` (another build of the same code, e.g. debug). `env` lines add up (including
  those of the codes it needs), `vars` are merged, `configure`, `build`, `wrapper` and `needs` are
  replaced.
- **Placeholders:** `{src}`, `{build}`, `{prefix}`, `{jobs}`, `{root}`, `{machine}`, `{env}`,
  `{code}`, `{variant}`, every var, and `{quda.prefix}`, `{quda.src}`, `{quda.build}` of the codes
  it needs; `${VAR}` stays a shell variable. Lists are joined with spaces, `true`/`false` become
  `ON`/`OFF`. `{name|pattern}` repeats the pattern per element (`*`), and gives nothing for an empty
  or unset var: `{kokkos_arch|-DKokkos_ARCH_*=ON}`. `{build_type}`, `{cmake_build_type}`
  (`-DCMAKE_BUILD_TYPE=…` or nothing): with `build_type` set, a configure command must use one.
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
are incremental, and `{prefix}` is the install directory. The resolved `env.sh`, `configure.sh` and
`build.sh` are also written there, to rerun a phase by hand.

- **Update** does what is needed: the codes it needs first if they are stale (`--no-deps`: as they
  are), configure only when needed (first time, after one that did not finish, or when it, the
  environment or the wrapper changed), build, install, and the tests with `test_on_build`.
- **One stage alone** (*Configure*, *Build*, *Install*, *Test*, *Clean*), never the codes it needs.
  *Build* refuses an unconfigured build directory; *Clean* removes the build directory and untracked
  files of the checkout, never the install prefix. Buttons show each stage's state (✓ ✗ ⚠ ●) and are
  greyed out, with the reason, when the stage cannot run or is already under way. Jobs of a cell run
  in the order asked for (*Clean* then *Update*: a build from scratch).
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
  or *Check* found the environment changed (e.g. maintenance changed default modules).
- **Logs** are split into *Preparation*, *Configure*, *Build*, *Install*, *Test*; a part the shown
  job did not run comes from the last job that did, older versions can be chosen, and outdated parts
  are marked. Colors are forced (`CLICOLOR_FORCE`, `CMAKE_COLOR_DIAGNOSTICS`, `FORCE_COLOR`; plain
  make needs `-fdiagnostics-color=always`).
- **Warnings and errors** (gcc, clang, gfortran, nvcc, the linker, CMake) are counted per part,
  distinct and new ones (against the last successful job), in badges and the *Warnings & errors*
  tab; `shipyard warnings quda@daint [-p build] [--new]`.
- **Progress:** from cmake's `[ 48%]` or ninja's `[123/456]`, with the time remaining, plus the
  build's memory (and its peak) and the machine's free memory; not when it builds on another node.

## The page

`shipyard serve`: the matrix (codes × machines or swapped), *Update* per cell and *Update all stale*.
A cell opens its live log, scripts, fingerprint, warnings and history.

- **Filtering:** the CLI's spelling (`quda`, `@daint`, `@*%gnu`, `*`, `?`) and state chips (stale,
  failed, running, never built, remote ahead); click a name to filter to it. Codes' variants and
  machines' environments can be collapsed; *compact* shows a square per build. `description`s are
  tooltips on the names.
- **Configuration:** add, change, rename and delete machines and codes, as a form or as TOML (which
  keeps comments). Each is kept in its own `machines/NAME.toml` or `codes/NAME.toml`; every change is
  checked against the whole configuration first, and can be committed to git. A machine's *Test*
  checks ssh, the root, `git`, and that each environment loads.
- **Renaming** a code, variant, machine or environment takes its builds along; the next build of a
  renamed code or variant starts in the new directories. After renaming by hand in the TOML:
  `shipyard renamed quda:old quda:new`, `renamed old new`, `renamed @old @new`,
  `renamed @daint @daint%gnu`.
- **Cleaning up:** directories a machine no longer builds stay until *Clean up…* or
  `shipyard prune MACHINE` lists them with sizes and removes the chosen ones.
- **Remotes:** *⟳ Check remotes* (`shipyard remote`) asks each code's remote with `git ls-remote`,
  on demand: commits on the remote (↓), not pushed (↑), local changes (✎). *Fetch* fetches that branch
  only. git logs in as in your terminal; https logins fall back to `gh` or `glab` (hosts in
  `[forges]`).
- **Security:** listens on 127.0.0.1, checks the `Host` header, takes JSON posts only, and needs the
  access token (`~/.shipyard/token`).

## ssh

No prompts (BatchMode) and one shared connection per host (ControlMaster, socket
`~/.ssh/plot_hub-%C`, also used by plot_hub). For a password or MFA, run `shipyard connect daint`
once: it asks in the terminal and keeps the connection open.
