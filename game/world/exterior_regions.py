"""Reproducible regional terrain and former settlements outside the harbor."""

from __future__ import annotations

from common.constants import Material
from game.world.surface_chunks import derive_chunk_seed
from game.world.surface_materializer import (
    InMemoryPromiseSource,
    RegionalPromise,
    SurfaceFeatureKind,
)


class ExteriorRegions:
    """Place features in global tile coordinates, independent of page arrival order."""

    def __init__(self, seed: int, chunk_size: int) -> None:
        self.seed = seed
        self.chunk_size = chunk_size
        self.span = max(128, chunk_size * 4)

    def _seed(self, rx: int, ry: int) -> int:
        return derive_chunk_seed(
            self.seed, rx, ry, 0, content_version=1, generation_version=2
        )

    def base_material_for_chunk(self, cx: int, cy: int) -> Material:
        rx = cx * self.chunk_size // self.span
        ry = cy * self.chunk_size // self.span
        terrain = (Material.GRASS, Material.HEATH, Material.MOSS, Material.GRAVEL)
        return terrain[self._seed(rx, ry) % len(terrain)]

    def promises_for_chunk(self, cx: int, cy: int) -> list[RegionalPromise]:
        size, span = self.chunk_size, self.span
        x, y = cx * size, cy * size
        promises: list[RegionalPromise] = []
        # Each region owns its half-open tile rectangle. The last chunk
        # can overlap two regions when chunk size does not divide span.
        for ry in range(y // span, (y + size - 1) // span + 1):
            for rx in range(x // span, (x + size - 1) // span + 1):
                seed = self._seed(rx, ry)
                left, top = rx * span, ry * span
                road_y = top + span // 2
                site_x = left + span // 4 + ((seed >> 8) % (span // 4))
                promises.append(
                    RegionalPromise(
                        SurfaceFeatureKind.ROAD,
                        left,
                        road_y,
                        waypoints=((left, road_y), (left + span - 1, road_y)),
                    )
                )
                promises.append(
                    RegionalPromise(
                        SurfaceFeatureKind.FOREST, left + span // 8, top + span // 8
                    )
                )
                if seed % 3:
                    footprint = (30 + size - 1) // size
                    promises.append(
                        RegionalPromise(
                            SurfaceFeatureKind.RUIN,
                            site_x,
                            road_y + 2,
                            footprint_chunks=(footprint, footprint),
                        )
                    )
                else:
                    promises.append(
                        RegionalPromise(SurfaceFeatureKind.SPRING, site_x, road_y + 6)
                    )
        return InMemoryPromiseSource(promises, chunk_size=size).promises_for_chunk(
            cx, cy
        )
