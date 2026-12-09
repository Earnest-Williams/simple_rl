# simple_rl/Dungeon - Procedural Cave System Generator

## Purpose

This component implements the primary procedural generation pipeline for the extensive cave systems featured in the game world. It is designed to create complex, multi-featured underground environments suitable for exploration and agent interaction, distinct from overland or settlement map generation.

## Workflow

The generation process follows a multi-stage pipeline orchestrated by `run.sh` (primarily for development and testing):

1.  **`core.py` (Core Generator):**
    * Generates the foundational 2D backbone layout of the cave network as a branching node graph.
    * Uses the project's central `GameRNG` instance for deterministic output.
    * Employs a probability-based growth algorithm with contextual triggers.
    * Flags nodes for specific geological or structural features (e.g., "big\_room:type", "cliff\_edge", "shaft\_opening") based on generation parameters and local context (density, angles, probability decay).
    * Uses `scipy.spatial.KDTree` for efficient convergence detection between branches.
    * Outputs the raw node graph structure (`generated_cave_contextual.json`).

2.  **`processor.py` (Interstitial Processor):**
    * Takes the raw node graph from `core.py`.
    * Calculates basic segment geometry (XY length, incline rate, depth change using `numpy`) and passes features through.
    * Currently serves primarily as a separation layer, allowing for future insertion of more complex intermediate processing steps (e.g., detailed geological feature calculation, flow analysis).
    * Outputs augmented node data (`processed_cave_data.json`).

3.  **`shaper.py` (Grid Shaper):**
    * Consumes the processed node data.
    * Rasterizes the cave network structure onto a 2D grid using `scikit-image` (lines, polygons, ellipses, noise-based shapes for caverns).
    * Implements flagged features (e.g., rendering different cavern types, cliffs, shafts).
    * Applies Cellular Automata (`scipy.signal.convolve2d` or Numba fallback) for smoothing and naturalization.
    * Calculates 3D information (depth, height) and stores it within the 2D grid representation.
    * Assigns Chamber IDs using `scipy.ndimage.label`.
    * Uses the `GameRNG` instance for procedural elements during shaping (e.g., cavern detail).
    * Outputs the final map as a high-performance Polars DataFrame, saved to an Apache Arrow (`.arrow`) file (`shaped_dungeon_map.arrow`).

4.  **Future: History & Lore Layer (Planned):**
    * A subsequent, planned stage (not yet implemented in these files) will layer historical structures onto the shaped map.
    * This includes elements reflecting different eras: deep graveyards, associated temple complexes, housing/storage networks, and defensive fortifications, adding narrative depth and environmental storytelling.

## Usage

From the repository root, generate the shared shaped artifact and open it:

```bash
python orchestrator.py
python tools/play_game.py --arrow generated_dungeon.arrow --mode cli
```

For per-stage JSON and debug output, run `(cd Dungeon && ./run.sh)`. This component script removes old matching debug images, logs and generated outputs before writing the next run. [ADR 0006](../docs/ADR/0006-debug-viewer-pipeline-boundaries.md) describes how debug viewers reuse the shared pipeline.

## Generate and explore a repeatable cave

From the repository root in the [project environment](../docs/Runbook.md#environment-setup):

```bash
python orchestrator.py --seed 42 --max-nodes 80 --output-file cave-42.arrow
python tools/play_game.py --arrow cave-42.arrow --mode cli
```

Use W, A, S, or D followed by Enter to move. Type Q to quit. Use `--mode gui` for graphical playback. Reuse the seed, generation settings, generator revision, and overland metadata to reproduce a cave. The orchestrator can pick up a local `overland_metadata.json` and use its transition data to theme the output.

### Size and routes

`--max-nodes` caps the number of points in the branching cave graph. A branch can stop growing before the cap. Node count, chamber count, floor area, and map dimensions measure different things. A one-node run with seed 5 produced an entrance pocket whose exported tiles fit in a **5 × 5 bounding box**. A 400-node cap across four measured seeds produced **60,596–88,719 walkable tiles**. Individual pillar halls can extend 48–84 metres along their long axis.

When two branches converge, the generator records their link and the shaper carves a shortcut. Each chamber gets one footprint with a passage to each outgoing branch. A repair can excavate rock around a cliff or closed door. An unbroken protected barrier can still divide the cave. In new exports, `floor_elevation` governs the player's step and `height` describes overhead clearance. The first expedition cave uses the same generation pipeline in memory. Arrow playback remains available for independent exploration and benchmarking.

### Benchmarking

```bash
python -m bench.bench_cave_generation --nodes 80 --seeds 1 1 42 123 20260604
```

The repeated first seed gives a warm run. The benchmark reports growth, processing, shaping, total time, floor tiles, cardinally connected floor regions, and walking regions after the loader applies the player's step-height limit. A final value of one means all exported floor tiles are mutually reachable by cardinal steps. Timing includes debug PNG writes and ends before loading the game map.

On Python 3.12.16, the four warmed 80-node runs in [PR #264](https://github.com/Earnest-Williams/simple_rl/pull/264) had median generation times of **5.27 s before** and **0.86 s after**. The shaper now widens each corridor within its local bounding box, computes nearest-floor anchors once for the backbone repair pass, and batches ceiling-height sampling. The benchmark measured these changes together. See [ADR 0005](../docs/ADR/0005-cave-connectivity-repair.md) for the terrain and traversal rules.
