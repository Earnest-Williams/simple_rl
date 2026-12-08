"""Time backbone growth through the shaped DataFrame on a fixed set of seeds."""

from __future__ import annotations

import argparse
import os
from contextlib import redirect_stdout
from time import perf_counter

import numpy as np
from scipy.ndimage import label
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from Dungeon.core import CaveGenerator
from Dungeon.processor import process_backbone_graph
from Dungeon.shaper import generate_shaped_cave
from game.world.game_map import TILE_ID_FLOOR
from utils.game_rng import GameRNG
from utils.shaped_map import shaped_dataframe_to_game_map


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nodes", type=int, default=80)
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 42, 123, 20260604])
    args = parser.parse_args()
    print(
        "seed nodes grow_s process_s shape_s total_s floor_tiles cardinal_regions walk_regions"
    )
    for seed in args.seeds:
        with open(os.devnull, "w") as sink, redirect_stdout(sink):
            rng = GameRNG(seed=seed, metrics=False)
            start = perf_counter()
            generator = CaveGenerator(max_nodes=args.nodes, max_depth=50, rng=rng)
            generator.grow()
            grown = perf_counter()
            nodes, by_id = process_backbone_graph(
                {"nodes": [n.to_dict() for n in generator.nodes]}
            )
            processed = perf_counter()
            frame = generate_shaped_cave(nodes, by_id, rng=rng, ca_iterations=8)
            end = perf_counter()
            if frame is None or frame.is_empty():
                raise RuntimeError(f"Empty map for seed {seed}")
            game_map, _ = shaped_dataframe_to_game_map(frame)
        floors = game_map.tiles == TILE_ID_FLOOR
        heights = game_map.height_map.astype(np.int32)
        indices = np.full(floors.shape, -1, dtype=np.int32)
        cells = int(floors.sum())
        indices[floors] = np.arange(cells)
        horiz = floors[:, :-1] & floors[:, 1:] & (np.abs(np.diff(heights, axis=1)) <= 1)
        vert = floors[:-1] & floors[1:] & (np.abs(np.diff(heights, axis=0)) <= 1)
        a = np.concatenate((indices[:, :-1][horiz], indices[:-1][vert]))
        b = np.concatenate((indices[:, 1:][horiz], indices[1:][vert]))
        graph = coo_matrix((np.ones(a.size, dtype=bool), (a, b)), shape=(cells, cells))
        regions = connected_components(graph, directed=False, return_labels=False)
        print(
            seed,
            len(nodes),
            f"{grown-start:.3f} {processed-grown:.3f} {end-processed:.3f} {end-start:.3f}",
            cells,
            label(floors)[1],
            regions,
            flush=True,
        )


if __name__ == "__main__":
    main()
