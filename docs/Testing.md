# Testing and continuous integration

Use the [development setup](Runbook.md#environment-setup) and run from the repository root. On headless Linux set `QT_QPA_PLATFORM=offscreen` before importing Qt. The surface CI image installs `libegl1` and `libopengl0`.

| Question | Command |
| --- | --- |
| Does the expedition complete through normal movement and actions? | `python -m pytest -q tests/test_first_playable_expedition.py tests/integration/test_first_playable_launcher.py` |
| Does the surface lifecycle work with the real registry? | `python -m pytest -q tests/test_surface_lifecycle_integration.py tests/test_surface_production_regressions.py` |
| What does the full suite report here? | `python -m pytest -q` |
| What does the broad surface CI test step run? | `python -m pytest -q --ignore=tests/engine/test_window_manager_height_toggle.py` |
| Are game random sources and generated policy copies consistent? | `python scripts/check_deterministic_random.py` and `python scripts/sync_llm_policy.py --check` |
| Do the changed Python files meet the configured tooling rules? | `python -m black --check PATH`, `python -m ruff check PATH`, and `python -m mypy PATH` |

## What GitHub runs

- [Policy sync](../.github/workflows/llm_policy_sync_check.yml) checks policy copies and deterministic randomness on pushes and pull requests targeting main or master.
- [Surface regressions](../.github/workflows/surface-regressions.yml) runs on matching pull-request paths or manual dispatch. It runs focused lifecycle tests, then the broad suite with the window-height test excluded. Selected modules have blocking formatting, lint, and strict typing checks. Repository-wide mypy reports separately and may fail without failing the job.
- [Typing modernization](../.github/workflows/modernize.yml) is manually dispatched and pushes a modernization branch. It is a maintenance operation.

A documentation-only PR ordinarily triggers the policy workflow. To reproduce the surface job, use its exact file lists, Python 3.11, and editable dev install. Report the interpreter, command, exclusions, and failures with any test count. The full suite imports the graphical window manager during collection. In a pip environment missing CairoSVG, collection stops in the SVG tileset loader before gameplay tests run. Install `CairoSVG` in the environment (with native Cairo available) to exercise this path. The window-height test passed individually with that dependency on Python 3.12.16.

## Local verification on December 8, 2026

Against game code at `ce8f06e`, Python 3.12.16 with the editable development install, pygame 2.6.1, CairoSVG, and offscreen Qt ran the full suite: **367 passed, one expected failure, one failed**. The failing test, `tests/test_magic_bf_max_steps.py::test_sandbox_runs_numba_core_within_cpu_budget`, expected `max_steps_exceeded` and received `sandbox_execution_failed`. The same failure occurred in the CI-style run with the window test excluded. These are local results; GitHub's surface workflow uses Python 3.11.
