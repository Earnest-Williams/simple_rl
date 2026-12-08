# simple_rl

> *« Je fis une prière de reconnaissance à Dieu, car il m’avait conduit parmi ces immensités sombres au seul point peut-être où la voix de mes compagnons pouvait me parvenir. »*
> — Jules Verne, Voyage au centre de la Terre, chap. XXVIII.
> 
> *“It is not down on any map; true places never are.”*
> — Herman Melville, Moby-Dick

Lost Continent Expedition is a deterministic expedition roguelike. Start at a ruined harbor, survey an old road, clear a blockage, investigate a cave, and bring the discovery home. The repository also contains the cave and overland generators, an AI simulation harness, and experiments in perception, skills, and magic.

## Play the expedition

Run from the repository root. The supplied environment selects Python 3.11.

```bash
mamba env create -f environment.yml
mamba activate simple_rl
python tools/play_game.py --first-playable --mode cli
```

Type `survey` at the harbor. Move with WASD, use `repair` at the blockage, and use `enter` at the cave. Survey inside, use the exit, then wait or survey back at port to complete the expedition. For the graphical launcher use `--mode gui`. The expedition defaults to seed `20260604`.

## Find your way around

| To… | Start here |
| --- | --- |
| Play through the expedition, including GUI controls | [Expedition guide](docs/First%20Playable%20Expedition%20Loop.md) |
| Generate a dungeon, inspect an overland region, or run a simulation | [Runbook](docs/Runbook.md) |
| Trace gameplay through the engine | [Architecture](docs/Architecture.md) |
| See what is integrated and what still needs work | [Current status](docs/Current%20Status.md) |
| Work on persistence across surface chunks | [Surface lifecycle contract](docs/Surface%20Lifecycle%20Contract.md) |
| Set up for development and reproduce CI checks | [Contributing](docs/Contributing.md) · [Testing](docs/Testing.md) |
| Browse the setting, proposals, subsystem guides, and decision records | [Documentation index](docs/README.md) |

## Development Principles

### 1. Build the playable game first
The project may support ambitious simulation over time, but every major system should serve a playable expedition roguelike. Technical ambition is valuable only when it strengthens command, consequence, discovery, survival, exploration, or practical magic.

### 2. Separate True Targets from Moonshots
True Targets are the real commitments. They must be achievable, testable, and capable of producing an excellent game without speculative infrastructure.
Moonshots may influence architecture and long-term direction, but they must not block playable milestones. Every moonshot should have a simpler fallback: a narrative version, an approximate deterministic simulation version, or a full simulation version only when justified by performance and development cost.

### 3. Preserve determinism
All stochastic systems should use the project’s canonical deterministic RNG path. Procedural generation, AI behavior, simulation events, tests, and debugging tools should remain reproducible from explicit state.

### 4. Prefer data-driven systems
Game state, procedural generation, fixtures, exports, balancing data, and analysis paths should be represented in structured, inspectable data wherever practical. Use Polars, NumPy, arrays, typed records, or configuration files according to the access pattern and performance requirements.

### 5. Keep hot paths fast and explicit
Performance-sensitive systems should avoid accidental Python overhead. Use store-oriented access, spatial indexes, vectorized operations, Numba, caching, or compiled-style data layouts where profiling shows they matter. Do not optimize blindly; measure first, then optimize the actual bottleneck.

### 6. Maintain clear system boundaries
Major systems should have explicit ownership and entrypoints. Experimental systems may live in R&D areas, but production systems should have stable interfaces and clear integration paths. Avoid hidden cross-system coupling.

### 7. Make simulation player-facing
A simulation is valuable when the player can perceive, reason about, and act on it. Consequences should surface through visible state, tactical choices, companion behavior, environmental change, expedition reports, or meaningful UI feedback.

### 8. Treat knowledge as a first-class resource
Discovery should not be cosmetic. Evidence, inscriptions, maps, artifacts, route knowledge, ecological observations, and historical clues should feed back into survival, planning, research, safer travel, better assignments, and new options in the world.

### 9. Preserve responsibility as the central pressure
The player is not merely an adventurer. He is responsible for the expedition. Systems should reinforce tradeoffs between safety, labor, morale, knowledge, time, tools, and human capability.

### 10. Prefer boring correctness over clever fragility
Use straightforward, typed, testable code. Clever abstractions are acceptable only when they reduce repeated complexity without obscuring control flow, data ownership, or failure modes.

### 11. Document systems where they live
Each major component should explain its purpose, canonical entrypoints, data flow, dependencies, test commands, known limitations, and relationship to the overall game. Documentation should help future work continue from the current architecture rather than rediscover it.

### 12. Keep legacy paths retired
Old entrypoints and deprecated architecture should not be revived casually. New work should build through the documented canonical systems unless there is an explicit migration reason.
