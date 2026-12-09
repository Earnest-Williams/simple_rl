# engine/action_handler.py
"""
Handles processing of player actions, validating them against game rules,
and triggering appropriate game state changes or effect executions. Includes
falling and melee attack initiation.

Missing optional systems
------------------------
``equipment_system`` and ``combat_system`` are optional. If either cannot be
imported a stub object is used and the related actions become no-ops. Player
turns may still be consumed, but equipment changes and melee attacks will have
no effect. Import failures are logged once during module initialisation.
"""

import importlib
from typing import Any

import structlog

from common.constants import Material
from game.effects.executor import execute_effect
from game.entities.components import Position
from game.entities.registry import EntityRegistry

# Use absolute imports for game modules
from game.game_state import GameState
from game.items.registry import ItemRegistry
from game.systems import movement_system
from game.systems.death_system import handle_entity_death
from game.world.game_map import TILE_ID_FLOOR, TILE_ID_WALL, TILE_TYPES, GameMap

log = structlog.get_logger(__name__)


class _MissingSystem:
    """Fallback for optional systems.

    Attribute access returns a callable that simply returns ``False`` allowing
    the rest of the engine to continue operating without the subsystem.
    """

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attr):  # pragma: no cover - trivial forwarding
        def _missing(*args, **kwargs):
            return False

        return _missing


def _optional_import(module: str) -> Any:
    """Attempt to import ``module`` returning a stub on failure."""

    try:
        return importlib.import_module(module)
    except ImportError:
        log.error("CRITICAL: Failed to import %s.", module)
        return _MissingSystem(module)


equipment_system = _optional_import("game.systems.equipment_system")
combat_system = _optional_import("game.systems.combat_system")


# --- Fall Parameters ---
FALL_DAMAGE_THRESHOLD: int = 3  # Units (e.g., 1.5 meters)
# Damage per unit height beyond threshold
FALL_DAMAGE_PER_UNIT_HEIGHT: float = 2.0
MAX_FALL_DEPTH: int = 20  # Max tiles to check downwards


def _tile_type_name(game_map: GameMap, x: int, y: int) -> str:
    """Return a human-readable tile/material name for debug logging."""
    if not game_map.in_bounds(x, y):
        return "out_of_bounds"

    metadata = getattr(game_map, "overland_metadata", None)
    if metadata is not None and getattr(metadata, "material_grid", None) is not None:
        try:
            material_id = int(metadata.material_grid[y, x])
            return Material(material_id).name.lower()
        except (ValueError, TypeError):
            return f"material_{int(metadata.material_grid[y, x])}"

    tile_id = int(game_map.tiles[y, x])
    tile_type = TILE_TYPES.get(tile_id)
    if tile_type is None:
        return f"tile_{tile_id}"
    if tile_id == TILE_ID_FLOOR:
        return "floor"
    if tile_id == TILE_ID_WALL:
        return "wall"
    return f"tile_{tile_id}"


