# Simple RL Runbook

This runbook is the canonical quick-start guide for running the repository's
main entrypoints and development harnesses. Use it with the component READMEs
when you need deeper subsystem-specific context.

## Environment setup

Run commands from the repository root unless a component directory is specified. For the environment used by the project:

```bash
mamba env create -f environment.yml
mamba activate simple_rl
```

For developer tools in that environment, install `python -m pip install -e '.[dev]'`. A Python 3.11+ venv with the same editable install is an alternative. The mamba definition also supplies FFmpeg and pygame. GUI SVG loading imports CairoSVG and needs its native Cairo library. With Cairo installed on the host, run `python -m pip install CairoSVG` for GUI use. CairoSVG is currently missing from the dependency manifests.

## Main game and orchestration

| Task | Command | Notes |
| --- | --- | --- |
| Run the main entrypoint | `python main.py` | `main.py` forwards to the canonical orchestrator. |
| Run the orchestrator directly | `python orchestrator.py` | Generates a shaped dungeon Arrow file and optional simulation output. |
| Run the first-playable expedition slice | `python tools/play_game.py --first-playable` | Starts from the ruined harbor with the default first-playable seed (`20260604`) unless `--seed` is provided. |
| Inspect orchestrator flags | `python orchestrator.py --help` | Use before changing defaults such as seed, dimensions, or simulation mode. |

The default orchestrator output is `generated_dungeon.arrow`. Treat generated
Arrow outputs as local artifacts unless a change explicitly documents why a
sample output should be checked in.

## Dungeon generation pipeline

| Task | Command | Notes |
| --- | --- | --- |
| Run the scripted dungeon pipeline | `cd Dungeon && ./run.sh` | Runs the component pipeline inside `Dungeon/`. The script removes matching prior debug images, logs, and generated outputs there. |
| Compile the dungeon package | `python -m compileall -q Dungeon` | Fast syntax check for generation code. |

Use `Dungeon/README.md` for algorithm details and generated debug-output notes.

## GOAP combat/survival testbed

| Task | Command | Notes |
| --- | --- | --- |
| Run headless auto harness | `cd auto && ./run.sh --mode headless` | Uses `python -m auto.main` from the repo root. |
| Run GUI auto harness | `cd auto && ./run.sh --mode gui` | Requires GUI-capable PySide6 environment. |
| Run regression helper | `python scripts/run_auto_regression.py` | Batch helper for repeatable auto simulations. |

The core GOAP planner is integrated under `game/ai/goap.py`; `auto/` remains a
tuning and simulation harness.

## Lighting, FOV, and memory

| Task | Command | Notes |
| --- | --- | --- |
| Run production light-leak diagnostics | `python -m pytest tests/engine/test_render_lighting_advanced.py tests/game/world/test_light_fov.py tests/test_lighting_leaks.py` | Uses production `GameMap`, `LightContributionCache`, and `game.world.light_fov`. |
| Run targeted production lighting/FOV/memory tests | `python -m pytest tests/engine/test_render_lighting_advanced.py tests/game/world/test_light_fov.py tests/game/world/test_memory_traits.py tests/test_world_memory.py` | Covers migration parity checks. |
| Run lighting/FOV visual tool | `python -m tools.lighting_fov_tool.main` | Requires GUI support; see [`tools/lighting_fov_tool/README.md`](../tools/lighting_fov_tool/README.md). |

Production rendering, light-aware FOV, and memory behavior live under
`engine/` and `game/world/`.

## Arrow playback and visual tools

| Task | Command | Notes |
| --- | --- | --- |
| Play a generated Arrow map | `python tools/play_game.py --arrow generated_dungeon.arrow --mode gui` | Uses `config/config.yaml` and `config/keybindings.toml`. |
| Run lighting/FOV visual tool | `python -m tools.lighting_fov_tool.main` | Requires GUI support. |

## Asset generation

| Task | Command | Notes |
| --- | --- | --- |
| Regenerate glyph metadata | `python scripts/generate_glyphs.py` | Updates `fonts/glyphs.yaml` and `fonts/glyphs_report.txt`. |
| Check asset policy | Read [`docs/Asset Pipeline.md`](./Asset%20Pipeline.md) | Source of truth for generated font assets. |

## Generate and inspect an overland region

```bash
python tools/generate_overland.py --seed 1337 --with-starting-port --out-dir tmp/overland/port
python tools/inspect_overland.py tmp/overland/port --view traversal
```

Choose a fresh output directory for another run. See [Overland generation](Overland%20Generation.md) for artifact schemas and actor-specific views.

## Development checks

[Testing](Testing.md) lists the local checks, CI triggers, and suite exclusion. [Contributing](Contributing.md) covers change ownership and submission.
