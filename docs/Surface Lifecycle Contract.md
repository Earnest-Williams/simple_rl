# Surface population, identity and hydration contract

For the player-visible regional expedition, see [the walkthrough](First%20Playable%20Expedition%20Loop.md). The surface regression job and its exclusions are listed in [Testing](Testing.md).

This note describes the **runtime boundary** implemented on PR #262. It is
not an assertion that the surface modules are already wired into the game loop.

## Identity is not an array slot

An actor has three separate identifiers:

- **Canonical birth key**: stable world/versions/chunk/anchor-ordinal
  identity, stored as `birth_key` with the actor.
- **Numerical entity ID**: a UInt32 surrogate reserved in a *world-wide*
  `SurfaceIdentityLedger`; high-bit values identify generated actors.
- **EntityStore array index**: transient, reusable when the actor leaves
  active ECS storage.

World save directories must retain **both** the compact checkpoint
`surface_actor_ids.json` and its append-only batch log
`surface_actor_ids.log`, alongside all chunk journals. Worlds saved by
older versions with only the JSON checkpoint continue to load without
migration steps: newly reserved IDs are appended to the log and older
checkpoint bytes remain intact until explicit compaction. Do not create a
new ledger on every chunk load; that would discard reservations held by
dehydrated actors.

The default hash can collide in the 31-bit surface namespace. The ledger
probes a second salted candidate and checks all other world reservations.
The planner stages the placements and reserves all IDs with one
`reserve_many(...)` transaction, appending **one checksummed log record
per populated chunk** and fsyncing that record *before* spawning actors.
The number of previous actors does not affect the amount of ledger data
written during a new chunk's reservation. Numeric
surrogates remain stable in a saved world. **If two colliding birth keys
are first discovered in different orders in two brand-new worlds, their
surrogate IDs may differ**. The canonical birth keys remain the same.
Strictly order-independent surrogate allocation under collisions requires
a wider identity representation or a globally preallocated manifest.

### Append recovery and checkpoint compaction

Every append-only record is an orjson-encoded, newline-terminated batch with
a SHA-256 checksum. At load time, the ledger reads the JSON checkpoint,
replays every complete validated log record, and recognizes identical
assignments replayed twice. A final truncated record (interrupted append) is
discarded and truncated before new appends; a **complete** corrupt record or
a conflicting numeric assignment fails closed instead of overwriting history.
An I/O error during append prevents the current in-memory ledger from
reserving more IDs until it has been reloaded.

Call `ledger.compact()` at a **save checkpoint outside the gameplay
loop**, e.g. after a group of loaded chunks has been unloaded, rather than on
every chunk population. Compaction fsyncs and atomically replaces the complete
JSON checkpoint **before** truncating the replay log; a crash between the
two actions safely replays duplicate records. It is an explicit maintenance
operation, not a source of frame-time spikes.

## First visit / revisit

1. Load one shared ledger with
   `SurfaceIdentityLedger.load_or_create(save_directory)`.
2. Load each chunk's `SaveDiffJournal` and materialize its generated
   base. Apply the journal's tile overlay.
3. On *first visit only*, construct `SurfacePopulationPlanner` with
   `identity_ledger=ledger`, then call
   `planner.populate_chunk(chunk, journal)`. This records birth-key
   assignments and permanently marks the chunk as initialized.
4. Write the journal via `journal.write_atomic(save_directory)`.
5. On revisit, **do not repopulate**: the journal's
   `population_initialized` bit prevents duplicates. Hydrate the
   existing actor snapshots with `ChunkHydrationManager`.
6. The durable ledger batch commit must succeed before any generated actor
   spawns; a disk-write error rolls back newly staged in-memory IDs.
7. On permanent death, record the birth-key tombstone with
   `journal.mark_population_death(birth_key)` in the actor's birth
   journal and remove its active ECS entity. Deaths do not cause
   regenerated births.

A caller must arrange persistence of actor deaths and migration state.
A populated journal is stateful world data, not a disposable generator
cache. Losing a journal can lose mutation and life/death history.

## Immediate Bubble and hydration

Use `EntityRegistryActorStore` over a real `EntityRegistry`; initialize
the occupancy grid before spawning blocking actors. The occupancy grid
uses signed Int64 values to hold every UInt32 actor ID; `-1` denotes
an empty cell.

`ChunkHydrationManager` requires a `SurfaceContext` or explicit
`can_occupy` callback when given the production adapter. Its relocation
logic respects the chunk boundary, occupancy and the actor's traversal
profile. Only generated surface actors with a supported behavior and a
template ID qualify for automatic dehydration. Player and unrelated
entities cannot be evicted by this pathway.

For dehydration, `active_actor_ids_in_rect(x0, y0, x1, y1)` selects
candidate residents before taking snapshots. The production implementation
uses the registry's NumPy position arrays and applies viewport-origin
translation. Eviction locks and eligibility checks are evaluated before
snapshot serialization; the cost of serializing detailed actor components
therefore depends on the actors **inside** the departing chunk, not the
entire active population.

The adapter captures the serializable ECS components and the separate
vectorized skill table. Object values without an explicit JSON serializer
raise `TypeError` rather than silently degrading into strings. Actors whose
state cannot be serialized remain active and emit a warning recording their
identity and chunk. Add approved encoders/decoders before allowing new opaque
actor state to dehydrate.

Reconstruct `SurfaceContext` and `EntityRegistryActorStore` when
the viewport origin changes; both hold an origin fixed at construction.

## Two-sided terrain mutations

`SaveDiffJournal.record_tile_mutation(x, y, tile_id)` by itself changes
**only base tile geometry**. It does not rewrite underlying water, mud,
hydrology, traversal costs or materials. This preserves semantic
generated terrain across a floor-to-floor replay, temporary obstruction
or re-materialization.

