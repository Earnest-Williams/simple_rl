from __future__ import annotations

from pathlib import Path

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