# --- Fall Handling Helper ---
def _handle_fall(
    entity_id: int,
    start_pos_h: tuple[int, int, int],  # x, y, h
    fall_trigger_pos: tuple[int, int, int],  # nx, ny, nh
    gs: GameState,
    max_step: int,  # Pass max_traversable_step
) -> bool:
    """
    Handles the logic when an entity moves off an edge too steep to step down.
    Returns True if the fall occurred (consuming a turn), False otherwise.
    """
    start_x, start_y, start_h = start_pos_h
    trigger_x, trigger_y, trigger_h = fall_trigger_pos
    entity_reg: EntityRegistry = gs.entity_registry  # Add type hint
    game_map: GameMap = gs.game_map  # Add type hint

    log.debug(
        "Entity falling",
        entity_id=entity_id,
        from_pos=(start_x, start_y, start_h),
        trigger_pos=(trigger_x, trigger_y, trigger_h),
    )
    gs.add_message("You fall!", (255, 100, 0))  # Simple message for now

    landing_x, landing_y, landing_h = trigger_x, trigger_y, trigger_h
    current_check_y = trigger_y

    # Trace downwards to find landing spot
    for depth in range(MAX_FALL_DEPTH):
        next_y = current_check_y + 1

        # Check map bounds
        if not game_map.in_bounds(landing_x, next_y):
            log.debug(
                "Fall hit bottom of map", entity_id=entity_id, last_y=current_check_y
            )
            landing_y = current_check_y
            landing_h = int(game_map.height_map[landing_y, landing_x])
            break

        # Get height of the tile below the current check position
        tile_below_h = int(game_map.height_map[next_y, landing_x])
        # Check step down from current potential landing spot
        step_down_delta = abs(landing_h - tile_below_h)

        # Check if the step down from the *current* landing spot is stable
        if step_down_delta <= max_step:
            # Found stable ground below *this* position
            log.debug(
                "Fall landing spot found",
                entity_id=entity_id,
                pos=(landing_x, landing_y, landing_h),
                depth=depth,
            )
            break  # Land at current landing_x, landing_y
        else:
            # Continue falling, update the 'current landing spot' for the next iteration's check
            current_check_y = next_y  # Move check position down first
            landing_y = current_check_y
            landing_h = tile_below_h

        # Check if we hit max depth after potentially updating position
        if depth == MAX_FALL_DEPTH - 1:
            log.warning(
                "Max fall depth reached, landing entity",
                entity_id=entity_id,
                pos=(landing_x, landing_y, landing_h),
            )
            break  # Land entity at the last checked position

    # Calculate fall distance
    total_fall_distance = start_h - landing_h
    log.debug(
        "Fall calculated",
        entity_id=entity_id,
        distance=total_fall_distance,
        landing_pos=(landing_x, landing_y),
    )

    # Apply damage if fallen far enough
    if total_fall_distance > FALL_DAMAGE_THRESHOLD:
        damage = int(
            (total_fall_distance - FALL_DAMAGE_THRESHOLD) * FALL_DAMAGE_PER_UNIT_HEIGHT
        )
        if damage > 0:
            log.debug("Applying fall damage", entity_id=entity_id, damage=damage)
            current_hp = entity_reg.get_entity_component(entity_id, "hp")
            if current_hp is not None:
                new_hp = max(0, current_hp - damage)
                entity_reg.set_entity_component(entity_id, "hp", new_hp)
                if game_map.visible[start_y, start_x]:
                    gs.add_message(f"You take {damage} falling damage!", (255, 0, 0))
                if new_hp <= 0:
                    log.info("Entity died from fall damage", entity_id=entity_id)
                    name = (
                        entity_reg.get_entity_component(entity_id, "name")
                        or "Something"
                    )
                    handle_entity_death(
                        entity_id,
                        gs,
                        f"The {name} dies from the fall!",
                    )
                    return True
            else:
                log.warning(
                    "Cannot apply fall damage, entity has no HP", entity_id=entity_id
                )

    # Move entity to landing spot only if it didn't die
    move_success = entity_reg.set_position(entity_id, Position(landing_x, landing_y))
    if not move_success:
        log.error(
            "Failed to set entity position after fall",
            entity_id=entity_id,
            landing_pos=(landing_x, landing_y),
        )
        # Entity might be stuck mid-air logically, but we still consumed the turn attempting to fall
        return True

    return True  # Falling consumes a turn