When an action truly changes surface semantics, callers supply
`material=`, `traversal=`, `movement_cost=`, `wetness=` and/or
`hydro=` as appropriate. The journal stores that explicit semantic
overlay. Re-recording a tile without semantic keywords **preserves** existing
overrides; supplying a keyword updates only that semantic field. Use
`clear_semantics=True` to explicitly reset all prior overrides when restoring
generated defaults. For example, breaching a solid generated wall requires an
explicit walkable traversal override; merely changing its tile glyph
does not magically establish a traversable passage.

A reloaded chunk begins from immutable generated terrain, then receives
the explicit journal overlay. Avoid treating the current mutable
viewport as the immutable baseline.

## Recovery requirements before game-loop integration

The review at `a5742eb` reproduced the three failures below. The recovery regressions now cover each case; the first-playable game loop now invokes the lifecycle at player chunk boundaries.

### Failed hydration leaves an actor in both stores

`EntityRegistryActorStore.spawn_actor` creates the active entity before
restoring some components and skill rows. A snapshot with an invalid skill
key passed journal loading but failed during restoration. The active
entity remained in the registry and its snapshot stayed in the journal.
Retrying with a corrected snapshot then failed on the duplicate entity ID.

Hydration must leave a failed actor recoverable from its journal. Any
partially created entity, occupancy entry and skill row must be rolled
back. A regression should induce a restore failure with the real registry,
verify that the snapshot survives and no active state remains, then
correct the snapshot and verify that retry restores exactly one actor
with the same ID and consumes the snapshot.

### An unreadable journal can trigger first-visit population

When an initialized chunk's primary journal was unreadable and no valid
backup was available, `SaveDiffJournal.load_or_create` returned a fresh
journal. This loses the initialization marker and death history in the
returned state, so the caller can treat the chunk as unvisited.

Distinguish a genuinely missing journal from one with no recoverable
copy. Preserve primary-to-backup recovery. If all existing copies are
unreadable, report the chunk and recovery failure, preserve the existing
files, and block first-visit population and writes for that chunk. Cover
all three outcomes in regressions, including a formerly initialized chunk
with a death tombstone.

### Hydration and dehydration must validate journal ownership

Dehydration accepted a journal for a neighboring chunk, wrote the
snapshot there, and removed the actor from the registry. Hydrating the
neighboring chunk then skipped the actor because its position was
outside that chunk.

Both operations must validate that the journal belongs to the requested
`(cx, cy, cz)` before changing the registry or journal. A regression
should verify explicit rejection, an unchanged journal and an active
actor in the original chunk after a rejected dehydration. Check the
hydration rejection with a saved snapshot as well.

### Power-loss durability remains unverified

Primary and backup writes now fsync the file and, on POSIX, the containing
directory after atomic replacement. An interrupted replacement regression
checks that the previous primary remains readable. Actual power-loss survival
on a supported filesystem is not yet verified.

## Regression and quality gates

The PR's surface suite includes real-registry high-bit occupancy,
multichunk load/dehydrate/reload, player exclusion, negative/translated
viewports, skill-row recovery, spring ownership and lossless tile replay.

The dedicated workflow runs the broader repository suite (excluding the
window-manager height-toggle test excluded by workflow configuration), with Qt configured
offscreen and EGL libraries installed. Ruff gates modified Python files.
Black gates all new/formatted files and checks **changed line ranges only**
in legacy `registry.py`, `store.py`, and `surface_materializer.py`, so
pre-existing formatting outside the patch does not inflate its diff.
Strict mypy gates the changed surface modules **and**
`game/entities/registry.py`; the old mypy error-suppression exemption for
that registry module has been removed. The separate repository-wide mypy
audit remains informational due to unrelated legacy errors.

The ledger and chunk journal both use `orjson` for deterministic JSON
encoding and decoding. Their existing `.json` on-disk formats remain
readable (the append-only identity log is additional), and the journal's
`to_json()` method still returns text for callers that need that API.


## First-playable integration

Crossing a regional edge loads the neighboring surface page. Page coordinates extend in all four directions. The engine materializes new terrain from the world seed and global chunk coordinates, keeps a region-sized local simulation window, and archives departing pages. The active chunk radius adapts to turn time and resident behavior uses the same chunk-aligned extent at page seams as in the interior, independently of visibility. Adjacent-page actors can be attacked with ordinary melee rules; falls can traverse page edges. Adjacent actor changes are archived transactionally, reusing the immutable compressed terrain prefix for actor-only updates. Actor and terrain changes are restored on return. New exterior pages contain seeded terrain, forest patches, roads and either a ruined settlement site or a spring per region. Previously visited pages retain their archived terrain. Exterior population generation remains open.

Keep the checkpoint and its adjacent `.pages` directory together when copying a save. The checkpoint indexes immutable page files by SHA-256. Unchanged pages are reused, and a missing or damaged referenced page produces a load error.

The versioned expedition checkpoint atomically saves the surface base, active coordinates, journal records, live actor state and cave maps together. It does not independently publish actor journals while saving the live registry. The fixed regional backing arrays and lack of an arrival population generator remain limitations. Physical power-loss behavior has not been tested.

The repeatable seam benchmark is `python -m bench.bench_surface_seam --size 512 --turns 30`. On the development runner, eight wandering residents (four on each side of the seam), with 16-tile chunks, yielded a median of 5.38 ms inside a page and 7.65 ms at the seam (95th percentile 5.64 and 8.20 ms respectively). Before cached archive prefixes, the seam median was 37.78 ms. These are warmed synthetic turn measurements, not guarantees for all terrain or populations.
