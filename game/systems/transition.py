from collections.abc import Mapping
from hashlib import sha256

import numpy as np
import polars as pl
import structlog

from Dungeon import core, processor, shaper
from game.entities.components import Position
from game.game_state import GameState
from game.world.game_map import TILE_ID_FLOOR, GameMap
from utils.game_rng import GameRNG
from utils.shaped_map import shaped_dataframe_to_game_map

log = structlog.get_logger()


def _find_cave_entry_point_near(
    gs: GameState, x: int, y: int
) -> tuple[int, int] | None:
    from game.expedition.resolvers import resolve_cave_metadata_at

    for dx, dy in (
        (0, 0),
        (-1, 0),
        (1, 0),
        (0, -1),
        (0, 1),
        (-1, -1),
        (-1, 1),
        (1, -1),
        (1, 1),
    ):
        nx = x + dx
        ny = y + dy
        if resolve_cave_metadata_at(gs, nx, ny):
            return nx, ny
    return None


def generate_cave_map(
    world_seed: int, x: int, y: int, metadata: Mapping[str, object]
) -> GameMap:
    seed = int.from_bytes(
        sha256(f"{world_seed}:cave:v1:{x}:{y}".encode()).digest()[:4], "big"
    )
    rng = GameRNG(seed=seed)
    payload = dict(metadata)
    generator = core.CaveGenerator(
        max_nodes=80, max_depth=30, rng=rng, transition_payload=payload
    )
    generator.grow()
    nodes, node_map = processor.process_backbone_graph(
        {"nodes": [node.to_dict() for node in generator.nodes]}
    )
    frame = shaper.generate_shaped_cave(
        nodes, node_map, rng, transition_payload=payload, save_debug_images=False
    )
    if frame is None or frame.is_empty():
        raise ValueError("Cave generation produced no tiles")
    game_map, (ox, oy) = shaped_dataframe_to_game_map(frame)
    ys, xs = np.nonzero(game_map.tiles == TILE_ID_FLOOR)
    if not len(xs):
        raise ValueError("Cave generation produced no walkable tiles")
    nearest = int(np.argmin((xs + ox) ** 2 + (ys + oy) ** 2))
    game_map.vertical_transitions.append(
        {"type": "exit_to_overland", "x": int(xs[nearest]), "y": int(ys[nearest])}
    )
    return game_map


def _switch_ground_items(gs: GameState, target: GameMap) -> None:
    registry = gs.item_registry
    ground = pl.col("location_type") == "ground"
    gs.game_map.ground_items = registry.items_df.filter(ground)
    carried = registry.items_df.filter(~ground)
    if target.ground_items is None:
        registry.items_df = carried
    else:
        registry.items_df = pl.concat([carried, target.ground_items])
        target.ground_items = None


def _switch_player_light(gs: GameState, target: GameMap) -> None:
    light = gs.light_sources.pop(gs.player_light_index)
    gs.light_sources = target.light_sources
    gs.player_light_index = len(gs.light_sources)
    gs.light_sources.append(light)


