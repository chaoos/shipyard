# Tests

```
python -m unittest discover -s tests -t .            # all
python -m unittest discover -s tests/unit -t .       # the unit tests only (no browser, a few seconds)
python -m unittest tests.e2e.test_smoke -v           # one module
```

Only the standard library is needed, and for the end-to-end tests Playwright
(`pip install -e ".[test]"`, `python -m playwright install chromium`; without it they are skipped),
CMake, a C++ compiler and git; node for the page's modules (their syntax, their pure logic; without it those tests are skipped,
unless `SHIPYARD_REQUIRE_NODE=1`, as in CI). `.github/workflows/tests.yml` runs them all on every push. All of them
take about 4–5 minutes (without Playwright, about 3: the page tests are skipped); the unit tests about a minute.

- `unit/`: the parts of shipyard in the test's process.
- `e2e/`: `shipyard serve` (and the CLI) in a sandbox, through its HTTP API and in a browser.
- `support.py`: the sandbox. Everything is in a temporary directory, HOME included: one machine
  `local` (no host: it runs here, environment `default`, Slurm), one code `demo` (a small CMake
  program in a git repository of its own) and a study `demo` (axis `n = [1, 2]`). Nothing touches
  `~/.shipyard`, `~/.config/shipyard` or `~/.ssh`.
- `fakeslurm/`: `sbatch`, `squeue`, `sacct`, `scancel`, `srun` for the sandbox. `sbatch` runs the
  tasks of an array at once in the background; a file `pend` or `hold` in `$FAKESLURM_STATE`
  keeps them pending or running, a file `gate` pending until it is removed; `--dependency` (aftercorr, afterok) as Slurm does.
  In a job each `srun` is a step: `sacct` (without `-X`) prints those that ended, `squeue -s` those running (`now_JOB_TASK.N`).
- `unit/test_oneconn.py`: with an sshd of its own on 127.0.0.1 and an ssh configuration of its own (skipped without `sshd`).
- `speed.py`: no test: how long the page's answers take, on a copy of real data (`unit/test_speed_work.py` counts their work).
- The page: `src/shipyard/static/` (`index.html`, the shell; `css/`; `js/`, ES modules, no build step;
  `js/main.js` wires them up in order and starts the page). `unit/test_page_script.py`: each module parses
  (`node --input-type=module --check`). `unit/test_page_modules.py` (with `jsscan.py`, a small JavaScript
  scanner): imports resolve, every export is used, no name at the top level of two modules, every name
  declared, no import assigned, side effects only in `main.js` and the modules' wire functions, a link
  without href is a button by keyboard, `index.html` links what is there, the package data takes every file. `unit/test_page_logic.py`: the modules' pure logic in
  node (`jsrun.py`: `run_js('lib/names.js', "m.titleOf('machines', '3')")`, no DOM). `unit/test_layout.py`: no source file in `src/`
  over 1000 lines. `unit/test_phone_css.py`: `css/phone.css`
  has no rule outside of its two conditions, `lib/phone.js` asks the same; `e2e/test_phone.py`: the page on a phone
  (`e2e/test_phones_page.py`, `unit/test_phones.py`, `unit/test_qr.py`: one signed in by a QR code; `test_phone_screens.py`: every screen; `test_phone_sight.py`: what a tap opens in sight; `test_phone_builds.py`: the Builds matrix there, its sheets; `test_touch.py`: a finger held; `test_pull.py`: the page pulled down; `test_homeapp.py`: opened by its icon, as an app; `test_push_page.py`, `unit/test_push.py`: its notifications, no signal of which leaves the computer). `e2e/test_static.py`: how the files are served. In the browser tests (`e2e/base.py`)
  `page_modules(pg)` gives a test the modules' exports as `window.shipyard` (`shipyard.readStudyForm()`,
  `shipyard.app.runFormOrig`).
