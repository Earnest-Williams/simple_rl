# Savegame serialization

[utils/savegame.py](../utils/savegame.py) reads and writes one snapshot supplied by its caller. The file contains a Polars mob table encoded as base64 Arrow IPC, world map data, global state, RNG state and a schema version. The caller supplies the game-specific restoration logic.

```python
from utils.savegame import load_game_state, save_game_state

save_game_state(path, mobs_df=mobs, world_map_data=world,
                global_state=state, rng_state=rng.get_state())
mobs, world, state, rng_state = load_game_state(path)
rng.set_state(rng_state)
```

NumPy arrays carry their dtype and shape. Tuples and bytes have explicit markers, while ordinary lists remain lists. The writer accepts `compress_ipc=True` for the table payload. The loader compares schema major versions and checks the encoded table. Unsupported values raise `SaveGameSerializationError` during serialization.

A world that uses surface streaming also needs a world identity ledger and per-chunk journals. Their recovery rules, actor snapshots and compaction order are documented in the [surface lifecycle contract](Surface%20Lifecycle%20Contract.md). Saving the four payloads above alone does not implement an expedition checkpoint.
