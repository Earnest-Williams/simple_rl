# Current implementation status

The playable milestone is a round trip from the ruined harbor to the first cave. Regional terrain, objectives, repair, and the return condition run through normal actions. Persistent character-scale chunks have real-registry coverage; player movement now drives the adaptive residency window in first-playable mode.

| Area | Implemented today | Where to follow the work |
| --- | --- | --- |
| Expedition | Seeded port, survey, visible route, blockage repair, cave entry and exit, discovery and completion. Cave entry generates a deterministic interior in memory and preserves the map on revisits and across checkpointed sessions. | [Play the expedition](First%20Playable%20Expedition%20Loop.md) |
| Overland and settlements | Regional terrain and hydrology, seasonal traversal, route states, transition metadata and a settlement merge. Generation and inspection also work independently of gameplay. | [Artifact and API reference](Overland%20Generation.md) · [Roadmap](Overland%20Roadmap.md) |
| Surface chunks | Coordinate transforms, stitched materialization, semantic overlays, chunk journals, persistent actor identity, hydration and behavior. Dynamic simulation radius, catch-up, and faction knowledge are later phases. | [Lifecycle and recovery requirements](Surface%20Lifecycle%20Contract.md) · [Phase plan](Surface%20Map%20Plan.md) |
| Cave generation | Graph, processing and shaping stages produce maps for Arrow playback or simulation. | [Dungeon pipeline](../Dungeon/README.md) · [Runbook](Runbook.md) |
| Engine and entities | Action dispatch, array-backed entity storage, occupancy, combat, movement, equipment and effects. | [Architecture](Architecture.md) · [Entity store migration](Entity%20Store%20Migration.md) |
| AI and perception | Game-facing AI under `game/ai/`, GOAP harness under `auto/`, community prototype under `ai/`. Production perception includes noise, scent, LOS, and light-aware visibility. | [AI boundaries](ADR/0002-ai-boundaries.md) · [Perception](../pathfinding/README.md) · [Rendering](Rendering.md) |
| Skills and magic | Registry-backed and legacy skill access coexist. Magic has parser and execution boundaries with focused tests; player-facing cast/work integration remains open. | [Skill status](Skill%20System%20Status.md) · [Magic decision](ADR/0007-magic-work-runtime-boundaries.md) |
| Reproducibility and assets | GameRNG owns game randomness. Glyph metadata is generated from the curated chart and checked-in assets. | [RNG](ADR/0001-canonical-rng.md) · [Assets](Asset%20Pipeline.md) |

## Remaining surface work

The recovery regressions cover interrupted actor restore, unreadable initialized journals, and journal ownership. The first-playable runtime checkpoints terrain, actor journals and cave state together. Travel crosses region boundaries using deterministic surface pages. CLI and graphical surface views include neighboring pages. Nearby surface residents run their behaviors across page boundaries and retain stable identities when they cross. Automatic population and physical power-loss testing remain outstanding.

Update this page when the runtime boundary moves. Use [Testing](Testing.md) for the scope of automated checks.
