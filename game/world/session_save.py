"""Versioned first-playable expedition checkpoint using the shared save format."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Final

import numpy as np
import polars as pl

from game.entities.components import Position
from game.expedition.state import ExpeditionState
from game.game_state import GameState
from game.world.game_map import GameMap
from game.world.registry_actor_store import EntityRegistryActorStore
from game.world.save_diff_journal import SaveDiffJournal
from game.world.surface_chunks import ChunkCoord
from utils.savegame import load_game_state, save_game_state

MAP_ARRAYS: Final[tuple[str, ...]] = (
    "tiles",
    "height_map",
    "ceiling_map",
    "explored",
    "memory_intensity",
    "memory_strength",
    "last_seen_time",
    "memory_fade_mask",
    "light_channel_mask",
)
SEMANTIC_ARRAYS: Final[tuple[str, ...]] = (
    "material_grid",
    "biome_grid",
    "hydro_grid",
    "wetness_grid",
    "movement_cost_grid",
    "traversal_class_grid",
)


def _encode_array(array: np.ndarray) -> dict[str, object]:
    return {
        "dtype": array.dtype.str,
        "shape": list(array.shape),
        "data": array.tobytes(),
    }


def _restore_array(payload: dict[str, object], target: np.ndarray) -> None:
    if payload["dtype"] != target.dtype.str or payload["shape"] != list(target.shape):
        raise ValueError("Checkpoint array shape or dtype mismatch")
    data = payload["data"]
    if not isinstance(data, bytes) or len(data) != target.nbytes:
        raise ValueError("Checkpoint array byte count mismatch")
    target[:] = np.frombuffer(data, dtype=target.dtype).reshape(target.shape)


def _map_payload(game_map: GameMap) -> dict[str, object]:
    return {
        "width": game_map.width,
        "height": game_map.height,
        "arrays": {name: _encode_array(getattr(game_map, name)) for name in MAP_ARRAYS},
        "transitions": game_map.vertical_transitions,
        "story_hooks": game_map.story_hooks,
        "ground_items": (
            None if game_map.ground_items is None else game_map.ground_items.to_dicts()
        ),
    }


def _restore_map(payload: dict[str, Any], game_map: GameMap, gs: GameState) -> None:
    for name in MAP_ARRAYS:
        _restore_array(payload["arrays"][name], getattr(game_map, name))
    game_map.vertical_transitions = payload["transitions"]
    game_map.story_hooks = payload["story_hooks"]
    rows = payload["ground_items"]
    game_map.ground_items = (
        None
        if rows is None
        else pl.DataFrame(rows, schema=gs.item_registry.items_df.schema)
    )
    game_map.update_tile_transparency()


def save_expedition(gs: GameState, path: Path) -> None:
    surface = gs.overland_map_backup or gs.game_map
    metadata = surface.overland_metadata
    if metadata is None:
        raise ValueError("Expedition checkpoint requires a surface map")
    active = next(
        (key for key, cave in gs.cave_maps.items() if cave is gs.game_map), None
    )
    actors = EntityRegistryActorStore(gs.entity_registry)
    expedition = asdict(gs.expedition) if gs.expedition is not None else None
    if expedition is not None:
        expedition["discovery_ids"] = sorted(expedition["discovery_ids"])
    runtime = gs.surface_runtime
    surface_state = None
    if runtime is not None:
        runtime.capture_active()
        surface_state = {
            "chunk_size": runtime.chunk_size,
            "radius": runtime.radius,
            "page": runtime.pages.current,
            "page_index": runtime.pages.checkpoint(path),
            "base_tiles": _encode_array(runtime.base_tiles),
            "base_semantics": {
                key: _encode_array(values)
                for key, values in runtime.base_semantics.items()
            },
            "active": [tuple(coord) for coord in sorted(runtime.active)],
            "journals": [
                journal.to_json() for _, journal in sorted(runtime.journals.items())
            ],
        }
    path.parent.mkdir(parents=True, exist_ok=True)
    save_game_state(
        path,
        mobs_df=pl.DataFrame({"reserved": []}),
        world_map_data={
            "surface": _map_payload(surface),
            "surface_runtime": surface_state,
            "semantic": {
                name: _encode_array(getattr(metadata, name)) for name in SEMANTIC_ARRAYS
            },
            "route_segments": metadata.route_segments,
            "starting_contract": metadata.starting_contract,
            "caves": [
                {"key": key, "map": _map_payload(cave)}
                for key, cave in sorted(gs.cave_maps.items())
            ],
        },
        global_state={
            "format": "expedition-v1",
            "world_seed": gs.rng_instance.initial_seed,
            "active_cave": active,
            "return_position": (
                tuple(gs.overland_player_pos_backup)
                if gs.overland_player_pos_backup
                else None
            ),
            "player_id": gs.player_id,
            "actors": [
                actors.snapshot_actor(actor_id)
                for actor_id in actors.active_actor_ids()
            ],
            "items": gs.item_registry.items_df.to_dicts(),
            "item_templates": gs.item_registry.item_templates,
            "item_next_id": gs.item_registry._next_item_id,
            "expedition": expedition,
            "evidence": getattr(gs, "discovered_evidence", {}),
            "turn": gs.turn_count,
            "player_fuel": gs.player_fuel,
            "player_max_fuel": gs.player_max_fuel,
            "hydro_state": int(gs.hydro_state),
            "entity_next_id": gs.entity_registry._next_entity_id,
        },
        rng_state={"json": json.dumps(gs.rng_instance.get_state())},
    )


def restore_expedition(gs: GameState, path: Path) -> None:
    _, world, state, rng = load_game_state(path)
    if state.get("format") != "expedition-v1":
        raise ValueError("Not a supported expedition checkpoint")
    if state["world_seed"] != gs.rng_instance.initial_seed:
        raise ValueError("Checkpoint belongs to another world seed")
    surface = gs.game_map
    metadata = surface.overland_metadata
    if metadata is None:
        raise ValueError("Expedition checkpoint requires a surface map")
    from game.items.registry import ItemRegistry

    gs.item_registry = ItemRegistry(state["item_templates"])
    runtime_state = world.get("surface_runtime")
    if runtime_state is not None:
        runtime = gs.surface_runtime
        if runtime is None or runtime.chunk_size != runtime_state["chunk_size"]:
            raise ValueError("Surface checkpoint chunk size mismatch")
        runtime.radius = int(runtime_state.get("radius", 1))
        if not 1 <= runtime.radius <= 4:
            raise ValueError("Invalid surface residency radius")
        runtime.pages.current = tuple(runtime_state.get("page", (0, 0)))
        for coord, data in runtime_state.get("archives", []):
            runtime.pages.record(tuple(coord), data)
        for coord, digest in runtime_state.get("page_index", []):
            runtime.pages.attach(path, tuple(coord), digest)
        if runtime.pages.current != (0, 0):
            metadata.transitions.clear()
            metadata.affordances.clear()
            metadata.evidence_tags.clear()
            metadata = replace(metadata, surface_flags_grid=None)
            surface.overland_metadata = metadata
        runtime.active = {ChunkCoord(*coord) for coord in runtime_state["active"]}
        _restore_array(runtime_state["base_tiles"], runtime.base_tiles)
        for key, values in runtime.base_semantics.items():
            _restore_array(runtime_state["base_semantics"][key], values)
        runtime.journals.clear()
        for encoded in runtime_state["journals"]:
            journal = SaveDiffJournal.from_json(encoded)
            runtime.journals[ChunkCoord(journal.cx, journal.cy, journal.cz)] = journal
    _restore_map(world["surface"], surface, gs)
    for name in SEMANTIC_ARRAYS:
        _restore_array(world["semantic"][name], getattr(metadata, name))
    metadata.route_segments[:] = world["route_segments"]
    metadata.starting_contract.clear()
    metadata.starting_contract.update(world["starting_contract"])
    for entry in world["caves"]:
        payload = entry["map"]
        cave = GameMap(payload["width"], payload["height"])
        _restore_map(payload, cave, gs)
        gs.cave_maps[tuple(entry["key"])] = cave
    active = state["active_cave"]
    if active is not None:
        gs.overland_map_backup = surface
        gs.overland_player_pos_backup = Position(*state["return_position"])
        gs.game_map = gs.cave_maps[tuple(active)]
        player_light = gs.light_sources.pop(gs.player_light_index)
        gs.light_sources = gs.game_map.light_sources
        gs.player_light_index = len(gs.light_sources)
        gs.light_sources.append(player_light)
    store = EntityRegistryActorStore(gs.entity_registry)
    for actor_id in store.active_actor_ids():
        store.despawn_actor(actor_id)
    gs.entity_registry.ensure_occupancy_shape(gs.game_map.width, gs.game_map.height)
    for snapshot in state["actors"]:
        store.spawn_actor(snapshot)
    gs.player_id = state["player_id"]
    gs.item_registry.items_df = pl.DataFrame(
        state["items"], schema=gs.item_registry.items_df.schema
    )
    gs.item_registry._next_item_id = state["item_next_id"]
    expedition = state["expedition"]
    if expedition is not None:
        expedition["discovery_ids"] = set(expedition["discovery_ids"])
        gs.expedition = ExpeditionState(**expedition)
    gs.discovered_evidence = state["evidence"]
    gs.turn_count = state["turn"]
    gs.player_fuel = state.get("player_fuel", gs.player_fuel)
    gs.player_max_fuel = state.get("player_max_fuel", gs.player_max_fuel)
    from worldgen.overland.schema import HydroState

    gs.hydro_state = HydroState(state.get("hydro_state", int(gs.hydro_state)))
    gs.entity_registry._next_entity_id = max(
        gs.entity_registry._next_entity_id, state.get("entity_next_id", 0)
    )
    gs.rng_instance.set_state(json.loads(rng["json"]))
    gs._ensure_perception_arrays()
    gs.update_fov()
