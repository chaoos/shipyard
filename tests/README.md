# Tests

```
python -m unittest discover -s tests -t .            # all
python -m unittest discover -s tests/unit -t .       # the unit tests only (no browser, a few seconds)
python -m unittest tests.e2e.test_smoke -v           # one module
```

Only the standard library is needed, and for the end-to-end tests Playwright
(`pip install -e ".[test]"`, `python -m playwright install chromium`; without it they are skipped),
CMake, a C++ compiler and git. `.github/workflows/tests.yml` runs them all on every push. All of them
take about 4–5 minutes (without Playwright, about 3: the page tests are skipped); the unit tests about a minute.

- `unit/`: the parts of shipyard in the test's process.
- `e2e/`: `shipyard serve` (and the CLI) in a sandbox, through its HTTP API and in a browser.
- `support.py`: the sandbox. Everything is in a temporary directory, HOME included: one machine
  `local` (no host: it runs here, environment `default`, Slurm), one code `demo` (a small CMake
  program in a git repository of its own) and a study `demo` (axis `n = [1, 2]`). Nothing touches
  `~/.shipyard`, `~/.config/shipyard` or `~/.ssh`.
- `fakeslurm/`: `sbatch`, `squeue`, `sacct`, `scancel`, `srun` for the sandbox. `sbatch` runs the
  tasks of an array at once in the background; a file `pend` or `hold` in `$FAKESLURM_STATE`
  keeps them pending or running.
