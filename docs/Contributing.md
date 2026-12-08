# Contributing

Set up the environment in the [runbook](Runbook.md#environment-setup) and install the development extra in that environment. Work from the repository root so that commands resolve config, data, and fonts consistently.

## Choose the owner

- Gameplay changes go through the game-facing action, system, or registry used by the launcher. The [architecture map](Architecture.md) and [decision records](ADR/README.md) explain which modules are production owners.
- Generation changes should preserve deterministic behavior for a given seed. The overland generator exposes terrain and transition metadata; gameplay consumes that contract. The dungeon pipeline exports shaped Arrow data.
- For performance work, reproduce a scenario and measure it before and after the change. [Entity store migration](Entity%20Store%20Migration.md) describes the turn benchmark.
- For configuration and content changes, identify the loader and exercise a caller that consumes the changed entry. See the [config reference](Config%20Reference.md) and [modding guide](Modding.md).

## Verify and document a change

Use the [engineering rules](LLM_CRITICAL_RULES.md) for typing, RNG and formatting. Run a focused regression for the changed behavior, then the applicable [test and CI checks](Testing.md). Record the exact command, interpreter and any failures or exclusions.

Update the component guide when its interface changes. Update [Current status](Current%20Status.md) when a feature enters gameplay. Preserve proposals and historical reports as dated records. Edit shared agent instructions in their canonical source and run `python scripts/sync_llm_policy.py` before checking the generated copies.
