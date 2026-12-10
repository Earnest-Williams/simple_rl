from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.action_handler import process_player_action
from game.entities.components import Position
from game.game_state import GameState
from game.world.game_map import TILE_ID_FLOOR, TILE_ID_WALL, GameMap
from game.world.registry_actor_store import EntityRegistryActorStore
from game.world.session_save import restore_expedition, save_expedition
from game.world.surface_chunks import ChunkCoord
from game.world.surface_materializer import ensure_surface_metadata
from game.world.surface_runtime import SurfaceChunkRuntime


def _surface_state() -> GameState:
    game_map = GameMap(32, 16)
    game_map.tiles[:] = TILE_ID_FLOOR
    game_map.update_tile_transparency()
    gs = GameState(
        existing_map=game_map,
        player_start_pos=(7, 3),
        player_glyph=64,
        player_start_hp=100,
        player_fov_radius=4,
        item_templates={},
        entity_templates={},
        effect_definitions={},
        rng_seed=1,
        ai_config={},
        memory_fade_config={},
        enable_sound=False,
        enable_ai=False,
    )
    ensure_surface_metadata(game_map)
    runtime = SurfaceChunkRuntime(game_map, chunk_size=4)
    gs.surface_runtime = runtime
    runtime.initialize(gs)
    return gs


def test_surface_movement_dehydrates_and_rehydrates(tmp_path: Path) -> None:
    gs = _surface_state()
    game_map = gs.game_map
    runtime = gs.surface_runtime
    assert runtime is not None
    west = ChunkCoord(0, 0, 0)
    assert west in runtime.active
    assert len(runtime.active) == 6
    store = EntityRegistryActorStore(gs.entity_registry)
    actor_id = 0x80000042
    store.spawn_actor(
        {
            "actor_id": actor_id,
            "x": 1,
            "y": 2,
            "name": "deer",
            "glyph": 65,
            "color_fg_r": 1,
            "color_fg_g": 2,
            "color_fg_b": 3,
            "blocks_movement": True,
            "hp": 5,
            "max_hp": 8,
            "template_id": "deer",
            "behavior": "forage",
            "move_every": 2,
        }
    )
    game_map.tiles[1, 1] = TILE_ID_WALL
    assert process_player_action({"type": "move", "dx": 1, "dy": 0}, gs, 1)
    assert gs.player_position == Position(8, 3)
    assert west not in runtime.active
    assert gs.entity_registry.index_of_entity(actor_id) is None
    assert runtime.journals[west].has_entity_snapshot(str(actor_id))
    assert game_map.tiles[2, 1] == TILE_ID_WALL
    path = tmp_path / "surface.json"
    save_expedition(gs, path)
    gs = _surface_state()
    restore_expedition(gs, path)
    game_map = gs.game_map
    runtime = gs.surface_runtime
    assert runtime is not None
    assert gs.player_position == Position(8, 3)
    assert west not in runtime.active
    assert gs.entity_registry.index_of_entity(actor_id) is None
    assert runtime.journals[west].has_entity_snapshot(str(actor_id))
    assert process_player_action({"type": "move", "dx": -1, "dy": 0}, gs, 1)
    assert west in runtime.active
    assert gs.entity_registry.get_position(actor_id) == Position(1, 2)
    assert not runtime.journals[west].has_entity_snapshot(str(actor_id))
    assert game_map.tiles[1, 1] == TILE_ID_WALL
    assert game_map.tiles[2, 1] == TILE_ID_FLOOR


