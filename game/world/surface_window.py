"""A player-relative surface window shared by presentation and resident behavior."""

from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING, Any

import polars as pl

from game.entities.registry import EntityRegistry
from game.world.game_map import GameMap
from game.world.registry_actor_store import EntityRegistryActorStore
from game.world.surface_chunks import chunk_coordinates
from game.world.surface_context import SurfaceContext
from game.world.surface_materializer import ensure_surface_metadata
from game.world.surface_population import run_surface_turn

if TYPE_CHECKING:
    from game.game_state import GameState
    from game.world.surface_runtime import SurfaceChunkRuntime


def shifted(snapshot: dict[str, Any], dx: int, dy: int) -> dict[str, Any]:
    out = snapshot.copy()
    for x, y in (("x", "y"), ("home_x", "home_y")):
        if x in out and y in out:
            out[x] += dx
            out[y] += dy
    return out


class SurfaceWindow:
    def __init__(
        self,
        gs: GameState,
        rt: SurfaceChunkRuntime,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> None:
        from game.world.session_save import MAP_ARRAYS, SEMANTIC_ARRAYS

        self.x, self.y = x, y
        self.rt = rt
        self.parts = {}
        self.owners = {}
        self.gs = copy(gs)
        gm = self.gs.game_map = GameMap(width, height)
        meta = ensure_surface_metadata(gm)
        self.gs.surface_runtime = None
        self.gs.surface_view_origin = (x, y)
        self.gs.surface_view_source = gs
        self.gs.entity_registry = EntityRegistry()
        self.gs.entity_registry.ensure_occupancy_shape(width, height)
        self.store = EntityRegistryActorStore(self.gs.entity_registry)
        self.gs.item_registry = copy(gs.item_registry)
        items = []
        w, h = rt.game_map.width, rt.game_map.height
        for py in range(y // h, (y + height - 1) // h + 1):
            for px in range(x // w, (x + width - 1) // w + 1):
                key = (px, py)
                coord = (rt.pages.current[0] + px, rt.pages.current[1] + py)
                local = key == (0, 0)
                part = rt if local else rt.pages.preview(gs, coord, rt)
                self.parts[key] = part
                source = part.game_map
                source_meta = source.overland_metadata
                if source_meta is None:
                    raise ValueError("Surface window requires overland metadata")
                dx, dy = px * w - x, py * h - y
                sx, sy = max(0, -dx), max(0, -dy)
                ex, ey = min(w, width - dx), min(h, height - dy)
                src = (slice(sy, ey), slice(sx, ex))
                dst = (slice(sy + dy, ey + dy), slice(sx + dx, ex + dx))
                for name in MAP_ARRAYS:
                    getattr(gm, name)[dst] = getattr(source, name)[src]
                for name in SEMANTIC_ARRAYS:
                    getattr(meta, name)[dst] = getattr(source_meta, name)[
                        src
                    ]
                meta.affordances.update(
                    {
                        (ax + dx, ay + dy): rows
                        for (
                            ax,
                            ay,
                        ), rows in source_meta.affordances.items()
                        if sx <= ax < ex and sy <= ay < ey
                    }
                )
                frame = gs.item_registry.items_df if local else source.ground_items
                if frame is not None:
                    items.append(
                        frame.filter(
                            (pl.col("location_type") == "ground")
                            & pl.col("x").is_between(sx, ex - 1)
                            & pl.col("y").is_between(sy, ey - 1)
                        ).with_columns(pl.col("x") + dx, pl.col("y") + dy)
                    )
                if local:
                    store = EntityRegistryActorStore(gs.entity_registry)
                    snapshots = [
                        store.snapshot_actor(i)
                        for i in store.active_actor_ids_in_rect(sx, sy, ex, ey)
                    ]
                else:
                    snapshots = [
                        s
                        for j in part.journals.values()
                        for s in j.entity_snapshots.values()
                        if sx <= s["x"] < ex and sy <= s["y"] < ey
                    ]
                for snap in snapshots:
                    self.owners[snap["actor_id"]] = (key, snap)
                    self.store.spawn_actor(shifted(snap, dx, dy))
        self.gs.item_registry.items_df = (
            pl.concat(items) if items else gs.item_registry.items_df.clear()
        )
        gm.update_tile_transparency()
        pos = self.gs.player_position
        if pos is not None:
            if gs.first_playable_lights_on:
                gm.visible.fill(True)
            else:
                gm.compute_fov(pos.x, pos.y, gs.fov_radius)
            gm.explored |= gm.visible
        self.gs.light_sources = [copy(light) for light in gs.light_sources]
        for light in self.gs.light_sources:
            light.x -= x
            light.y -= y
        self.gs._map_width, self.gs._map_height = width, height

    def step(self, gs: GameState) -> None:
        rt = self.rt
        live = EntityRegistryActorStore(gs.entity_registry)
        run_surface_turn(self.store, SurfaceContext(self.gs.game_map), gs.turn_count)
        w, h = rt.game_map.width, rt.game_map.height
        dirty = set()
        from game.world.save_diff_journal import SaveDiffJournal
        from game.world.surface_chunks import ChunkCoord

        originals = {}
        moved = []

        def preserve(page: tuple[int, int], chunk: ChunkCoord) -> None:
            if (page, chunk) not in originals:
                journal = self.parts[page].journals.get(chunk)
                originals[page, chunk] = (
                    journal.to_json() if journal is not None else None
                )

        try:
            for actor_id, (old, orig) in self.owners.items():
                pos = self.gs.entity_registry.get_position(actor_id)
                if pos is None:
                    raise ValueError(f"Surface actor {actor_id} lost its position")
                px, lx = divmod(pos.x + self.x, w)
                py, ly = divmod(pos.y + self.y, h)
                new = px, py
                if (old, orig["x"], orig["y"]) == (new, lx, ly):
                    continue
                moved.append(actor_id)
                if old == new == (0, 0):
                    live.move_actor(actor_id, lx, ly)
                    continue
                if old == (0, 0):
                    live.despawn_actor(actor_id)
                else:
                    chunk = chunk_coordinates(
                        orig["x"], orig["y"], chunk_size=rt.chunk_size
                    )
                    preserve(old, chunk)
                    self.parts[old].journals[chunk].pop_entity_snapshot(str(actor_id))
                    dirty.add(old)
                snap = shifted(orig, (old[0] - px) * w, (old[1] - py) * h)
                snap.update(x=lx, y=ly)
                if new == (0, 0):
                    live.spawn_actor(snap)
                else:
                    chunk = chunk_coordinates(lx, ly, chunk_size=rt.chunk_size)
                    preserve(new, chunk)
                    self.parts[new]._journal(chunk).record_entity_snapshot(
                        str(actor_id), snap
                    )
                    dirty.add(new)
            records = {
                (rt.pages.current[0] + px, rt.pages.current[1] + py): rt.pages.archive(
                    gs, self.parts[px, py]
                )
                for px, py in dirty
            }
            rt.pages.record_actor_pages(records)
        except Exception:
            for (page, chunk), original in originals.items():
                if original is None:
                    self.parts[page].journals.pop(chunk, None)
                else:
                    self.parts[page].journals[chunk] = SaveDiffJournal.from_json(
                        original
                    )
            for actor_id in moved:
                if gs.entity_registry.get_position(actor_id) is not None:
                    live.despawn_actor(actor_id)
            for actor_id in moved:
                page, snapshot = self.owners[actor_id]
                if page == (0, 0):
                    live.spawn_actor(snapshot)
            raise
