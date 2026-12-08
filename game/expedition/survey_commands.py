"""Shared terminal and graphical controls for recording a bell survey."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from game.expedition.bell import DIRECTIONS

if TYPE_CHECKING:
    from game.game_state import GameState

HELP: Final = (
    "ring <north|east|south|west>, listen, note, journal, record <name>, "
    "stop, play <name> <direction>, procedures"
)
VERBS: Final = frozenset("ring listen note journal record stop play procedures".split())


def visible_actors(gs: GameState) -> set[int]:
    registry = gs.entity_registry
    actors: set[int] = set()
    for index in registry.active_indices():
        actor = registry.entity_id_at(int(index))
        if actor != gs.player_id:
            x, y = registry.xy_at(int(index))
            if gs.game_map.in_bounds(x, y) and gs.game_map.visible[y, x]:
                actors.add(actor)
    return actors


def survey_command(
    gs: GameState, command: str, act: Callable[[dict[str, str]], bool]
) -> None:
    if not hasattr(gs, "expedition"):
        gs.add_message("Survey kit available in the first expedition.")
        return
    kit = gs.expedition.kit
    words = command.lower().split()
    match words:
        case ["ring", direction] if direction in DIRECTIONS:
            act({"type": "ring", "direction": direction})
        case ["listen" | "note" as manual_step]:
            act({"type": manual_step})
        case ["record", name] if kit.recording is None and name not in kit.procedures:
            kit.recording = name
            kit.steps.clear()
            gs.add_message(f"Recording survey steps for {name}. Use stop to finish.")
        case ["stop"] if kit.recording is not None:
            if kit.steps:
                kit.procedures[kit.recording] = tuple(kit.steps)
                gs.add_message(f"Saved {kit.recording}: {', '.join(kit.steps)}.")
            else:
                gs.add_message("Empty recording discarded.")
            kit.recording = None
            kit.steps.clear()
        case ["procedures"]:
            gs.add_message(
                "; ".join(
                    f"{name}: {', '.join(steps)}"
                    for name, steps in kit.procedures.items()
                )
                or "No recorded procedures."
            )
        case ["journal"]:
            if not kit.journal:
                gs.add_message("No bell readings recorded.")
            for reading in kit.journal:
                gs.add_message(
                    f"Turn {reading.turn}, {reading.origin}, {reading.direction}: {reading.tone}"
                )
        case ["play", name, direction] if direction in DIRECTIONS:
            steps = kit.procedures.get(name)
            if not steps or kit.recording is not None:
                gs.add_message("Finish recording and choose a saved procedure.")
                return
            seen = visible_actors(gs)
            origin = gs.player_position
            hp = gs.entity_registry.get_entity_component(gs.player_id, "hp")
            for index, step in enumerate(steps, 1):
                current_hp = gs.entity_registry.get_entity_component(gs.player_id, "hp")
                if (
                    origin is None
                    or (hp is not None and (current_hp is None or current_hp < hp))
                    or gs.player_position != origin
                    or gs.ui_state != "PLAYER_TURN"
                    or visible_actors(gs) - seen
                ):
                    gs.add_message(f"{name} interrupted before step {index} ({step}).")
                    break
                if not act({"type": step, "direction": direction}):
                    gs.add_message(f"{name} stopped at step {index} ({step}).")
                    break
        case _:
            gs.add_message(f"Survey commands: {HELP}. Choose an unused recording name.")