def test_boundary_failure_restores_old_authority() -> None:
    game_map = GameMap(32, 16)
    game_map.tiles[:] = TILE_ID_FLOOR
    game_map.update_tile_transparency()
    gs = GameState(
        existing_map=game_map,
        player_start_pos=(7, 3),
        player_glyph=64,
        player_start_hp=100,
        player_fov_radius=4,
        item_templates={},
        entity_templates={},
        effect_definitions={},
        rng_seed=1,
        ai_config={},
        memory_fade_config={},
        enable_sound=False,
        enable_ai=False,
    )
    runtime = SurfaceChunkRuntime(game_map, chunk_size=4)
    gs.surface_runtime = runtime
    runtime.initialize(gs)
    current = runtime.active.copy()
    west = ChunkCoord(0, 0, 0)
    east = ChunkCoord(3, 0, 0)
    old_tiles = game_map.tiles.copy()
    store = EntityRegistryActorStore(gs.entity_registry)
    actor_id = 0x80000042
    store.spawn_actor(
        {
            "actor_id": actor_id,
            "x": 1,
            "y": 2,
            "name": "deer",
            "glyph": 65,
            "color_fg_r": 1,
            "color_fg_g": 2,
            "color_fg_b": 3,
            "blocks_movement": True,
            "hp": 5,
            "max_hp": 8,
            "template_id": "deer",
            "behavior": "forage",
            "move_every": 2,
        }
    )
    from game.world.save_diff_journal import SaveDiffJournal

    broken = SaveDiffJournal(*east)
    broken.record_tile_mutation(12, 1, 99999)
    runtime.journals[east] = broken
    assert not process_player_action({"type": "move", "dx": 1, "dy": 0}, gs, 1)
    assert gs.player_position == Position(7, 3)
    assert runtime.active == current
    assert gs.entity_registry.get_position(actor_id) == Position(1, 2)
    assert not runtime.journals[west].has_entity_snapshot(str(actor_id))
    assert (game_map.tiles == old_tiles).all()
    assert runtime.journals[east].tile_mutations[(12, 1)] == 99999


def test_turn_cost_expands_and_contracts_residency() -> None:
    gs = _surface_state()
    runtime = gs.surface_runtime
    assert runtime is not None
    original = runtime.active.copy()
    for _ in range(32):
        runtime.record_turn_duration(gs, 0.005)
    assert runtime.radius == 2
    assert original < runtime.active
    for _ in range(32):
        runtime.record_turn_duration(gs, 0.030)
    assert runtime.radius == 1
    assert runtime.active == original


def test_cross_negative_world_edge_save_and_return(tmp_path: Path) -> None:
    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(0, 3))
    rt.follow_player(gs)
    gs.game_map.height_map[3, 0] = 1
    assert process_player_action({"type": "move", "dx": -1, "dy": 0}, gs, 1)
    assert gs.surface_runtime.pages.current == (-1, 0)
    assert gs.player_position == Position(31, 3)
    path = tmp_path / "outside.json"
    save_expedition(gs, path)
    gs = _surface_state()
    restore_expedition(gs, path)
    assert gs.surface_runtime.pages.current == (-1, 0)
    assert process_player_action({"type": "move", "dx": 1, "dy": 0}, gs, 1)
    assert gs.surface_runtime.pages.current == (0, 0)
    assert gs.player_position == Position(0, 3)
    assert gs.game_map.height_map[3, 0] == 1


def test_stream_positive_diagonal_and_reject_corrupt_return(tmp_path: Path) -> None:
    import pytest

    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(31, 15))
    rt.follow_player(gs)
    assert process_player_action({"type": "move", "dx": 1, "dy": 1}, gs, 1)
    assert gs.player_position == Position(0, 0)
    assert gs.surface_runtime.pages.current == (1, 1)
    path = tmp_path / "outside.json"
    save_expedition(gs, path)
    page = next((tmp_path / "outside.json.pages").iterdir())
    page.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="Corrupt archived surface page"):
        process_player_action({"type": "move", "dx": -1, "dy": -1}, gs, 1)
    assert gs.player_position == Position(0, 0)
    assert gs.surface_runtime.pages.current == (1, 1)


