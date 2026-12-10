"""Movement-owned fixed-radius surface residency on the finite regional map."""

from __future__ import annotations

from tempfile import TemporaryFile
from typing import TYPE_CHECKING, Final

import numpy as np

from game.world.game_map import TILE_ID_WALL, GameMap
from game.world.lod_hydration import ChunkHydrationManager
from game.world.registry_actor_store import EntityRegistryActorStore
from game.world.save_diff_journal import SaveDiffJournal
from game.world.surface_chunks import DEFAULT_CHUNK_SIZE, ChunkCoord, chunk_coordinates
from game.world.surface_context import SurfaceContext
from game.world.surface_pages import SurfacePages

if TYPE_CHECKING:
    from game.game_state import GameState

SEMANTIC_FIELDS: Final[dict[str, str]] = {
    "material": "material_grid",
    "traversal": "traversal_class_grid",
    "movement_cost": "movement_cost_grid",
    "wetness": "wetness_grid",
    "hydro": "hydro_grid",
}


class SurfaceChunkRuntime:
    """Keep global coordinates stable; only the 3x3 neighborhood is live.

    The finite region is the immutable terrain source, separate from the
    mutable runtime tiles. Inactive terrain is masked out of gameplay.
    Journals are checkpointed with the expedition, not independently of
    its ECS state, so a save cannot retain two authorities for one actor.
    """

    def __init__(
        self, game_map: GameMap, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> None:
        if chunk_size < 1:
            raise ValueError("chunk size must be positive")
        self.game_map = game_map
        self.chunk_size = chunk_size
        # The generated harbor region is immutable. Keep its baseline on
        # disk so the live map does not require a second region-sized copy.
        self._baseline_file = TemporaryFile()
        self._baseline: dict[str, np.memmap] = {}
        self.store_baseline("tiles", game_map.tiles)
        metadata = game_map.overland_metadata
        if metadata is not None:
            for key, field in SEMANTIC_FIELDS.items():
                self.store_baseline(key, getattr(metadata, field))
        self.radius = 1
        self.pages = SurfacePages()
        self._turn_seconds = 0.0
        self._sample_count = 0
        self.revision = 0
        self.active: set[ChunkCoord] = set()
        self.journals: dict[ChunkCoord, SaveDiffJournal] = {}
        self.actor_archive_prefix: bytes | None = None

    def store_baseline(self, key: str, values: np.ndarray) -> None:
        if key in self._baseline:
            self._baseline[key][:] = values
            return
        offset = self._baseline_file.seek(0, 2)
        self._baseline_file.truncate(offset + values.nbytes)
        mapped = np.memmap(
            self._baseline_file,
            dtype=values.dtype,
            mode="r+",
            offset=offset,
            shape=values.shape,
        )
        mapped[:] = values
        self._baseline[key] = mapped

    @property
    def base_tiles(self) -> np.ndarray:
        return self._baseline["tiles"]

    @property
    def base_semantics(self) -> dict[str, np.ndarray]:
        return {key: values for key, values in self._baseline.items() if key != "tiles"}

    def _slice(self, chunk: ChunkCoord) -> tuple[slice, slice]:
        size = self.chunk_size
        return (
            slice(chunk.cy * size, min((chunk.cy + 1) * size, self.game_map.height)),
            slice(chunk.cx * size, min((chunk.cx + 1) * size, self.game_map.width)),
        )

    def desired(self, x: int, y: int) -> set[ChunkCoord]:
        center = chunk_coordinates(x, y, chunk_size=self.chunk_size)
        return {
            ChunkCoord(cx, cy, 0)
            for cy in range(center.cy - self.radius, center.cy + self.radius + 1)
            for cx in range(center.cx - self.radius, center.cx + self.radius + 1)
            if 0 <= cx * self.chunk_size < self.game_map.width
            and 0 <= cy * self.chunk_size < self.game_map.height
        }

    def record_turn_duration(self, gs: GameState, seconds: float) -> None:
        """Adjust the residency radius after a window of surface turns."""
        if gs.game_map is not self.game_map or not self.active:
            return
        self._turn_seconds += seconds
        self._sample_count += 1
        if self._sample_count < 32:
            return
        average = self._turn_seconds / self._sample_count
        self._turn_seconds = 0.0
        self._sample_count = 0
        step = 1 if average < 0.010 else -1 if average > 0.025 else 0
        radius = min(4, max(1, self.radius + step))
        pos = gs.player_position
        if pos is None or radius == self.radius:
            return
        previous = self.radius
        self.radius = radius
        desired = self.desired(pos.x, pos.y)
        # Delay contraction around actors. Visibility, hearing and active
        # interactions can all reach beyond the proposed smaller window.
        store = EntityRegistryActorStore(gs.entity_registry)
        for coord in self.active - desired:
            rows, cols = self._slice(coord)
            if store.active_actor_ids_in_rect(
                cols.start, rows.start, cols.stop, rows.stop
            ):
                self.radius = previous
                return
        try:
            self.update(gs, desired)
        except (ValueError, TypeError):
            self.radius = previous
            return
        gs.update_fov()

    def _journal(self, coord: ChunkCoord) -> SaveDiffJournal:
        if coord not in self.journals:
            self.journals[coord] = SaveDiffJournal(*coord)
        return self.journals[coord]

    def _capture(self, coord: ChunkCoord) -> None:
        journal = self._journal(coord)
        rows, cols = self._slice(coord)
        tiles = self.game_map.tiles[rows, cols]
        changed = tiles != self.base_tiles[rows, cols]
        metadata = self.game_map.overland_metadata
        semantic: dict[str, np.ndarray] = {}
        if metadata is not None:
            for key, field in SEMANTIC_FIELDS.items():
                values = getattr(metadata, field)[rows, cols]
                semantic[key] = values
                changed |= values != self.base_semantics[key][rows, cols]
        for gx, gy in journal.tile_mutations:
            lx, ly = gx - coord.cx * self.chunk_size, gy - coord.cy * self.chunk_size
            if 0 <= ly < changed.shape[0] and 0 <= lx < changed.shape[1]:
                changed[ly, lx] = True
        ys, xs = np.nonzero(changed)
        for y, x in zip(ys, xs, strict=True):
            gx, gy = (
                int(x) + coord.cx * self.chunk_size,
                int(y) + coord.cy * self.chunk_size,
            )
            overrides = {key: values[y, x].item() for key, values in semantic.items()}
            journal.record_tile_mutation(gx, gy, int(tiles[y, x]), **overrides)

    def active_mask(self) -> np.ndarray:
        mask = np.zeros(self.game_map.tiles.shape, dtype=bool)
        for coord in self.active:
            mask[self._slice(coord)] = True
        return mask

    def capture_active(self) -> None:
        for coord in sorted(self.active):
            self._capture(coord)

    def update(self, gs: GameState, desired: set[ChunkCoord]) -> None:
        if gs.game_map is not self.game_map:
            return
        leaving = self.active - desired
        arriving = desired - self.active
        if not leaving and not arriving:
            return
        store = EntityRegistryActorStore(gs.entity_registry)
        manager = ChunkHydrationManager(
            store, chunk_size=self.chunk_size, context=SurfaceContext(self.game_map)
        )
        # Snapshot only affected chunks and their outgoing actors. This is
        # a boundary operation, not a per-tile or per-turn copy.
        outgoing = {}
        for coord in sorted(leaving):
            rows, cols = self._slice(coord)
            for actor_id in store.active_actor_ids_in_rect(
                cols.start, rows.start, cols.stop, rows.stop
            ):
                if actor_id == gs.player_id:
                    continue
                if not store.can_dehydrate_actor(actor_id):
                    raise ValueError(f"Cannot evict non-surface actor {actor_id}")
                outgoing[actor_id] = store.snapshot_actor(actor_id)
        affected = leaving | arriving
        old_active = self.active.copy()
        old_journals = {
            coord: self.journals[coord].to_json()
            for coord in affected
            if coord in self.journals
        }
        old_ids = set(store.active_actor_ids())
        metadata = self.game_map.overland_metadata
        old_tiles = {
            coord: self.game_map.tiles[self._slice(coord)].copy() for coord in affected
        }
        old_semantics = (
            {
                coord: {
                    key: getattr(metadata, field)[self._slice(coord)].copy()
                    for key, field in SEMANTIC_FIELDS.items()
                }
                for coord in affected
            }
            if metadata is not None
            else {}
        )
        try:
            for coord in sorted(leaving):
                self._capture(coord)
                manager.dehydrate_chunk_entities(self._journal(coord), *coord)
                self.game_map.tiles[self._slice(coord)] = TILE_ID_WALL
                self.active.remove(coord)
            for coord in sorted(arriving):
                region = self._slice(coord)
                self.game_map.tiles[region] = self.base_tiles[region]
                if metadata is not None:
                    for key, field in SEMANTIC_FIELDS.items():
                        getattr(metadata, field)[region] = self.base_semantics[key][
                            region
                        ]
                journal = self._journal(coord)
                for x, y in journal.tile_mutations:
                    if chunk_coordinates(
                        x, y, chunk_size=self.chunk_size
                    ) != coord or not (
                        0 <= x < self.game_map.width and 0 <= y < self.game_map.height
                    ):
                        raise ValueError(f"Tile mutation outside chunk {coord}")
                journal.apply_tile_mutations(self.game_map)
                manager.hydrate_chunk_entities(self._journal(coord), *coord)
                self.active.add(coord)
        except Exception:
            for actor_id in set(store.active_actor_ids()) - old_ids:
                store.despawn_actor(actor_id)
            active_ids = set(store.active_actor_ids())
            for actor_id, snapshot in outgoing.items():
                if actor_id not in active_ids:
                    store.spawn_actor(snapshot)
            for coord in affected:
                region = self._slice(coord)
                self.game_map.tiles[region] = old_tiles[coord]
                if metadata is not None:
                    for key, field in SEMANTIC_FIELDS.items():
                        getattr(metadata, field)[region] = old_semantics[coord][key]
                if coord in old_journals:
                    self.journals[coord] = SaveDiffJournal.from_json(
                        old_journals[coord]
                    )
                else:
                    self.journals.pop(coord, None)
            self.active = old_active
            self.game_map.update_tile_transparency()
            gs.entity_registry.rebuild_occupancy()
            raise
        self.game_map.update_tile_transparency()
        self.revision += 1

    def initialize(self, gs: GameState) -> None:
        pos = gs.player_position
        if pos is None:
            raise ValueError("Missing surface player")
        self.game_map.tiles[:] = TILE_ID_WALL
        self.update(gs, self.desired(pos.x, pos.y))

    def follow_player(self, gs: GameState) -> None:
        pos = gs.player_position
        if pos is not None:
            self.update(gs, self.desired(pos.x, pos.y))
