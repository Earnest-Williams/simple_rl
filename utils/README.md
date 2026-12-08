# Shared utilities and deterministic randomness

[GameRNG](game_rng.py) supplies seeded randomness for game logic. Pass an instance down to the system consuming it. Methods include `get_int(a, b)`, `get_float()`, `choice(items)`, `shuffle(seq)`, and `derive_seed(...)`. A saved generator state lets a caller resume its sequence.

```python
from utils.game_rng import GameRNG

rng = GameRNG(seed=12345)
checkpoint = rng.get_state()
roll = rng.get_int(1, 6)
rng.set_state(checkpoint)
assert rng.get_int(1, 6) == roll
```

The [RNG decision](../docs/ADR/0001-canonical-rng.md) explains ownership. Run `python scripts/check_deterministic_random.py` from the repository root to check callers.

Other utilities include [template and name generation](Core%20README.md), [shaped map conversion](shaped_map.py), [line of sight](los/), and [save serialization](savegame.py). Persistent surface actor IDs and chunk journals have a [separate storage contract](../docs/Surface%20Lifecycle%20Contract.md).
