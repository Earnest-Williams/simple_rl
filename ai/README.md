# simple_rl/ai - Community NPC AI System

## Purpose

The [community prototype](v9.py) models non-adventurer NPCs, daily routines and habit learning. Production callers use [game/ai](../game/ai/); the [AI ownership decision](../docs/ADR/0002-ai-boundaries.md) describes how prototype behavior graduates into gameplay.

## Core Functionality (Based on v9.py - v8.py is obsolete)

* **Trait System (`TraitProfile`):** Models individual NPC characteristics (Endurance, Ingenuity, Perception, Will, Resonance) that influence behavior, learning, costs, and recovery.
* **Needs Management:** Tracks and influences behavior based on Health, Energy, Thirst, Hunger, and potentially specific Nutrients.
* **Physiological Simulation (`FatigueSystem`, `IllnessSystem`):** Models fatigue accumulation/recovery and the onset/progression/resolution of illnesses, impacted by traits and actions.
* **Habit Learning:**
    * Agents learn multi-step behaviors (**Habits**) by observing recurring sequences of atomic actions (**Behaviors**) in their experience log (`behavior_memory`).
    * Habits are associated with **trigger conditions** (state features or functions).
    * Habits have a **score** reflecting their perceived effectiveness, updated based on contextual outcome evaluation (`_contextual_value_of_outcome`) and decayed over time if unused.
    * Low-scoring or long-unused habits are pruned.
    * Traits influence habit formation (Ingenuity) and reinforcement (Resonance).
* **Planning & Decision Making (`decide_day_plan`):**
    * Agents plan their day by iteratively selecting triggered, affordable habits based on calculated **utility**.
    * Utility considers predicted impact on needs, resource gain/loss, costs (time, energy), and trait modifiers (`_calculate_habit_utility`).
    * **Adaptive Impact Estimation:** Habit impact (`_estimate_habit_impact`) uses both pre-defined behavior impacts and dynamically learned average costs/gains derived from the agent's historical task performance (`task_stats`), modulated by traits like Ingenuity.
    * **Identity & Dissonance (`SelfConcept`):** Agent identity influences habit utility. Executing actions misaligned with identity can cause dissonance, incurring penalties (e.g., energy cost), mitigated by the Will trait.
* **Experience Memory (`ExperienceMemory`):** Records outcomes of actions linked to preceding states, enabling prediction and potentially faster learning (influenced by Ingenuity).

## Key files and ownership

* **`v9.py`**: Retained R&D prototype for the `AgentF` class, `Habit` system,
  `TraitProfile`, and associated subsystems (`FatigueSystem`, `IllnessSystem`,
  `ExperienceMemory`, `SelfConcept`). It is not imported by the production game
  loop and should be treated as source material for future focused integrations.
* **Production AI boundary**: Production gameplay AI lives under `game/ai/` and
  the integrated GOAP path. New production behavior should graduate from this
  prototype through reviewed, tested patches rather than importing `ai/v9.py`
  directly.
* **Removal condition**: Delete or split `v9.py` after the useful community-AI
  concepts are promoted into production modules, ADRs, or tracked issues.
