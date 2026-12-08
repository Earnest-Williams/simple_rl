from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from scipy.ndimage import label

from common.constants import Material
from Dungeon.processor import process_backbone_graph
from Dungeon.shaper import (
    create_map_dataframe,
    generate_shaped_cave,
    initialize_cave_grid,
    repair_connectivity,
)
from game.world.game_map import TILE_ID_FLOOR
from utils.game_rng import GameRNG
from utils.shaped_map import shaped_dataframe_to_game_map


def test_detour_preserves_barriers_and_existing_tiles() -> None:
    grid = np.zeros((11, 17), dtype=np.int16)
    grid[3:8, 1:5] = grid[3:8, 12:16] = Material.CAVE_FLOOR
    grid[1:10, 8] = Material.CLIFF_EDGE
    grid[5, 8] = Material.DOOR_CLOSED
    grid[5, 3], grid[5, 13] = Material.SHAFT_OPENING, Material.DOOR_OPEN
    depths = np.where(grid != 0, 4.0, np.nan)
    types = (grid != 0).astype(np.uint8)
    result, depth, kind = repair_connectivity(
        grid, depths, types, min_component_cells=1, corridor_radius_cells=0
    )
    np.testing.assert_array_equal(result[grid != 0], grid[grid != 0])
    added = (result != 0) & (grid == 0)
    assert added.any() and np.isfinite(depth[added]).all() and (kind[added] == 1).all()
    frame = create_map_dataframe(result, depth, kind, (0, 0), GameRNG(seed=1))
    assert frame is not None
    walk = frame.filter(frame["material_id"] == int(Material.DOOR_CLOSED))["walkable"]
    assert walk.to_list() == [False]
    assert (
        label(
            np.isin(
                result,
                [Material.CAVE_FLOOR, Material.SHAFT_OPENING, Material.DOOR_OPEN],
            )
        )[1]
        == 1
    )


def test_closed_partition_stays_closed() -> None:
    grid = np.zeros((7, 9), dtype=np.int16)
    grid[:, 4] = Material.DOOR_CLOSED
    grid[2:5, 1:3] = grid[2:5, 6:8] = Material.CAVE_FLOOR
    result, _, _ = repair_connectivity(grid, np.zeros_like(grid, dtype=float), grid)
    np.testing.assert_array_equal(result, grid)


def test_linked_branch_rasterizes_the_shortcut() -> None:
    points = [(0, 0), (0, 24), (24, 24), (24, 0)]
    nodes: list[dict[str, Any]] = [
        dict(id=i, x=x, y=y, depth_m=0.0, parent_id=i - 1 if i else None)
        for i, (x, y) in enumerate(points)
    ]
    by_id = {n["id"]: n for n in nodes}
    before, _, _, origin = initialize_cave_grid(nodes, by_id, GameRNG(seed=9))
    nodes[-1]["linked_node_id"] = 0
    after, _, _, _ = initialize_cave_grid(nodes, by_id, GameRNG(seed=9))
    assert before is not None and after is not None
    assert before[-origin[1], 12 - origin[0]] == Material.SOLID_ROCK
    assert np.all(after[-origin[1], -origin[0] : 25 - origin[0]] == Material.CAVE_FLOOR)


@pytest.mark.parametrize("feature", [None, "big_room:pocket", "big_room:pillar_hall"])
def test_single_node_landforms_survive_smoothing(
    feature: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    node: dict[str, Any] = dict(
        id=0, x=0, y=0, depth_m=12.0, children_ids=[], feature=feature
    )
    nodes, by_id = process_backbone_graph({"nodes": [node]})
    frame = generate_shaped_cave(nodes, by_id, GameRNG(seed=3))
    assert frame is not None
    gm, _ = shaped_dataframe_to_game_map(frame)
    walkable = gm.tiles == TILE_ID_FLOOR
    assert label(walkable)[1] == 1
    assert np.all(gm.ceiling_map[walkable] > gm.height_map[walkable])
    if feature == "big_room:pillar_hall":
        assert frame.height > 600 and frame["height"].to_numpy().max() >= 9.0
        mask = np.zeros((gm.height + 2, gm.width + 2), dtype=bool)
        y, x = frame["y"].to_numpy().astype(int), frame["x"].to_numpy().astype(int)
        mask[1 + y - y.min(), 1 + x - x.min()] = True
        assert label(~mask)[1] >= 3
    else:
        assert 4 <= frame.height < 100


def test_loaded_cave_allows_cardinal_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from Dungeon.core import CaveGenerator

    monkeypatch.chdir(tmp_path)

    def generate() -> pl.DataFrame:
        rng = GameRNG(seed=42)
        cave = CaveGenerator(max_nodes=40, max_depth=15, rng=rng)
        cave.grow()
        nodes, by_id = process_backbone_graph(
            {"nodes": [n.to_dict() for n in cave.nodes]}
        )
        frame = generate_shaped_cave(nodes, by_id, rng)
        assert frame is not None
        return frame

    frame = generate()
    assert frame.equals(generate())
    gm, _ = shaped_dataframe_to_game_map(frame)
    walkable = gm.tiles == TILE_ID_FLOOR
    assert label(walkable)[1] == 1
    assert np.all(gm.ceiling_map[walkable] > gm.height_map[walkable])
    for mask, heights in [(walkable, gm.height_map), (walkable.T, gm.height_map.T)]:
        neighbors = mask[1:] & mask[:-1]
        assert (np.abs(np.diff(heights, axis=0))[neighbors] <= 1).all()


def test_legacy_maps_keep_their_height_convention() -> None:
    frame = pl.DataFrame(
        dict(
            x=[0],
            y=[0],
            material_id=[int(Material.CAVE_FLOOR)],
            floor_depth=[12.5],
            height=[4.0],
            ceiling_depth=[8.5],
        )
    )
    gm, _ = shaped_dataframe_to_game_map(frame)
    assert gm.height_map[0, 0] == 4
    assert gm.ceiling_map[0, 0] == 8


def test_convergence_link_survives_processing() -> None:
    from Dungeon.core import CaveGenerator

    cave = CaveGenerator(max_nodes=400, max_depth=50, rng=GameRNG(seed=42))
    cave.grow()
    expected = {
        n.id: n.linked_node_id for n in cave.nodes if n.linked_node_id is not None
    }
    assert expected
    _, by_id = process_backbone_graph({"nodes": [n.to_dict() for n in cave.nodes]})
    assert all(
        by_id[i]["linked_node_id"] == target and target in by_id
        for i, target in expected.items()
    )
