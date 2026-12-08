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

The surface in this slice is fully visible. Normal lighting and survival resume underground. The cave is a 20 × 20 map with a hand-built fork and a return transition at the fork. The larger procedural dungeon generator runs separately.

## Sound a passage

At the entrance fork, choose a passage and strike the bell. On the next turn, listen from the same spot. The ordinary echo fades first. If the passage opens out, the rim vibrates and gives a second note. The west gallery gives a deep sustained note, the smaller southern pocket gives a faint one, and the eastern crawl stays narrow. In this first version the bell samples connected floor up to twelve steps ahead. Its reading tells you about nearby open space and leaves the map unexplored.

In the terminal, enter these commands one line at a time. In the graphical game press **F2** for each command.

```text
record sound
ring west
listen
note
stop
play sound east
journal
```

Ringing, listening and making a note each cost one turn. The first written reading satisfies the cave discovery objective. Recording controls and reviewing the journal cost no turns. A recording stores successful survey actions and takes a fresh direction at playback. Use `procedures` to inspect the saved steps. A failed step, displacement, damage or newly visible actor interrupts replay and leaves completed actions in effect. Recordings and readings stay with the expedition for the current play session.

## Where the behavior lives

The [launcher](../tools/play_game.py) builds the starting region. [Expedition state](../game/expedition/state.py) tracks survey, clearance, discovery, and completion. [Resolvers](../game/expedition/resolvers.py) find the objectives in overland metadata. The [action handler](../engine/action_handler.py) dispatches survey, repair, and transition actions and checks for completion after an action at port.

Run the [gameplay tests](../tests/test_first_playable_expedition.py) and [launcher tests](../tests/integration/test_first_playable_launcher.py) together:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_first_playable_expedition.py tests/integration/test_first_playable_launcher.py
```

[Original milestone decisions and acceptance criteria](history/Expedition%20implementation%20plan.md) · [Surface persistence work](Surface%20Lifecycle%20Contract.md)