# --- Action Helper Functions ---
def _handle_player_move(dx: int, dy: int, gs: GameState, max_step: int) -> bool:
    """
    Attempts to move the player entity based on dx, dy.
    Handles bumping into entities (attack) and falling.
    Returns True if move, attack, or fall is successful and turn should be consumed.
    """
    log.debug("Attempting _handle_player_move", dx=dx, dy=dy)
    player_id = gs.player_id
    gm: GameMap = gs.game_map  # Add type hints for clarity
    entity_registry: EntityRegistry = gs.entity_registry

    current_pos = entity_registry.get_position(player_id)
    if current_pos is None:
        log.warning("Move failed: Player pos not found", player_id=player_id)
        return False
    current_x, current_y = current_pos
    new_x, new_y = current_x + dx, current_y + dy
    log_context = {
        "player_id": player_id,
        "from_pos": current_pos,
        "to_pos": (new_x, new_y),
    }

    # 1. Check Map Bounds
    if not gm.in_bounds(new_x, new_y):
        runtime = gs.surface_runtime
        if runtime is not None and runtime.game_map is gm:
            return runtime.pages.cross(gs, runtime, new_x, new_y, max_step)
        log.debug("Map bounds check FAILED")
        return False

    # 4. Check for Blocking Entities FIRST (before terrain checks, as bump/attack takes precedence)
    blocking_id = entity_registry.get_blocking_entity_at(new_x, new_y)
    if blocking_id is not None and blocking_id != player_id:
        log.debug("Entity blocking path, initiating attack", blocker_id=blocking_id)
        # --- Call Combat System ---
        try:
            # Call the imported combat_system's function
            # Assume attack always consumes turn for now
            combat_system.handle_melee_attack(player_id, blocking_id, gs)
            return True  # Attack happened, turn consumed
        except RuntimeError as e_combat:
            log.error(
                "Exception during combat system call",
                error=str(e_combat),
                exc_info=True,
                attacker=player_id,
                defender=blocking_id,
            )
            gs.add_message("An error occurred during combat!", (255, 0, 0))
            raise
        # --- End Call ---

    # If no blocking entity, proceed to terrain checks:

    # 2. Check Tile Walkability
    is_walkable = gm.is_walkable(new_x, new_y)
    if getattr(gm, "overland_metadata", None) is not None:
        from game.systems.overland_movement import human_on_foot_can_enter

        is_walkable = human_on_foot_can_enter(gs, new_x, new_y)

    if not is_walkable:
        log.debug(
            "Walkability check FAILED",
            current_tile_type=_tile_type_name(gm, current_x, current_y),
            blocked_tile_type=_tile_type_name(gm, new_x, new_y),
            current_pos=(current_x, current_y),
            blocked_pos=(new_x, new_y),
        )
        blocked_name = _tile_type_name(gm, new_x, new_y)
        gs.add_message(f"That way is blocked by {blocked_name}.", (255, 127, 0))
        return False

    # 3. Check Height Difference & Fall
    try:
        # Use numpy's item() for potentially faster scalar access, default to array indexing
        h1 = int(gm.height_map.item(current_y, current_x))
        h2 = int(gm.height_map.item(new_y, new_x))
        delta_h = h2 - h1

        if abs(delta_h) > max_step:
            if delta_h > max_step:  # Step Up Too High
                log.debug(
                    "Height check FAILED (Step Up)", delta_h=delta_h, max_step=max_step
                )
                gs.add_message("That step is too high.", (255, 127, 0))
                return False
            else:  # delta_h < -max_step (Drop Too Steep) -> Handle Fall
                log.debug(
                    "Height check indicates fall", delta_h=delta_h, max_step=max_step
                )
                start_pos_h_tuple = (current_x, current_y, h1)
                fall_trigger_pos_tuple = (new_x, new_y, h2)
                # Call the fall handler - it returns True if turn is consumed
                return _handle_fall(
                    player_id, start_pos_h_tuple, fall_trigger_pos_tuple, gs, max_step
                )
        # If step is within limits (abs(delta_h) <= max_step), proceed normally
    except IndexError:
        log.error("IndexError during height check", **log_context)
        return False
    except (ValueError, RuntimeError) as e_h:
        log.error(
            "Exception during height check",
            error=str(e_h),
            exc_info=True,
            **log_context,
        )
        raise

    # 5. Perform Move (Only reached if no block, walkable, and height is okay)
    success = movement_system.try_move(player_id, dx, dy, gs)
    if success:
        log.debug("Player moved successfully", **log_context)
        return True  # Movement successful, turn consumed
    else:
        # This case should be rare if checks passed
        log.error("Player movement failed unexpectedly after checks", **log_context)
        return False


