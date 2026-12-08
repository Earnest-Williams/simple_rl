# ADR 0005: Cave connectivity repair ownership

## Status

Accepted.

## Context

The cave-generation pipeline builds a backbone graph, rasterizes it into a grid,
and then applies cellular automata. Cellular automata can create disconnected
walkable islands, erase narrow graph passages, or leave tiny rasterization
fragments. Those artifacts are hard to debug later because downstream viewers,
simulation code, and map loaders receive only the shaped tile/depth data.

The current implementation performs connectivity repair inside
`Dungeon/shaper.py` after cellular automata and before shaped map export.

## Decision

`Dungeon/shaper.py` owns production cave connectivity repair for shaped cave
output. Repair is part of `generate_shaped_cave`, not a debug-viewer concern and
not a post-load compatibility pass.

Connectivity repair must:

1. Treat `CAVE_FLOOR`, `SHAFT_OPENING`, and `DOOR_OPEN` as walkable;
2. Prefer graph-aware repairs derived from processed parent/child node edges;
3. Delete small disconnected fragments below the configured component-size
   threshold instead of connecting every crumb;
4. Preserve semantic blockers such as `CLIFF_EDGE` and `DOOR_CLOSED`; and
5. Keep depth/type grids coherent with any corridor cells it creates.

## Consequences

- Debug players and runtime consumers should expect exported shaped maps to be
  walkable without adding their own connectivity repair.
- Future changes to walkability semantics must update the repair walkable mask
  and the debug-player movement rules together.
- Repair tuning belongs near `repair_connectivity` in `Dungeon/shaper.py` unless
  the whole shaping pipeline is moved behind a new production interface.
- Generated Arrow output remains an artifact of the current pipeline; repairing
  old exported maps in place is not the canonical migration path.

## Shape, clearance and player movement

The backbone can now retain a convergence target in `linked_node_id`. The
shaper draws that shortcut alongside the parent/child passages. Rooms have
one footprint per node, including branch tips, and each outgoing passage
gets an entrance. Chamber forms include small pockets and elongated halls
with rock pillars. The hall's long axis follows the local branch direction.

Repair tests cardinal adjacency, so a player using four movement keys can
follow the joins. Rock may be excavated around a cliff or closed door.
An impassable partition spanning the map leaves separate regions. Small
isolated shafts and open doors keep their identity.

In new cave Arrow files, `height` is vertical clearance, `floor_depth` is
depth below the datum, and `floor_elevation` is signed integer ground height
for movement. The shaper grades walkable passages to a maximum one-metre
step between cardinal neighbors. The loader adds clearance to ground height
for the ceiling. Older Arrow files retain their original loading convention.

To compare seeds, run `python -m bench.bench_cave_generation --nodes 80`
from the repository root. It times backbone growth, graph processing and
shaping, including the shaper's existing debug PNG writes. The final two
columns count cardinal floor regions before and after applying the game
loader and its one-step walking limit. Increase the node cap to compare
larger systems; individual branches can stop growing before reaching it.
