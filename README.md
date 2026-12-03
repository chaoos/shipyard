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
shipyard remote -v                 # new commits on the remotes? not pushed, uncommitted (--fetch)
shipyard study plan strong-daint   # a study: its runs, the builds they need, node-hours, problems
shipyard study submit strong-daint # builds what is missing, then submits the job arrays (--failed, --point)
shipyard study status strong-daint # where each run is (pending, running, failed …); results: the table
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
- **Parameter builds:** `[codes.C.params]` declares compile-time parameters with their defaults
  (`L = [8, 8, 8, 8]`, `NPROC = [1, 1, 1, 1]`, `GDR = 0`), usable as placeholders `{L}` (elements
  separated by spaces) and `{L0}`, `{L1}`, …; `[codes.C.files]` renders templates (relative to the
  configuration) into the checkout before configuring, e.g. `"include/global.h" = "templates/global.h"`.
  Studies ask for builds with other values: *instances* `default[L=8x8x8x8,NPROC=2x1x1x1]#COMMIT`,
  in `<root>/params/{src,build,install}/C/V/p-HASH`, built like any other build and listed in their
  variant's cell (`+3 parameter builds`), not as rows of the matrix.
- **Run tables** (for studies): `[machines.M.run]`, `[machines.M.envs.E.run]`, `[codes.C.run]` with
  `env` (lines before the run), `srun` (default `srun`), `rank_wrapper`, `sbatch` (options, e.g.
  `["--account=s1234", "--partition=normal"]`), `requires_run_env`, `launcher` (`slurm` or `shell`:
  one run after the other, without a scheduler). Machine, environment, the codes it needs, the code,
  then the study: `env` and `sbatch` add up, the others are replaced.
- **`studies = ["~/studies/*/study.toml"]`:** where the studies are (globs, relative to the file).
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

## Studies

A study is a directory with a `study.toml` (and maybe templates and a `hooks.py`): a code, where it
runs, the points, and how to run one. Its runs are `points × targets × repeats`.

```toml
description = "Strong scaling of the Dirac operator"
code = "openqcd"                 # variant = "default" (or a list)
targets = ["daint%gnu"]          # machines or M%E
repeats = 3
commit = "pin"                   # the commit at the first submit (default); "follow": the variant's
command = "{prefix}/bin/dirac -i input.in"
collect = ["*.log", "*.dat"]     # copied back besides stdout, stderr (globs in the run's directory)
hooks = "hooks.py"               # point(p) -> p, None (as is) or False (skip); check(p) -> a problem;
                                 # extract(run_dir, p) -> {metric: value}

[axes]                           # the product of all axes...
GDR = [0, 1]
[zip]                            # ...times these, which go together row by row
NPROC = ["1x1x1x1", "2x1x1x1", "2x2x1x1", "2x2x2x1"]
nodes = [1, 1, 1, 2]

[strong]                         # L = lattice / NPROC per direction (must divide); [weak]: lattice = local * grid
lattice = "64x32x32x32"
grid = "NPROC"
local = "L"
[params]                         # compile-time parameters: point values with a parameter's name are used as is
GDR = "{GDR}"

[resources]                      # #SBATCH lines, with the point's placeholders
nodes = "{nodes}"
ntasks_per_node = 4
gpus_per_task = 1
time = "00:20:00"
[run]
env = "export MPICH_GPU_SUPPORT_ENABLED=1"
[inputs]                         # templates rendered into each run's directory
"input.in" = "input.in.tmpl"
[[extract]]                      # metrics from the output (file = "stdout"; type float; match = "last")
name = "time"
regex = 'Time per application: (\S+) s'
```

- **Submitting** (`shipyard study submit`, *Submit* on the page) requests the parameter builds each
  point needs (with the codes they need), and, once a build is done, freezes it into a snapshot
  (`<root>/snapshots/b<id>`, with an `env.sh` pointing at its dependencies' snapshots) so that later
  builds don't change what queued jobs run. Then one Slurm array per target, build and resources
  (`array_limit` throttles it), each task in `<root>/studies/NAME/runs/TARGET/POINT/rN`
  (`$SLURM_ARRAY_TASK_ID` picks the task's script). `--missing` only what was never submitted,
  `--failed` reruns what failed, timed out, was cancelled or lost; `--repin` takes the clone's commit
  as it is now.
- **Following:** `squeue`/`sacct` per machine, every 20 s while something runs and 90 s while
  pending (pending reason and expected start shown); node-hours from the elapsed time and nodes.
  `serve` does it, else `shipyard study submit -d` keeps a process at it until all runs are final.
  `shipyard study cancel` (scancel), `study log [-f]` (stdout and stderr).
- **Results:** a finished run's directory is copied back to `<study>/runs/…` (stdout, stderr, the
  `collect` patterns), the metrics are extracted there, and `results.csv` (`results = …`) gets a row
  per finished run: target, point values, repeat, state, build, commit, parameters, environment
  fingerprint, job, nodes, elapsed, node-hours and metrics (rewritten only when it changes).
- **The page** (*Run*): the studies, a study's plan (node-hours, builds, problems), its runs as
  points × targets with their state and metrics, their output, the results table and the
  `study.toml`; *Submit*, *Rerun failed*, *Cancel*, for all points or the chosen ones.
- **Cleaning up:** `shipyard prune M --days 30` (and *Clean up…*) also lists the parameter builds and
  snapshots no study has used for that many days.

## ssh

No prompts (BatchMode) and one shared connection per host (ControlMaster, socket
`~/.ssh/plot_hub-%C`, also used by plot_hub). For a password or MFA, run `shipyard connect daint`
once: it asks in the terminal and keeps the connection open.
