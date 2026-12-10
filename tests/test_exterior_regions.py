from common.constants import Material
from game.world.exterior_regions import ExteriorRegions
from game.world.surface_materializer import SurfaceFeatureKind, SurfaceMaterializer


def test_ruin_crosses_chunks_at_negative_coordinates() -> None:
    regions = ExteriorRegions(27, 8)
    chunks = [(cx, cy) for cx in range(-48, 0) for cy in range(8, 12)]
    ruins = [
        p
        for cx, cy in chunks
        for p in regions.promises_for_chunk(cx, cy)
        if p.kind == SurfaceFeatureKind.RUIN
    ]
    assert ruins
    ruin = ruins[0]
    generator = SurfaceMaterializer(regions, world_seed=27, chunk_size=8)
    for x in (ruin.anchor_x + 5, ruin.anchor_x + 13):
        y = ruin.anchor_y + 5
        assert ruin in regions.promises_for_chunk(x // 8, y // 8)
        chunk = generator.materialize_chunk(x // 8, y // 8)
        assert chunk.materials[y % 8, x % 8] == Material.RUIN_FLOOR