def enter_cave_at(gs: GameState, x: int, y: int) -> bool:
    from game.expedition.resolvers import resolve_cave_metadata_at

    metadata = resolve_cave_metadata_at(gs, x, y)
    if not metadata:
        gs.add_message("There is no cave entrance here.", (150, 150, 150))
        return False

    expedition = getattr(gs, "expedition", None)
    if expedition is not None and not expedition.blockage_cleared:
        gs.add_message(
            "The blocked road must be cleared before the expedition can enter the cave.",
            (255, 200, 120),
        )
        return False

    surface_metadata = gs.game_map.overland_metadata
    payload = dict(metadata)
    if surface_metadata is not None:
        transitions = surface_metadata.transitions.get((x, y), [])
        if transitions:
            payload.update(transitions[0])
    metadata = payload

    cave_type = metadata.get("cave_type", "cave")
    seasonal_state = metadata.get("seasonal_state", "unknown season")
    flow_group = metadata.get("flow_group", "unknown")

    if getattr(gs, "overland_map_backup", None) is not None:
        return False

    if gs.surface_runtime is None and len(
        gs.entity_registry.active_non_player_indices(gs.player_id)
    ):
        gs.add_message(
            "Cannot transition with other active actors yet.", (255, 100, 100)
        )
        return False

    key = (x, y)
    new_map = gs.cave_maps.get(key)
    if new_map is None:
        try:
            new_map = generate_cave_map(gs.rng_instance.initial_seed, x, y, metadata)
        except Exception as exc:
            log.exception("Cave generation failed", error=str(exc))
            gs.add_message("Unable to enter this cave.", (255, 100, 100))
            return False
        gs.cave_maps[key] = new_map
    exit_point = new_map.vertical_transitions[0]
    spawn_x, spawn_y = int(exit_point["x"]), int(exit_point["y"])

    if gs.surface_runtime is not None:
        try:
            gs.surface_runtime.update(gs, set())
        except (ValueError, TypeError) as exc:
            gs.add_message(f"Unable to suspend surface: {exc}")
            return False

    gs.add_message(
        f"Cave entered: {cave_type}, {seasonal_state} flow group {flow_group}.",
        (100, 255, 100),
    )

    # Backup overland state
    gs.overland_map_backup = gs.game_map
    gs.overland_player_pos_backup = gs.player_position

    _switch_ground_items(gs, new_map)
    _switch_player_light(gs, new_map)

    # Switch map in GameState
    gs.game_map = new_map
    gs._map_width = new_map.width
    gs._map_height = new_map.height
    gs.zone_manager.map_width = new_map.width
    gs.zone_manager.map_height = new_map.height
    gs.entity_registry.ensure_occupancy_shape(new_map.width, new_map.height)
    gs.entity_registry.rebuild_occupancy()
    gs._ensure_perception_arrays()

    gs.entity_registry.set_position(gs.player_id, Position(spawn_x, spawn_y))

    if hasattr(gs, "expedition") and gs.expedition:
        gs.expedition.cave_entered = True

    gs.update_fov()

    return True


def enter_cave_near(gs: GameState, x: int, y: int) -> bool:
    entry_point = _find_cave_entry_point_near(gs, x, y)
    if entry_point is None:
        gs.add_message("There is no cave entrance here.", (150, 150, 150))
        return False
    return enter_cave_at(gs, entry_point[0], entry_point[1])


def exit_cave(gs: GameState) -> bool:
    player_pos = gs.player_position
    if not player_pos:
        return False

    px, py = player_pos
    is_exit = False
    for transition in gs.game_map.vertical_transitions:
        if (
            transition.get("type") == "exit_to_overland"
            and transition.get("x") == px
            and transition.get("y") == py
        ):
            is_exit = True
            break

    if not is_exit:
        gs.add_message("There is no exit here.", (150, 150, 150))
        return False

    if gs.overland_map_backup is None or gs.overland_player_pos_backup is None:
        gs.add_message("Cannot find overland map to return to.", (255, 0, 0))
        return False

    if len(gs.entity_registry.active_non_player_indices(gs.player_id)):
        gs.add_message(
            "Cannot transition with other active actors yet.", (255, 100, 100)
        )
        return False

    gs.add_message("You return to the surface.", (100, 255, 100))

    # Restore overland state
    new_map = gs.overland_map_backup
    old_pos = gs.overland_player_pos_backup
    _switch_ground_items(gs, new_map)
    _switch_player_light(gs, new_map)

    gs.game_map = new_map
    gs._map_width = new_map.width
    gs._map_height = new_map.height
    gs.zone_manager.map_width = new_map.width
    gs.zone_manager.map_height = new_map.height
    gs.entity_registry.ensure_occupancy_shape(new_map.width, new_map.height)
    gs.entity_registry.rebuild_occupancy()
    gs._ensure_perception_arrays()

    gs.entity_registry.set_position(gs.player_id, old_pos)

    # Clear backups
    gs.overland_map_backup = None
    gs.overland_player_pos_backup = None
    if gs.surface_runtime is not None:
        gs.surface_runtime.follow_player(gs)

    gs.update_fov()

    return True
