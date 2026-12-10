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
from game.world.surface_chunks import ChunkCoord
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

    def archive(self, gs: GameState, rt: SurfaceChunkRuntime) -> bytes:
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
            journals=[j.to_json() for j in rt.journals.values()],
        )
        return gzip.compress(
            msgpack.packb(data, default=lambda v: v.item()), compresslevel=1, mtime=0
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

    def cross(
        self, gs: GameState, rt: SurfaceChunkRuntime, x: int, y: int, max_step: int
    ) -> bool:
        from game.systems.transition import _switch_ground_items, _switch_player_light

        pos = gs.player_position
        assert pos is not None
        dx, x = divmod(x, rt.game_map.width)
        dy, y = divmod(y, rt.game_map.height)
        coord = (self.current[0] + dx, self.current[1] + dy)
        target = self.load(gs, coord, rt)
        previous = rt.active.copy()
        rt.update(gs, set())
        try:
            self.record(self.current, self.archive(gs, rt))
            gs.game_map = target.game_map
            target.update(gs, target.desired(x, y))
            too_high = (
                int(gs.game_map.height_map[y, x])
                - int(rt.game_map.height_map[pos.y, pos.x])
                > max_step
            )
            if (
                too_high
                or not human_on_foot_can_enter_map(gs.game_map, x, y)
                or gs.entity_registry.get_blocking_entity_at(x, y)
                not in (
                    None,
                    gs.player_id,
                )
            ):
                target.update(gs, set())
                gs.game_map = rt.game_map
                rt.update(gs, previous)
                return False
        except Exception:
            if gs.game_map is target.game_map:
                target.update(gs, set())
            gs.game_map = rt.game_map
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
        gs.update_fov()
        return True
