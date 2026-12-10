"""Page the surface through a fixed-size local coordinate window."""

from __future__ import annotations

import gzip
import hashlib
import os
import re
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import TYPE_CHECKING

import msgpack
import numpy as np
import polars as pl

from game.entities.components import Position
from game.world.exterior_regions import ExteriorRegions
from game.world.game_map import TILE_ID_FLOOR, TILE_ID_WALL, GameMap
from game.world.overland_traversal import human_on_foot_can_enter_map
from game.world.save_diff_journal import SaveDiffJournal
from game.world.surface_chunks import ChunkCoord, chunk_coordinates
from game.world.surface_materializer import (
    SurfaceMaterializer,
    ensure_surface_metadata,
)

if TYPE_CHECKING:
    from game.game_state import GameState
    from game.world.surface_runtime import SurfaceChunkRuntime


class SurfacePages:
    def __init__(self) -> None:
        self.current = (0, 0)
        self._previews: dict[tuple[int, int], SurfaceChunkRuntime] = {}
        self.directory = TemporaryDirectory()
        self.coords: set[tuple[int, int]] = set()
        self.saved: dict[tuple[int, int], tuple[str, Path]] = {}

    def path(self, coord: tuple[int, int]) -> Path:
        if coord in self.saved:
            return self.saved[coord][1]
        return Path(self.directory.name) / f"{coord[0]}_{coord[1]}.gz"

    def record(self, coord: tuple[int, int], data: bytes) -> None:
        dest = Path(self.directory.name) / f"{coord[0]}_{coord[1]}.gz"
        temp = dest.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(dest)
        self.coords.add(coord)
        self.saved.pop(coord, None)
        self._previews.pop(coord, None)

    def record_actor_pages(self, updates: dict[tuple[int, int], bytes]) -> None:
        """Publish all sides of a resident actor transfer after every write succeeds."""
        pending = {}
        try:
            for coord, data in updates.items():
                with NamedTemporaryFile(dir=self.directory.name, delete=False) as tmp:
                    pending[coord] = (hashlib.sha256(data).hexdigest(), Path(tmp.name))
                    tmp.write(data)
        except Exception:
            for _, path in pending.values():
                path.unlink(missing_ok=True)
            raise
        for coord, entry in pending.items():
            previous = self.saved.get(coord)
            self.saved[coord] = entry
            self.coords.add(coord)
            if previous and previous[1].parent == Path(self.directory.name):
                previous[1].unlink(missing_ok=True)

    def checkpoint(self, path: Path) -> list[tuple[tuple[int, int], str]]:
        directory = path.with_name(path.name + ".pages")
        entries = []
        for coord in sorted(self.coords):
            known = self.saved.get(coord)
            if known and known[1].parent == directory and known[1].is_file():
                entries.append((coord, known[0]))
                continue
            data = self.read(coord)
            digest = hashlib.sha256(data).hexdigest()
            directory.mkdir(parents=True, exist_ok=True)
            dest = directory / digest
            with NamedTemporaryFile(dir=directory, delete=False) as tmp:
                try:
                    tmp.write(data)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                    tmp.close()
                    os.replace(tmp.name, dest)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
            if os.name == "posix":
                fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            self.saved[coord] = (digest, dest)
            entries.append((coord, digest))
        return entries

    def attach(self, path: Path, coord: tuple[int, int], digest: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid surface page digest")
        dest = path.with_name(path.name + ".pages") / digest
        if not dest.is_file():
            raise ValueError(f"Missing archived surface page {coord}")
        self.saved[coord] = (digest, dest)
        self.coords.add(coord)

    def read(self, coord: tuple[int, int]) -> bytes:
        data = self.path(coord).read_bytes()
        if (
            coord in self.saved
            and hashlib.sha256(data).hexdigest() != self.saved[coord][0]
        ):
            raise ValueError(f"Corrupt archived surface page {coord}")
        return data

    def _archive_prefix(self, gs: GameState, rt: SurfaceChunkRuntime) -> bytes:
        from game.world.session_save import SEMANTIC_ARRAYS, _encode_array, _map_payload

        gm = rt.game_map
        meta = gm.overland_metadata
        assert meta is not None
        payload = _map_payload(gm)
        if gm is gs.game_map:
            payload["ground_items"] = gs.item_registry.items_df.filter(
                pl.col("location_type") == "ground"
            ).to_dicts()
        data = dict(
            world=payload,
            tiles=_encode_array(rt.base_tiles),
            bases={k: _encode_array(v) for k, v in rt.base_semantics.items()},
            grids={k: _encode_array(getattr(meta, k)) for k in SEMANTIC_ARRAYS},
            flags=(
                None
                if meta.surface_flags_grid is None
                else _encode_array(meta.surface_flags_grid)
            ),
            routes=meta.route_segments,
            contract=meta.starting_contract,
            evidence=meta.evidence_tags,
            transitions=list(meta.transitions.items()),
            affordances=list(meta.affordances.items()),
        )
        packer = msgpack.Packer(default=lambda v: v.item())
        prefix = packer.pack_map_header(len(data) + 1)
        prefix += b"".join(
            packer.pack(key) + packer.pack(value) for key, value in data.items()
        )
        prefix += packer.pack("journals")
        return gzip.compress(prefix, compresslevel=1, mtime=0)

    def archive(
        self, gs: GameState, rt: SurfaceChunkRuntime, *, actors_only: bool = False
    ) -> bytes:
        # The static prefix is immutable while a page is only a simulation preview.
        # Concatenated gzip members decompress to the existing single msgpack map.
        if not actors_only or rt.actor_archive_prefix is None:
            rt.actor_archive_prefix = self._archive_prefix(gs, rt)
        journals = msgpack.packb(
            [j.to_json() for j in rt.journals.values()], default=lambda v: v.item()
        )
        return rt.actor_archive_prefix + gzip.compress(
            journals, compresslevel=1, mtime=0
        )

    def load(
        self, gs: GameState, coord: tuple[int, int], rt: SurfaceChunkRuntime
    ) -> SurfaceChunkRuntime:
        from game.world.session_save import _restore_array, _restore_map
        from game.world.surface_runtime import SurfaceChunkRuntime

        w, h = rt.game_map.width, rt.game_map.height
        gm = GameMap(w, h)
        meta = ensure_surface_metadata(gm)
        if coord in self.coords:
            data = msgpack.unpackb(
                gzip.decompress(self.read(coord)),
                raw=False,
                strict_map_key=False,
            )
            _restore_map(data["world"], gm, gs)
            for k, v in data["grids"].items():
                _restore_array(v, getattr(meta, k))
            flags = data["flags"]
            flag_grid = None
            if flags is not None:
                flag_grid = np.empty((h, w), dtype=flags["dtype"])
                _restore_array(flags, flag_grid)
            gm.overland_metadata = replace(
                meta,
                surface_flags_grid=flag_grid,
                transitions={tuple(k): v for k, v in data["transitions"]},
                affordances={tuple(k): v for k, v in data["affordances"]},
                route_segments=data["routes"],
                starting_contract=data["contract"],
                evidence_tags=data["evidence"],
            )
        else:
            size = rt.chunk_size
            source = SurfaceMaterializer(
                ExteriorRegions(gs.rng_instance.initial_seed, size),
                world_seed=gs.rng_instance.initial_seed,
                chunk_size=size,
            )
            ox, oy = coord[0] * w, coord[1] * h
            for cy in range(oy // size, (oy + h - 1) // size + 1):
                for cx in range(ox // size, (ox + w - 1) // size + 1):
                    chunk = source.materialize_chunk(cx, cy)
                    x, y = cx * size - ox, cy * size - oy
                    dst = np.s_[
                        max(0, y) : min(h, y + size), max(0, x) : min(w, x + size)
                    ]
                    src = np.s_[
                        max(0, -y) : min(size, h - y), max(0, -x) : min(size, w - x)
                    ]
                    gm.tiles[dst] = np.where(
                        chunk.blocked[src], TILE_ID_WALL, TILE_ID_FLOOR
                    )
                    gm.ceiling_map[dst] = chunk.ceiling[src]
                    for field, values in (
                        ("material_grid", chunk.materials),
                        ("hydro_grid", chunk.hydro),
                        ("traversal_class_grid", chunk.traversal),
                        ("movement_cost_grid", chunk.movement_cost),
                        ("wetness_grid", chunk.wetness),
                    ):
                        getattr(meta, field)[dst] = values[src]
        target = SurfaceChunkRuntime(gm, chunk_size=rt.chunk_size)
        if coord in self.coords:
            _restore_array(data["tiles"], target.base_tiles)
            for k, v in data["bases"].items():
                _restore_array(v, target.base_semantics[k])
            for encoded in data["journals"]:
                j = SaveDiffJournal.from_json(encoded)
                target.journals[ChunkCoord(j.cx, j.cy, j.cz)] = j
        target.pages = self
        target.radius = rt.radius
        gm.tiles[:] = TILE_ID_WALL
        return target

    def preview(
        self, gs: GameState, coord: tuple[int, int], rt: SurfaceChunkRuntime
    ) -> SurfaceChunkRuntime:
        cached = self._previews.get(coord)
        if cached is not None:
            return cached
        part = self.load(gs, coord, rt)
        gm = part.game_map
        gm.tiles[:] = part.base_tiles
        for journal in part.journals.values():
            journal.apply_tile_mutations(gm)
        gm.update_tile_transparency()
        if len(self._previews) >= 8:
            self._previews.pop(next(iter(self._previews)))
        self._previews[coord] = part
        return part

    def _attack_across(
        self, gs: GameState, rt: SurfaceChunkRuntime, x: int, y: int
    ) -> bool:
        from engine.action_handler import combat_system
        from game.world.registry_actor_store import EntityRegistryActorStore
        from game.world.surface_window import SurfaceWindow, shifted

        pos = gs.player_position
        assert pos is not None
        ox, oy = min(x, pos.x), min(y, pos.y)
        window = SurfaceWindow(gs, rt, ox, oy, abs(x - pos.x) + 1, abs(y - pos.y) + 1)
        projected = window.gs
        defender = projected.entity_registry.get_blocking_entity_at(x - ox, y - oy)
        if defender is None or defender == gs.player_id:
            return False
        key, original = window.owners[defender]
        part = window.parts[key]
        chunk = chunk_coordinates(
            original["x"], original["y"], chunk_size=rt.chunk_size
        )
        journal = part.journals[chunk]
        before = journal.to_json()
        ground = pl.col("location_type") == "ground"
        original_items = gs.item_registry.items_df
        projected.item_registry.items_df = pl.concat(
            [
                projected.item_registry.items_df,
                original_items.filter(~ground),
            ]
        )
        projected.message_log = list(gs.message_log)
        live = EntityRegistryActorStore(gs.entity_registry)
        player_before = live.snapshot_actor(gs.player_id)
        rng_before = gs.rng_instance.get_state()
        old_ground = part.game_map.ground_items
        try:
            combat_system.handle_melee_attack(gs.player_id, defender, projected)
            journal.pop_entity_snapshot(str(defender))
            if projected.entity_registry.get_position(defender) is not None:
                snap = window.store.snapshot_actor(defender)
                journal.record_entity_snapshot(
                    str(defender),
                    shifted(
                        snap,
                        ox - key[0] * rt.game_map.width,
                        oy - key[1] * rt.game_map.height,
                    ),
                )
            # Ground rows on the attacked tile include any loot dropped by death.
            tile = (pl.col("x") == original["x"]) & (pl.col("y") == original["y"])
            loot = projected.item_registry.items_df.filter(
                ground & (pl.col("x") == x - ox) & (pl.col("y") == y - oy)
            ).with_columns(
                pl.lit(original["x"]).cast(pl.Int16).alias("x"),
                pl.lit(original["y"]).cast(pl.Int16).alias("y"),
            )
            part.game_map.ground_items = pl.concat(
                [
                    (
                        old_ground.filter(~tile)
                        if old_ground is not None
                        else loot.clear()
                    ),
                    loot,
                ]
            )
            player_after = shifted(window.store.snapshot_actor(gs.player_id), ox, oy)
            live.despawn_actor(gs.player_id)
            live.spawn_actor(player_after)
            gs.item_registry.items_df = pl.concat(
                [
                    original_items.filter(ground),
                    projected.item_registry.items_df.filter(~ground),
                ]
            )
            self.record_actor_pages(
                {
                    (self.current[0] + key[0], self.current[1] + key[1]): self.archive(
                        gs, part
                    )
                }
            )
        except Exception:
            part.journals[chunk] = SaveDiffJournal.from_json(before)
            part.game_map.ground_items = old_ground
            part.actor_archive_prefix = None
            if gs.entity_registry.get_position(gs.player_id) is not None:
                live.despawn_actor(gs.player_id)
            live.spawn_actor(player_before)
            gs.item_registry.items_df = original_items
            gs.rng_instance.set_state(rng_before)
            raise
        gs.item_registry._next_item_id = projected.item_registry._next_item_id
        gs.message_log[:] = projected.message_log
        rt.revision += 1
        return True

    def cross(
        self, gs: GameState, rt: SurfaceChunkRuntime, x: int, y: int, max_step: int
    ) -> bool:
        pos = gs.player_position
        assert pos is not None
        from game.systems.movement_system import emit_movement_feedback

        part, lx, ly = self._page_at(gs, rt, x, y)
        if any(
            s["x"] == lx and s["y"] == ly and s.get("blocks_movement")
            for j in part.journals.values()
            for s in j.entity_snapshots.values()
        ):
            return self._attack_across(gs, rt, x, y)
        if not human_on_foot_can_enter_map(part.game_map, lx, ly):
            from engine.action_handler import _tile_type_name

            gs.add_message(
                f"That way is blocked by {_tile_type_name(part.game_map,lx,ly)}.",
                (255, 127, 0),
            )
            return False
        start_h = int(rt.game_map.height_map[pos.y, pos.x])
        end_h = int(part.game_map.height_map[ly, lx])
        if end_h - start_h > max_step:
            gs.add_message("That step is too high.", (255, 127, 0))
            return False
        if start_h - end_h > max_step:
            return self.fall(gs, rt, (x, y, end_h), max_step)
        if not self._move_to_page(gs, rt, x, y):
            return False
        arrived = gs.player_position
        assert arrived is not None
        emit_movement_feedback(gs.player_id, arrived.x, arrived.y, gs)
        return True

    def _page_at(
        self, gs: GameState, rt: SurfaceChunkRuntime, x: int, y: int
    ) -> tuple[SurfaceChunkRuntime, int, int]:
        px, lx = divmod(x, rt.game_map.width)
        py, ly = divmod(y, rt.game_map.height)
        if (px, py) == (0, 0):
            return rt, lx, ly
        coord = self.current[0] + px, self.current[1] + py
        if coord in self.coords:
            self.read(coord)
        return self.preview(gs, coord, rt), lx, ly

    def fall(
        self,
        gs: GameState,
        rt: SurfaceChunkRuntime,
        trigger: tuple[int, int, int],
        max_step: int,
    ) -> bool:
        from engine.action_handler import (
            apply_fall_damage,
            fall_damage_amount,
            resolve_fall_landing,
        )

        pos = gs.player_position
        assert pos is not None
        start_h = int(rt.game_map.height_map[pos.y, pos.x])
        was_visible = bool(rt.game_map.visible[pos.y, pos.x])

        def height_at(tx: int, ty: int) -> int:
            page, px, py = self._page_at(gs, rt, tx, ty)
            return int(page.game_map.height_map[py, px])

        x, y, end_h = resolve_fall_landing(trigger, max_step, height_at)
        distance = start_h - end_h
        hp = gs.entity_registry.get_entity_component(gs.player_id, "hp")
        if (
            hp is not None
            and hp <= fall_damage_amount(distance)
            and fall_damage_amount(distance) > 0
        ):
            gs.add_message("You fall!", (255, 100, 0))
            apply_fall_damage(gs, gs.player_id, distance, was_visible)
            return True
        if rt.game_map.in_bounds(x, y):
            gs.entity_registry.set_position(gs.player_id, Position(x, y))
        elif not self._move_to_page(gs, rt, x, y):
            return False
        gs.add_message("You fall!", (255, 100, 0))
        apply_fall_damage(gs, gs.player_id, distance, was_visible)
        return True

    def _move_to_page(
        self, gs: GameState, rt: SurfaceChunkRuntime, x: int, y: int
    ) -> bool:
        from game.systems.transition import _switch_ground_items, _switch_player_light

        dx, x = divmod(x, rt.game_map.width)
        dy, y = divmod(y, rt.game_map.height)
        coord = (self.current[0] + dx, self.current[1] + dy)
        target = self.load(gs, coord, rt)
        previous = rt.active.copy()
        old_pos = gs.player_position
        assert old_pos is not None
        rt.update(gs, set())
        try:
            self.record(self.current, self.archive(gs, rt))
            gs.game_map = target.game_map
            gs.entity_registry.set_position(gs.player_id, Position(x, y))
            target.update(gs, target.desired(x, y))
        except Exception:
            if gs.game_map is target.game_map:
                target.update(gs, set())
            gs.game_map = rt.game_map
            gs.entity_registry.set_position(gs.player_id, old_pos)
            rt.update(gs, previous)
            raise
        gs.game_map = rt.game_map
        _switch_ground_items(gs, target.game_map)
        _switch_player_light(gs, target.game_map)
        gs.game_map = target.game_map
        gs.surface_runtime = target
        gs.entity_registry.set_position(gs.player_id, Position(x, y))
        self.current = coord
        gs.__dict__.pop("_evidence_coords", None)
        target.revision = rt.revision + 1
        gs.update_fov()
        return True