def test_neighbor_visible_and_actor_steps_across_page(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from game.world.surface_window import SurfaceWindow

    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(0, 3))
    rt.follow_player(gs)
    west = rt.pages.preview(gs, (-1, 0), rt)
    west.base_tiles[4, 31] = TILE_ID_FLOOR
    west.game_map.tiles[4, 31] = TILE_ID_FLOOR
    actor = 0x80000042
    EntityRegistryActorStore(gs.entity_registry).spawn_actor(
        dict(
            actor_id=actor,
            x=0,
            y=4,
            name="guard",
            glyph=65,
            color_fg_r=1,
            color_fg_g=2,
            color_fg_b=3,
            blocks_movement=True,
            hp=5,
            max_hp=8,
            template_id="guard",
            behavior="anchor_leash",
            home_x=-1,
            home_y=4,
            leash_radius=0,
        )
    )
    import pytest

    from tools.play_game import print_viewport

    with monkeypatch.context() as patch:

        def fail_write(updates: dict) -> None:
            raise OSError("disk full")

        patch.setattr(rt.pages, "record_actor_pages", fail_write)
        with pytest.raises(OSError, match="disk full"):
            gs.advance_turn()
    assert gs.entity_registry.get_position(actor) == Position(0, 4)
    assert not any(j.has_entity_snapshot(str(actor)) for j in west.journals.values())
    gs.advance_turn()
    assert gs.entity_registry.get_position(actor) is None
    view = SurfaceWindow(gs, rt, -3, 0, 7, 7)
    assert view.gs.entity_registry.get_position(actor) == Position(2, 4)
    assert view.gs.player_position == Position(3, 3)
    assert view.gs.game_map.visible[4, 2]
    print_viewport(gs, radius_x=3, radius_y=3)
    assert "A" in capsys.readouterr().out
    save_expedition(gs, tmp_path / "world")
    fresh = _surface_state()
    restore_expedition(fresh, tmp_path / "world")
    assert fresh.surface_runtime is not None
    view = SurfaceWindow(fresh, fresh.surface_runtime, -3, 0, 7, 7)
    assert view.gs.entity_registry.get_position(actor) == Position(2, 4)
    # The resident now returns toward a home tile on the player's page.
    west = fresh.surface_runtime.pages.preview(fresh, (-1, 0), fresh.surface_runtime)
    journal = next(
        j for j in west.journals.values() if j.has_entity_snapshot(str(actor))
    )
    snapshot = journal.entity_snapshots[str(actor)]
    snapshot["home_x"] = 32
    journal.record_entity_snapshot(str(actor), snapshot)
    fresh.advance_turn()
    assert fresh.entity_registry.get_position(actor) == Position(0, 4)
    assert not journal.has_entity_snapshot(str(actor))


def test_page_seam_respects_opaque_wall() -> None:
    from game.world.surface_window import SurfaceWindow

    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(1, 3))
    rt.follow_player(gs)
    west = rt.pages.preview(gs, (-1, 0), rt)
    west.game_map.tiles[3, 31] = TILE_ID_FLOOR
    gs.game_map.tiles[:, 0] = TILE_ID_WALL
    view = SurfaceWindow(gs, rt, -3, 0, 7, 7)
    assert not view.gs.game_map.visible[3, 2]
    gs.game_map.tiles[3, 0] = TILE_ID_FLOOR
    view = SurfaceWindow(gs, rt, -3, 0, 7, 7)
    assert view.gs.game_map.visible[3, 2]


def _guard(actor: int, x: int, y: int, **extra: Any) -> dict[str, Any]:
    return dict(
        actor_id=actor,
        x=x,
        y=y,
        name="guard",
        glyph=65,
        color_fg_r=1,
        color_fg_g=2,
        color_fg_b=3,
        blocks_movement=True,
        hp=50,
        max_hp=50,
        template_id="guard",
        **extra,
    )


def test_seam_melee_matches_local() -> None:
    actor = 0x80000042
    results = []
    for seam in (False, True):
        gs = _surface_state()
        rt = gs.surface_runtime
        assert rt is not None
        gs.entity_registry.set_position(gs.player_id, Position(0 if seam else 1, 3))
        rt.follow_player(gs)
        if seam:
            west = rt.pages.preview(gs, (-1, 0), rt)
            journal = west._journal(ChunkCoord(7, 0, 0))
            journal.record_entity_snapshot(str(actor), _guard(actor, 31, 3))
        else:
            EntityRegistryActorStore(gs.entity_registry).spawn_actor(
                _guard(actor, 0, 3)
            )
        assert process_player_action({"type": "move", "dx": -1, "dy": 0}, gs, 1)
        assert gs.player_position == Position(0 if seam else 1, 3)
        if seam:
            hp = journal.entity_snapshots[str(actor)]["hp"]
        else:
            hp = gs.entity_registry.get_entity_component(actor, "hp")
        results.append(hp)
    assert results[0] == results[1]


