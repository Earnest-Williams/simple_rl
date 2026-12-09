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

The surface in this slice is fully visible. Normal lighting and survival resume underground. The cave is generated on first entry using the canonical cave pipeline, seeded by world seed and entrance coordinates. The map, ground items, and exploration state survive revisits within the game session. Cross-session save/load, multiple entrances to a shared system, and non-player actor transitions are not implemented yet.

## Where the behavior lives

The [launcher](../tools/play_game.py) builds the starting region. [Expedition state](../game/expedition/state.py) tracks survey, clearance, discovery, and completion. [Resolvers](../game/expedition/resolvers.py) find the objectives in overland metadata. The [action handler](../engine/action_handler.py) dispatches survey, repair, and transition actions and checks for completion after an action at port.

Run the [gameplay tests](../tests/test_first_playable_expedition.py) and [launcher tests](../tests/integration/test_first_playable_launcher.py) together:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_first_playable_expedition.py tests/integration/test_first_playable_launcher.py
```

[Original milestone decisions and acceptance criteria](history/Expedition%20implementation%20plan.md) · [Surface persistence work](Surface%20Lifecycle%20Contract.md)