def _handle_player_pickup(gs: GameState) -> bool:
    """
    Attempts to pick up an item from the ground at the player's location.
    Returns True if pickup is successful and turn should be consumed.
    """
    player_id = gs.player_id
    player_pos = gs.player_position
    if player_pos is None:
        log.warning("Pickup action failed: player pos not found")
        return False  # Cannot act

    px, py = player_pos
    items_at_feet = gs.item_registry.get_items_at(px, py)

    if items_at_feet.height == 0:
        gs.add_message("There is nothing here to pick up.", (150, 150, 150))
        return False  # No items, no turn consumed

    # Simple: pick up the first item found (index 0 visually)
    # Consider adding logic for multiple items later (e.g., UI prompt)
    try:
        item_to_pickup = items_at_feet.row(0, named=True)
        item_id = item_to_pickup["item_id"]
        item_name = item_to_pickup["name"]
    except (IndexError, KeyError) as e:
        log.error(
            "Error accessing item data at feet",
            error=str(e),
            pos=(px, py),
            items_df_head=items_at_feet.head(1),
            exc_info=True,
        )
        gs.add_message("Error trying to pick up item.", (255, 0, 0))
        return False

    log.debug("Attempting pickup", item_id=item_id, name=item_name)

    # --- Inventory Capacity Check ---
    entity_reg = gs.entity_registry
    item_reg = gs.item_registry
    capacity = entity_reg.get_entity_component(player_id, "inventory_capacity")
    if capacity is not None:
        inventory_df = item_reg.get_entity_inventory(player_id)
        current_inventory_count = (
            int(inventory_df["quantity"].sum()) if inventory_df.height > 0 else 0
        )
        item_quantity = item_reg.get_item_component(item_id, "quantity") or 1
        if current_inventory_count + item_quantity > capacity:
            log.debug(
                "Inventory full, aborting pickup",
                player_id=player_id,
                capacity=capacity,
            )
            gs.add_message("Your inventory is full.", (255, 50, 50))
            return False  # Cannot pickup, no turn consumed

    # --- Weight Capacity Check ---
    item_quantity = item_reg.get_item_component(item_id, "quantity") or 1
    item_weight = (
        item_reg.get_item_static_attribute(item_id, "weight", default=0) * item_quantity
    )
    current_weight = entity_reg.get_entity_component(player_id, "carried_weight") or 0
    weight_capacity = entity_reg.get_entity_component(player_id, "weight_capacity") or 0
    if weight_capacity and current_weight + item_weight > weight_capacity:
        gs.add_message("You are carrying too much to pick that up.", (255, 50, 50))
        return False
    # --- End Capacity Check ---

    # Move item to inventory using ItemRegistry
    success = gs.item_registry.move_item(
        item_id=item_id,
        new_location="inventory",
        owner_entity_id=player_id,
        # x, y, equipped_slot, etc., are cleared automatically by move_item
    )
    if success:
        entity_reg.set_entity_component(
            player_id, "carried_weight", current_weight + item_weight
        )
        gs.add_message(f"You pick up the {item_name}.", (200, 200, 200))
        return True  # Pickup successful, turn consumed
    else:
        # Should be rare if item exists at location and capacity check passed
        gs.add_message(f"You can't pick up the {item_name}.", (255, 50, 50))
        log.error("Failed to move item to inventory during pickup", item_id=item_id)
        return False  # Failed pickup, no turn consumed