def test_simulation_radius_not_visibility_radius() -> None:
    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.fov_radius = 1
    gs.entity_registry.set_position(gs.player_id, Position(4, 7))
    rt.follow_player(gs)
    actor = 0x80000042
    EntityRegistryActorStore(gs.entity_registry).spawn_actor(
        _guard(
            actor, 5, 10, behavior="anchor_leash", home_x=4, home_y=10, leash_radius=0
        )
    )
    gs.advance_turn()
    assert gs.entity_registry.get_position(actor) == Position(4, 10)
    gs.entity_registry.set_position(gs.player_id, Position(0, 7))
    rt.follow_player(gs)
    store = EntityRegistryActorStore(gs.entity_registry)
    store.despawn_actor(actor)
    store.spawn_actor(
        _guard(
            actor, 4, 10, behavior="anchor_leash", home_x=3, home_y=10, leash_radius=0
        )
    )
    gs.advance_turn()
    assert gs.entity_registry.get_position(actor) == Position(3, 10)


def test_seam_fall_matches_local() -> None:
    results = []
    for seam in (False, True):
        gs = _surface_state()
        rt = gs.surface_runtime
        assert rt is not None
        start = 0 if seam else 1
        gs.entity_registry.set_position(gs.player_id, Position(start, 3))
        rt.follow_player(gs)
        gs.game_map.height_map[3, start] = 9
        if seam:
            west = rt.pages.preview(gs, (-1, 0), rt)
            west.base_tiles[3, 31] = TILE_ID_FLOOR
            west.game_map.tiles[3, 31] = TILE_ID_FLOOR
            west.game_map.height_map[3:5, 31] = 0
            rt.pages.record((-1, 0), rt.pages.archive(gs, west))
        else:
            gs.game_map.height_map[3:5, 0] = 0
        assert process_player_action({"type": "move", "dx": -1, "dy": 0}, gs, 1)
        assert gs.player_position == Position(31 if seam else 0, 3)
        results.append(gs.entity_registry.get_entity_component(gs.player_id, "hp"))
    assert results == [88, 88]


def test_seam_kill_is_persisted(tmp_path: Path) -> None:
    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(0, 3))
    gs.entity_registry.set_entity_component(gs.player_id, "strength", 100)
    rt.follow_player(gs)
    west = rt.pages.preview(gs, (-1, 0), rt)
    actor = 0x80000042
    journal = west._journal(ChunkCoord(7, 0, 0))
    guard = _guard(actor, 31, 3)
    guard.update(hp=1, xp_reward=10)
    journal.record_entity_snapshot(str(actor), guard)
    assert process_player_action({"type": "move", "dx": -1, "dy": 0}, gs, 1)
    assert not journal.has_entity_snapshot(str(actor))
    assert gs.player_position == Position(0, 3)
    assert gs.entity_registry.get_entity_component(gs.player_id, "xp") == 10
    save_expedition(gs, tmp_path / "world")
    fresh = _surface_state()
    restore_expedition(fresh, tmp_path / "world")
    assert fresh.surface_runtime is not None
    west = fresh.surface_runtime.pages.preview(fresh, (-1, 0), fresh.surface_runtime)
    assert not any(j.has_entity_snapshot(str(actor)) for j in west.journals.values())


def test_fall_started_locally_can_land_on_neighbor_page() -> None:
    gs = _surface_state()
    rt = gs.surface_runtime
    assert rt is not None
    gs.entity_registry.set_position(gs.player_id, Position(7, 14))
    rt.follow_player(gs)
    gs.game_map.height_map[14, 7] = 9
    gs.game_map.height_map[15, 7] = 5
    south = rt.pages.preview(gs, (0, 1), rt)
    south.game_map.height_map[0:2, 7] = 0
    rt.pages.record((0, 1), rt.pages.archive(gs, south))
    assert process_player_action({"type": "move", "dx": 0, "dy": 1}, gs, 1)
    assert gs.player_position == Position(7, 0)
    assert rt.pages.current == (0, 1)
    assert gs.entity_registry.get_entity_component(gs.player_id, "hp") == 88
