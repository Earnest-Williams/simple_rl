"""Sound-casting bell and solo field observations for the first expedition."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from game.perception_events import NoiseEvent
from game.systems.survey import is_in_first_cave_context, record_first_cave_survey
from magic.executor import Work, execute_work
from magic.models import Art, Substance
from magic.wards import Counterseal, Ward

if TYPE_CHECKING:
    from game.game_state import GameState
    from game.world.game_map import GameMap

DIRECTIONS: Final = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
STEP_LIMIT: Final = 16
REACH: Final = 12
QUIET: Final = "The ordinary echo fades. The rim stays still."
FAINT: Final = "After the echo, the still rim gives a faint second note."
DEEP: Final = "After the echo, a deep second note hums on through the rim."


@dataclass(frozen=True)
class Reading:
    origin: tuple[int, int]
    direction: str
    turn: int
    tone: str


@dataclass
class SurveyKit:
    has_bell: bool = True
    wards: tuple[Ward, ...] = ()
    counterseals: tuple[Counterseal, ...] = ()
    pending: Reading | None = None
    heard: Reading | None = None
    journal: list[Reading] = field(default_factory=list)
    procedures: dict[str, tuple[str, ...]] = field(default_factory=dict)
    recording: str | None = None
    steps: list[str] = field(default_factory=list)


def passage_tone(game_map: GameMap, origin: tuple[int, int], direction: str) -> str:
    """Measure contiguous clear floor ahead, within twelve sound-path steps."""
    dx, dy = DIRECTIONS[direction]
    ox, oy = origin
    start = ox + dx, oy + dy
    if not game_map.is_walkable(*start):
        return QUIET
    reached = {start}
    frontier = deque([(start, 1)])
    while frontier:
        (x, y), depth = frontier.popleft()
        if depth == REACH:
            continue
        for sx, sy in DIRECTIONS.values():
            point = nx, ny = x + sx, y + sy
            if (nx - ox) * dx + (ny - oy) * dy <= 0 or point in reached:
                continue
            if game_map.is_walkable(nx, ny):
                reached.add(point)
                frontier.append((point, depth + 1))

    for width, tone in ((5, DEEP), (3, FAINT)):
        for x, y in reached:
            if all(
                (x + i, y + j) in reached for i in range(width) for j in range(width)
            ):
                return tone
    return QUIET


def survey_step(gs: GameState, step: str, direction: str) -> bool:
    player = gs.player_position
    if not is_in_first_cave_context(gs) or player is None:
        gs.add_message("The bell survey needs a cave passage.")
        return False
    kit = gs.expedition.kit
    position = player.x, player.y
    if step == "ring":
        if not kit.has_bell or direction not in DIRECTIONS:
            gs.add_message("You need the survey bell and a cardinal direction.")
            return False

        dx, dy = DIRECTIONS[direction]
        if not gs.game_map.is_walkable(position[0] + dx, position[1] + dy):
            gs.add_message("Solid rock. Face an open passage to sound it.")
            return False

        def strike() -> None:
            kit.pending = Reading(
                position,
                direction,
                gs.turn_count,
                passage_tone(gs.game_map, position, direction),
            )
            kit.heard = None
            gs.noise_events.append(
                NoiseEvent(*position, 8.0, source_id=gs.player_id, cause="survey_bell")
            )

        result = execute_work(
            Work(Art.PERCEIVE, Substance.AIR, func=strike),
            gs,
            wards=kit.wards,
            counterseals=kit.counterseals,
        )
        if not result.executed:
            gs.add_message(f"The bell working failed ({result.reason}).")
            return False
        gs.add_message(
            f"You strike the bell toward the {direction}. Listen for the return."
        )
    elif step == "listen":
        reading = kit.pending
        if (
            reading is None
            or reading.origin != position
            or reading.turn + 1 != gs.turn_count
        ):
            gs.add_message("There is no fresh bell return here.")
            return False
        kit.heard, kit.pending = reading, None
        gs.add_message(reading.tone)
    elif step == "note":
        if kit.heard is None:
            gs.add_message("Listen to a bell return before writing it down.")
            return False
        kit.journal.append(kit.heard)
        kit.heard = None
        if not gs.expedition.discovery_recorded:
            record_first_cave_survey(gs)
        gs.add_message("You enter the passage reading in your field journal.")
    else:
        return False
    if kit.recording is not None:
        kit.steps.append(step)
        if len(kit.steps) == STEP_LIMIT:
            kit.procedures[kit.recording] = tuple(kit.steps)
            gs.add_message(f"Saved {kit.recording} at the {STEP_LIMIT}-step limit.")
            kit.recording = None
            kit.steps.clear()
    return True