def _handle_player_drop(item_id_to_drop: int, gs: GameState) -> bool:
    """
    Attempts to drop an item from the player's inventory to the ground.
    Returns True if drop is successful and turn should be consumed.
    """
    player_id = gs.player_id
    player_pos = gs.player_position
    item_reg: ItemRegistry = gs.item_registry  # Add type hint
    entity_reg: EntityRegistry = gs.entity_registry

    if player_pos is None:
        log.warning("Drop action failed: player pos not found", player_id=player_id)
        gs.add_message("Cannot drop item: Your position is unknown.", (255, 0, 0))
        return False  # Cannot act

    px, py = player_pos

    # Verify the item is actually in the player's inventory
    item_owner = item_reg.get_item_component(item_id_to_drop, "owner_entity_id")
    item_loc = item_reg.get_item_component(item_id_to_drop, "location_type")

    if item_owner != player_id or item_loc != "inventory":
        log.warning(
            "Drop action failed: Item not in player inventory.",
            item_id=item_id_to_drop,
            owner=item_owner,
            location=item_loc,
            player_id=player_id,
        )
        gs.add_message("You aren't holding that item.", (255, 100, 100))
        return False  # Item not valid for dropping

    item_name = item_reg.get_item_component(item_id_to_drop, "name") or "the item"
    log.debug("Attempting drop", item_id=item_id_to_drop, name=item_name, pos=(px, py))

    # Use move_item to change location to ground at player's coords
    success = item_reg.move_item(
        item_id=item_id_to_drop,
        new_location="ground",
        x=px,
        y=py,
        # owner_entity_id, equipped_slot, etc., are cleared automatically by move_item
    )

    if success:
        item_quantity = item_reg.get_item_component(item_id_to_drop, "quantity") or 1
        item_weight = (
            item_reg.get_item_static_attribute(item_id_to_drop, "weight", default=0)
            * item_quantity
        )
        current_weight = (
            entity_reg.get_entity_component(player_id, "carried_weight") or 0
        )
        entity_reg.set_entity_component(
            player_id, "carried_weight", max(0, current_weight - item_weight)
        )
        gs.add_message(f"You drop the {item_name}.", (200, 200, 200))
        return True  # Drop successful, turn consumed
    else:
        # Should be rare if checks passed
        gs.add_message(f"You can't drop the {item_name}.", (255, 50, 50))
        log.error(
            "Failed to move item to ground during drop",
            item_id=item_id_to_drop,
            pos=(px, py),
        )
        return False  # Failed drop, no turn consumed


