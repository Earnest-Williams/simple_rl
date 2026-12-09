from __future__ import annotations

from pathlib import Path

import numpy as np

from game.entities.components import Position
from game.expedition.resolvers import resolve_starting_contract
from game.systems.transition import enter_cave_at, exit_cave
from game.world.session_save import restore_expedition, save_expedition
from tools.play_game import create_gamestate_from_overland


def test_checkpoint_while_underground_and_revisit(tmp_path: Path) -> None:
    seed = 20260604
    gs = create_gamestate_from_overland(seed, first_playable=True)
    assert gs.expedition is not None
    gs.expedition.blockage_cleared = True
    x, y = resolve_starting_contract(gs)["cave_refs"][0]["point"]
    gs.entity_registry.set_position(gs.player_id, Position(x, y))
    assert enter_cave_at(gs, x, y)
    gs.game_map.explored[0, 0] = True
    gs.game_map.height_map[0, 0] = 77
    gs.expedition.discovery_ids.add("test-discovery")
    # Use a template present in the saved registry.
    gs.item_registry.item_templates["marker"] = {"name": "marker"}
    pos = gs.player_position
    assert pos is not None
    marker = gs.item_registry.create_item("marker", x=pos.x, y=pos.y)
    assert marker is not None
    path = tmp_path / "world.json"
    save_expedition(gs, path)
    restored = create_gamestate_from_overland(seed, first_playable=True)
    restore_expedition(restored, path)
    assert restored.player_position == pos
    assert restored.expedition is not None
    assert "test-discovery" in restored.expedition.discovery_ids
    assert np.array_equal(restored.game_map.tiles, gs.game_map.tiles)
    assert restored.game_map.explored[0, 0]
    assert restored.game_map.height_map[0, 0] == 77
    assert restored.item_registry.get_items_at(pos.x, pos.y).height == 1
    assert exit_cave(restored)
    assert restored.item_registry.items_df.is_empty()
    assert enter_cave_at(restored, x, y)
    assert restored.game_map.height_map[0, 0] == 77
    assert restored.item_registry.get_items_at(pos.x, pos.y).height == 1
    assert exit_cave(restored)
    save_expedition(restored, path)
    reopened = create_gamestate_from_overland(seed, first_playable=True)
    restore_expedition(reopened, path)
    assert enter_cave_at(reopened, x, y)
    assert reopened.game_map.height_map[0, 0] == 77
    assert reopened.item_registry.get_items_at(pos.x, pos.y).height == 1
