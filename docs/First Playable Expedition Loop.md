# Play the first expedition

The expedition starts at the ruined harbor on a generated regional map. From the repository root, run `python tools/play_game.py --first-playable --mode cli`. Use `--mode gui` for the graphical view. Both modes use seed `20260604` unless you supply `--seed`. The launcher accepts `--arrow` for separate dungeon playback.

| Step | Terminal | Graphical defaults | What to look for |
| --- | --- | --- | --- |
| Survey the harbor | `survey` or `v` | V | The route and first objective become visible. |
| Follow the road | W, A, S, D then Enter per move | Movement keys | Approach the marked blockage. |
| Clear the blockage | `repair` or `r` | R | The expedition records clearance. Cave entry checks this flag. |
| Enter the cave | `enter` or `x` | X | Stand on or adjacent to the entrance. The transition reports cave and water conditions. |
| Record the discovery | `survey` | V | Survey inside the cave. Simply entering leaves this objective open. |
| Leave the cave | `enter` | X | Stand on the interior exit at the arrival tile. The game restores the overland map and position. |
| Finish at the harbor | `wait` or `survey` | Period or V | The completion message confirms the cave survey and return route. |

The resident surface chunks in this slice are fully visible. Normal lighting and survival resume underground. The cave is generated on first entry using the canonical cave pipeline, seeded by world seed and entrance coordinates. The map, ground items, and exploration state survive revisits, including across saved sessions. Multiple entrances to a shared system and non-player cave transitions remain unsupported.

## Where the behavior lives

The [launcher](../tools/play_game.py) builds the starting region. [Expedition state](../game/expedition/state.py) tracks survey, clearance, discovery, and completion. [Resolvers](../game/expedition/resolvers.py) find the objectives in overland metadata. The [action handler](../engine/action_handler.py) dispatches survey, repair, and transition actions and checks for completion after an action at port.

Run the [gameplay tests](../tests/test_first_playable_expedition.py) and [launcher tests](../tests/integration/test_first_playable_launcher.py) together:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_first_playable_expedition.py tests/integration/test_first_playable_launcher.py
```

[Original milestone decisions and acceptance criteria](history/Expedition%20implementation%20plan.md) · [Surface persistence work](Surface%20Lifecycle%20Contract.md)


## Persistent expeditions

```bash
python tools/play_game.py --first-playable --mode cli --save-file saves/expedition.json --chunk-size 16
```

Use the same world seed and chunk size when reopening the checkpoint. The default chunk size is 64. The optional save file checkpoints successful cave entry/exit, repairs, surveys, chunk residency changes, and normal shutdown. It includes the current cave and cached caves, exploration, ground items, player and actor snapshots, expedition flags, surface terrain and chunk journals.

Crossing a regional edge loads the neighboring surface page. Page coordinates extend in all four directions. The engine materializes new terrain from the world seed and global chunk coordinates, keeps a region-sized local simulation window, and archives departing pages. Within each page, the active chunk radius adapts to turn time. Actor and terrain changes are restored on return. New exterior pages contain seeded terrain, forest patches, roads and either a ruined settlement site or a spring per region. Previously visited pages retain their archived terrain. Exterior population generation remains open.

Keep the checkpoint and its adjacent `.pages` directory together when copying a save. The checkpoint indexes immutable page files by SHA-256. Unchanged pages are reused, and a missing or damaged referenced page produces a load error.
