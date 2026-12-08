from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from engine.main_loop import MainLoop
from game.entities.components import Position
from game.expedition.bell import DEEP, FAINT, QUIET, passage_tone
from game.expedition.resolvers import resolve_first_playable_cave
from game.expedition.survey_commands import survey_command
from game.game_state import GameState
from game.world.game_map import TILE_ID_FLOOR, TILE_ID_WALL, GameMap
from magic.wards import Ward
from tools.play_game import create_gamestate_from_overland


@pytest.fixture
def loop() -> MainLoop:
    gs = create_gamestate_from_overland(20260604, first_playable=True)
    cave = resolve_first_playable_cave(gs)
    assert cave is not None
    gs.expedition.blockage_cleared = True
    gs.entity_registry.set_position(gs.player_id, Position(*cave["point"]))
    loop = MainLoop(gs, Mock(), False, 2, [0] * 3, [0] * 3, [0] * 3, 0.5, 1, 0.2, 0, 1)
    assert loop.handle_action({"type": "enter"})
    return loop


def test_width_and_isolation() -> None:
    gm = GameMap(30, 16)
    gm.tiles[6, 2:28] = TILE_ID_FLOOR
    gm.tiles[8:14, 6:12] = TILE_ID_FLOOR
    assert passage_tone(gm, (2, 6), "east") == QUIET
    gm.tiles[7, 8] = TILE_ID_FLOOR
    assert passage_tone(gm, (2, 6), "east") == FAINT
    assert passage_tone(gm, (6, 6), "east") == DEEP
    gm.tiles[7, 8] = TILE_ID_WALL
    assert passage_tone(gm, (6, 6), "east") == QUIET


def run(gs: GameState, loop: MainLoop, *commands: str) -> None:
    for command in commands:
        survey_command(gs, command, loop.handle_action)


def test_solo_survey_and_playback(loop: MainLoop) -> None:
    gs = loop.game_state
    kit = gs.expedition.kit
    start = gs.turn_count
    run(
        gs,
        loop,
        "record sound",
        "ring west",
        "listen",
        "note",
        "stop",
        "play sound east",
        "ring east",
        "listen",
        "note",
    )
    assert gs.turn_count == start + 9
    assert kit.procedures == {"sound": ("ring", "listen", "note")}
    assert [(r.direction, r.tone) for r in kit.journal] == [
        ("west", DEEP),
        ("east", QUIET),
        ("east", QUIET),
    ]
    kit.wards = (Ward(arts={"perceive"}),)
    run(gs, loop, "play sound west")
    assert gs.turn_count == start + 9
    assert len(kit.journal) == 3
    assert "blocked_by_ward" in gs.message_log[-2][0]
    assert "step 1 (ring)" in gs.message_log[-1][0]


def test_preemption_and_fading(loop: MainLoop) -> None:
    gs = loop.game_state
    kit = gs.expedition.kit
    kit.procedures["sound"] = ("ring", "listen", "note")
    start = gs.turn_count

    def interrupted(action: dict[str, str]) -> bool:
        acted = loop.handle_action(action)
        gs.entity_registry.set_position(gs.player_id, Position(11, 10))
        return acted

    survey_command(gs, "play sound west", interrupted)
    assert gs.turn_count == start + 1
    assert "before step 2" in gs.message_log[-1][0]
    assert not kit.journal
    run(gs, loop, "listen", "ring west")
    loop.handle_action({"type": "wait"})
    run(gs, loop, "listen", "note")
    assert not kit.journal
    assert gs.turn_count == start + 3


def test_cli_reads_commands_at_fork(
    loop: MainLoop, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tools import play_game

    commands = iter(
        (
            "record probe",
            "ring south",
            "listen",
            "note",
            "stop",
            "play probe west",
            "journal",
            "q",
        )
    )
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    monkeypatch.setattr(
        play_game, "create_gamestate_from_overland", lambda *a, **kw: loop.game_state
    )
    play_game.run_cli_mode(None, 20260604, first_playable=True)
    assert [r.tone for r in loop.game_state.expedition.kit.journal] == [FAINT, DEEP]
    output = capsys.readouterr().out
    assert "south: " + FAINT in output
    assert "west: " + DEEP in output
    assert loop.game_state.expedition.discovery_recorded


def test_gui_dispatches_kit_command(
    loop: MainLoop, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tomllib

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QInputDialog

    from engine.window_manager_modules.input_handler import InputHandler

    config = tomllib.loads(
        (Path(__file__).parents[1] / "config/keybindings.toml").read_text()
    )
    handler = InputHandler(config, Mock())
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("ring west", True))
    event = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier
    )
    assert handler.process_key_event(event, loop.game_state, loop, ["common"])
    assert loop.game_state.expedition.kit.pending is not None


def test_actor_arrives_during_playback(loop: MainLoop) -> None:
    gs = loop.game_state
    kit = gs.expedition.kit
    kit.procedures["probe"] = ("ring", "listen", "note")

    def new_arrival(action: dict[str, str]) -> bool:
        acted = loop.handle_action(action)
        gs.entity_registry.create_entity(10, 10, 65, (255, 255, 255), "cave bat")
        gs.game_map.visible[10, 10] = True
        return acted

    survey_command(gs, "play probe east", new_arrival)
    assert "before step 2 (listen)" in gs.message_log[-1][0]
    assert kit.pending is not None and not kit.journal


def test_saved_geometry_repeats_reading(loop: MainLoop, tmp_path: Path) -> None:
    import polars as pl

    from utils.savegame import load_game_state, save_game_state

    gm = loop.game_state.game_map
    path = tmp_path / "cave.json"
    save_game_state(
        path,
        mobs_df=pl.DataFrame(),
        world_map_data={"tiles": gm.tiles},
        global_state={},
        rng_state={},
    )
    _, terrain, _, _ = load_game_state(path)
    restored = GameMap(gm.width, gm.height)
    restored.tiles[:] = terrain["tiles"]
    for direction in ("north", "east", "south", "west"):
        assert passage_tone(restored, (10, 10), direction) == passage_tone(
            gm, (10, 10), direction
        )