# --- Main Action Processing Function ---
def process_player_action(
    action: dict[str, Any],
    gs: GameState,
    max_traversable_step: int,  # Pass necessary config directly
) -> bool:
    """
    Processes a player action dictionary, validates it, and performs the action.
    Calls appropriate handlers (movement, pickup, drop) or systems (equipment, effects).
    Returns True if the player successfully acted and consumed a turn.
    """
    action_type = action.get("type")
    player_id = gs.player_id  # Get player ID for convenience
    player_acted = False  # Default: action does not consume a turn unless successful
    log.debug(
        "ActionHandler: Processing action type",
        action_type=action_type,
        player_id=player_id,
        action_details=action,
    )

    match action_type:
        case "move":
            dx, dy = action.get("dx", 0), action.get("dy", 0)
            if dx != 0 or dy != 0:
                # _handle_player_move now includes attack and fall checks
                previous = gs.player_position
                player_acted = _handle_player_move(dx, dy, gs, max_traversable_step)
                if player_acted and gs.surface_runtime is not None:
                    try:
                        gs.surface_runtime.follow_player(gs)
                    except (ValueError, TypeError) as exc:
                        if previous is not None:
                            gs.entity_registry.set_position(gs.player_id, previous)
                        gs.add_message(f"Unable to load surface chunks: {exc}")
                        return False

        case "wait":
            gs.add_message("You wait.", (128, 128, 128))
            player_acted = True  # Waiting always consumes a turn
            log.debug("Player action", type="wait")

        case "pickup":
            player_acted = _handle_player_pickup(gs)

        case "drop":
            item_id = action.get("item_id")
            if item_id is None:
                log.warning("Drop action failed: No item_id specified.")
                gs.add_message("Drop what?", (255, 100, 100))
                player_acted = False
            else:
                # Ensure item_id is correctly typed if needed, though Polars handles it
                try:
                    # Polars IDs are typically numeric
                    item_id_int = int(item_id)
                    player_acted = _handle_player_drop(item_id_int, gs)
                except (ValueError, TypeError):
                    log.error(
                        "Drop action failed: Invalid item_id format.", item_id=item_id
                    )
                    gs.add_message("Invalid item specified.", (255, 0, 0))
                    player_acted = False

        case "use":
            item_id = action.get("item_id")
            target_info = action.get(
                "target", {}
            )  # Optional target pos/entity for effects
            if item_id is None:
                log.warning("Use action failed: No item_id specified")
                gs.add_message("Use what?", (255, 100, 100))
                player_acted = False
            else:
                # Assume the UI layer ensured the player *has* this item in inventory
                # and that the item *is* usable before generating this action.
                log.debug("Attempting to use item", item_id=item_id, target=target_info)

                # Prepare context for effect execution
                player_pos = gs.player_position
                if player_pos is None:
                    log.warning(
                        "Cannot execute 'use' action: Player position unknown.",
                        item_id=item_id,
                    )
                    gs.add_message(
                        "Cannot use item: Your position is unknown.", (255, 0, 0)
                    )
                    player_acted = False
                else:
                    context = {
                        "game_state": gs,
                        "rng": gs.rng_instance,
                        "source_entity_id": player_id,
                        # Pass original (maybe non-int) ID if needed
                        "item_instance_id": item_id,
                        "source_pos": player_pos,  # Use checked position
                        **target_info,  # Add target_pos, target_entity_id if present
                    }

                    # Get effects from template
                    template = gs.item_registry.get_template(
                        gs.item_registry.get_item_template_id(item_id)
                    )
                    if not template:  # Should ideally be caught by UI, but double check
                        log.error("Template missing for 'use' action", item_id=item_id)
                        player_acted = False
                    else:
                        effect_ids_to_run = template.get("effects", {}).get(
                            "active", []
                        ) + template.get("effects", {}).get("active_consumable", [])

                        if not effect_ids_to_run:
                            item_name = template.get("name", "item")
                            gs.add_message(
                                f"You can't use the {item_name}.",
                                (255, 100, 100),
                            )
                            player_acted = False
                        else:
                            # Execute effects
                            executed_any = False
                            for effect_id in effect_ids_to_run:
                                # Shallow copy is usually fine.
                                if execute_effect(effect_id, context.copy()):
                                    executed_any = True
                                else:
                                    # Effect failed (cost, condition, target, error). Message should have been added.
                                    log.debug(
                                        "Effect execution failed during 'use' action",
                                        effect_id=effect_id,
                                        item_id=item_id,
                                    )
                                    # Optionally stop processing further effects if one fails?
                            # If at least one effect succeeded, action consumes a turn
                            player_acted = executed_any
                            if not executed_any:
                                log.debug(
                                    "No effects successfully executed for item use",
                                    item_id=item_id,
                                )
                                # Avoid adding "Nothing happens" message here, assume effect handlers/checks add specific failure messages.

        case "equip":
            item_id = action.get("item_id")  # Item ID from inventory
            if item_id is None:
                log.warning("Equip action failed: No item_id specified.")
                gs.add_message("Equip what?", (255, 100, 100))
                player_acted = False
            else:
                # Call the equipment system function
                player_acted = equipment_system.equip_item(player_id, item_id, gs)

        case "unequip":
            item_id = action.get("item_id")  # Item ID currently equipped
            if item_id is None:
                log.warning("Unequip action failed: No item_id specified.")
                gs.add_message("Unequip what?", (255, 100, 100))
                player_acted = False
            else:
                # Call the equipment system function
                player_acted = equipment_system.unequip_item(player_id, item_id, gs)

        case "attach":
            item_to_attach_id = action.get("item_to_attach_id")
            target_host_item_id = action.get("target_host_item_id")
            if item_to_attach_id is None or target_host_item_id is None:
                log.warning("Attach action failed: Missing item IDs.")
                gs.add_message("Attach what to what?", (255, 100, 100))
                player_acted = False
            else:
                # Call the equipment system function
                player_acted = equipment_system.attach_item(
                    player_id, item_to_attach_id, target_host_item_id, gs
                )

        case "detach":
            item_to_detach_id = action.get("item_to_detach_id")
            if item_to_detach_id is None:
                log.warning("Detach action failed: Missing item ID.")
                gs.add_message("Detach what?", (255, 100, 100))
                player_acted = False
            else:
                # Call the equipment system function
                player_acted = equipment_system.detach_item(
                    player_id, item_to_detach_id, gs
                )

        case "survey":
            surveyed = False
            if hasattr(gs, "expedition") and gs.expedition:
                from game.expedition.resolvers import is_player_at_starting_port
                from game.systems.survey import (
                    expedition_survey,
                    is_in_first_cave_context,
                    record_first_cave_survey,
                )

                if (
                    is_in_first_cave_context(gs)
                    and not gs.expedition.discovery_recorded
                ):
                    player_acted = record_first_cave_survey(gs)
                    surveyed = True
                elif is_player_at_starting_port(gs):
                    player_acted = expedition_survey(gs)
                    surveyed = True

            if not surveyed:
                x = action.get("x")
                y = action.get("y")
                if x is None or y is None:
                    player_pos = gs.player_position
                    if player_pos:
                        x, y = player_pos
                if x is not None and y is not None:
                    from game.systems.survey import survey_coordinate

                    survey_coordinate(gs, int(x), int(y), player_id)
                    player_acted = True
                else:
                    log.warning(
                        "Survey action failed: Player position unknown and no target coordinates provided."
                    )
                    gs.add_message("Survey where?", (255, 100, 100))
                    player_acted = False

        case "repair":
            x = action.get("x")
            y = action.get("y")
            if x is None or y is None:
                player_pos = gs.player_position
                if player_pos:
                    x, y = player_pos
            if x is not None and y is not None:
                from game.systems.repair import clear_blockage_at

                player_acted = clear_blockage_at(gs, int(x), int(y))
            else:
                log.warning(
                    "Repair action failed: Player position unknown and no target coordinates provided."
                )
                gs.add_message("Repair what?", (255, 100, 100))
                player_acted = False

        case "enter":
            x = action.get("x")
            y = action.get("y")
            if x is None or y is None:
                player_pos = gs.player_position
                if player_pos:
                    x, y = player_pos
            if x is not None and y is not None:
                from game.systems.transition import enter_cave_near, exit_cave

                if (
                    hasattr(gs, "overland_map_backup")
                    and gs.overland_map_backup is not None
                ):
                    player_acted = exit_cave(gs)
                else:
                    player_acted = enter_cave_near(gs, int(x), int(y))
            else:
                log.warning(
                    "Enter action failed: Player position unknown and no target coordinates provided."
                )
                gs.add_message("Enter where?", (255, 100, 100))
                player_acted = False

        case "change_season":
            season_name = action.get("season")
            if season_name:
                from worldgen.overland.schema import HydroState

                try:
                    new_season = HydroState[season_name.upper()]
                    from game.systems.seasons import apply_seasonal_state

                    apply_seasonal_state(gs, new_season)
                    player_acted = True
                except (KeyError, AttributeError):
                    log.warning("Unknown season name received", name=season_name)
                    gs.add_message(f"Unknown season: {season_name}", (255, 100, 100))
                    player_acted = False
            else:
                from game.systems.seasons import cycle_season

                cycle_season(gs)
                player_acted = True

        case _:
            log.warning(
                "Unknown action type received",
                received_action=action_type,
                action_details=action,
            )
            player_acted = False  # Unknown action doesn't consume a turn

    # --- Post-Action Processing ---
    if player_acted:
        log.debug("Player action resulted in turn", action_type=action_type)
        # Optionally advance game time, trigger NPC turns etc. handled elsewhere (e.g., MainLoop after this returns True)

        if hasattr(gs, "expedition") and gs.expedition:
            can_trigger_completion = action_type in {"wait", "survey"}
            if (
                can_trigger_completion
                and gs.expedition.cave_entered
                and gs.expedition.discovery_recorded
                and not gs.expedition.loop_completed
            ):
                from game.expedition.resolvers import is_player_at_starting_port

                if is_player_at_starting_port(gs):
                    gs.expedition.returned_to_port = True
                    gs.expedition.loop_completed = True
                    gs.add_message(
                        "Expedition complete: first cave surveyed and route back to port confirmed.",
                        (0, 255, 0),
                    )
    else:
        log.debug("Player action did not result in turn", action_type=action_type)

    return player_acted
