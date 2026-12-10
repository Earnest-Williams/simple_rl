"""Measure resident movement inside a page versus across its seam."""

from __future__ import annotations

import argparse
import statistics
import time

import structlog

from game.game_state import GameState
from game.world.game_map import TILE_ID_FLOOR, GameMap
from game.world.registry_actor_store import EntityRegistryActorStore
from game.world.surface_chunks import chunk_coordinates
from game.world.surface_materializer import ensure_surface_metadata
from game.world.surface_runtime import SurfaceChunkRuntime


def measure(seam: bool, turns: int, size: int) -> tuple[float, float, int]:
    gm = GameMap(size, size)
    gm.tiles.fill(TILE_ID_FLOOR)
    gs = GameState(
        existing_map=gm,
        player_start_pos=(0 if seam else size // 2, size // 2),
        player_glyph=64,
        player_start_hp=100,
        player_fov_radius=8,
        item_templates={},
        entity_templates={},
        effect_definitions={},
        rng_seed=1,
        ai_config={},
        memory_fade_config={},
        enable_ai=False,
        enable_sound=False,
    )
    ensure_surface_metadata(gm)
    rt = SurfaceChunkRuntime(gm, chunk_size=16)
    gs.surface_runtime = rt
    rt.initialize(gs)
    west = rt.pages.preview(gs, (-1, 0), rt) if seam else None
    if west is not None:
        west.game_map.tiles.fill(TILE_ID_FLOOR)
        west.base_tiles.fill(TILE_ID_FLOOR)
    store = EntityRegistryActorStore(gs.entity_registry)
    for i in range(8):
        x = i + 2 if not seam or i < 4 else size - 12 + i
        if not seam:
            x += size // 2
        y = size // 2 + i
        actor_id = 0x80000042 + i
        snap = dict(
            actor_id=actor_id,
            x=x,
            y=y,
            name="resident",
            glyph=65,
            color_fg_r=1,
            color_fg_g=2,
            color_fg_b=3,
            blocks_movement=True,
            hp=5,
            max_hp=5,
            template_id="resident",
            behavior="wander",
        )
        if west is not None and i >= 4:
            west._journal(
                chunk_coordinates(x, y, chunk_size=16)
            ).record_entity_snapshot(str(actor_id), snap)
        else:
            store.spawn_actor(snap)
    writes = 0
    record = rt.pages.record_actor_pages

    def counted(updates: dict[tuple[int, int], bytes]) -> None:
        nonlocal writes
        writes += len(updates)
        record(updates)

    rt.pages.record_actor_pages = counted
    for _ in range(5):
        gs.advance_turn()
    writes = 0
    samples: list[float] = []
    for _ in range(turns):
        start = time.perf_counter()
        gs.advance_turn()
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples), sorted(samples)[int(0.95 * (turns - 1))], writes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=50)
    parser.add_argument("--size", type=int, default=128)
    args = parser.parse_args()
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(50))
    for seam in (False, True):
        median, p95, writes = measure(seam, args.turns, args.size)
        print(
            f"{'seam' if seam else 'interior'}: median={median:.2f}ms p95={p95:.2f}ms page_writes={writes}"
        )


if __name__ == "__main__":
    main()
