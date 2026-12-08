# Documentation

Start with the [expedition guide](First%20Playable%20Expedition%20Loop.md) to play, or [current status](Current%20Status.md) to see what runs in the game. Design documents describe the intended world. Historical plans and audits retain the assumptions and results of their original revisions.

## Play and develop

| Topic | Reading |
| --- | --- |
| Play, generate, or debug | [First Playable Expedition Loop](First%20Playable%20Expedition%20Loop.md) · [Runbook](Runbook.md) |
| Build and verify a change | [Contributing](Contributing.md) · [Engineering](Engineering.md) · [Testing](Testing.md) · [Contributor and agent rules](LLM_CRITICAL_RULES.md) |
| Find owners and integration boundaries | [Current Status](Current%20Status.md) · [Architecture](Architecture.md) · [Architecture decisions](ADR/README.md) |
| Maintain docs and assets | [Deprecation Policy](Deprecation%20Policy.md) · [Asset Pipeline](Asset%20Pipeline.md) · [Changelog](Changelog.md) |

## Runtime and content

| Topic | Reading |
| --- | --- |
| Surface actors, terrain, and storage | [Surface Lifecycle Contract](Surface%20Lifecycle%20Contract.md) · [Surface Map Plan](Surface%20Map%20Plan.md) · [Entity Store Migration](Entity%20Store%20Migration.md) · [Savegame Improvements](Savegame%20Improvements.md) |
| Regional generation and routes | [Overland Generation](Overland%20Generation.md) · [Overland Worldgen Integration](Overland%20Worldgen%20Integration.md) · [Overland Roadmap](Overland%20Roadmap.md) · [Overland Next Steps](Overland%20Next%20Steps.md) |
| Rendering and sound | [Rendering](Rendering.md) · [Sound System](Sound%20System.md) · [missing glyphs](missing_glyphs.md) |
| Configure content and skills | [Config Reference](Config%20Reference.md) · [Modding](Modding.md) · [Skill System Status](Skill%20System%20Status.md) |

## Setting and design

| Topic | Reading |
| --- | --- |
| Expedition vision and systems proposals | [Lost Continent Expedition Cohesive Vision V3](../Lost%20Continent%20Expedition%20Cohesive%20Vision%20V3.md) · [Proposed Software Systems V2 Lost Continent](../Proposed%20Software%20Systems%20V2%20Lost%20Continent.md) · [Simple RL Architecture Integration Guide V3](../Simple%20RL%20Architecture%20Integration%20Guide%20V3.md) |
| Environment and in-world measurement | [continent design](../continent_design.md) · [Mechanism Relevant Lore](Mechanism%20Relevant%20Lore.md) |
| Planet generation and map design influences | [World Generator Design Proposal](World%20Generator%20Design%20Proposal.md) · [Persistent player-scale maps](cdda-like-maps-technical-overview.md) |

## Component guides

| Topic | Reading |
| --- | --- |
| Caves, settlements and population | [Dungeon](../Dungeon/README.md) · [settlegen](../settlegen/README.md) · [ai](../ai/README.md) |
| Combat simulation and perception | [auto](../auto/README.md) · [pathfinding](../pathfinding/README.md) · [tools/lighting_fov_tool](../tools/lighting_fov_tool/README.md) · [asm_dev](../asm_dev/README.md) |
| Runtime skill API and reusable rules | [game/skills](../game/skills/README.md) · [skills](../skills/README.md) · [Concurrency](../skills/Concurrency.md) |
| Utilities, templates, glyph names | [utils](../utils/README.md) · [Template and name generation](../utils/Core%20README.md) · [Glyph Name Chart](../fonts/Glyph%20Name%20Chart.md) |

## Historical reports and earlier plans

| Topic | Reading |
| --- | --- |
| Original expedition implementation sequence | [Expedition implementation plan](history/Expedition%20implementation%20plan.md) |
| Subsystem inventories, measurements and audits | [Systems Inventory](Systems%20Inventory.md) · [Performance Analysis](Performance%20Analysis.md) · [Compliance Report](Compliance%20Report.md) · [Phase Completion Summary](Phase%20Completion%20Summary.md) |
| Skill design and integration proposals | [Skill System Design](../skills/Skill%20System%20Design.md) · [Integration Guide](../skills/Integration%20Guide.md) · [Skill System Evaluation](Skill%20System%20Evaluation.md) |
| Skill implementation reports | [Skill System Integration](Skill%20System%20Integration.md) · [Skill Advanced Features](Skill%20Advanced%20Features.md) · [Skill System Enhancements](Skill%20System%20Enhancements.md) · [Skill Training Controls](Skill%20Training%20Controls.md) |
| Earlier project notes | [notes](../notes/README.md) |

The [engineering guide](Engineering.md) lists the generated contributor instructions. The [asset guide](Asset%20Pipeline.md) identifies the generated glyph report and directory snapshot. The [config reference](Config%20Reference.md) identifies the sample templates.
