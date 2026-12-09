# Dungeon/shaper.py - Revised for main.py orchestration & GameRNG

import math
import sys

# Removed 'random' import
import time
import traceback
from collections.abc import Callable

# Use modern type hints
from typing import Any

import numpy as np
import polars as pl
from numba import njit
from scipy.ndimage import distance_transform_edt  # type: ignore[import-untyped]
from scipy.ndimage import label as ndi_label  # type: ignore[import-untyped]
from scipy.signal import convolve2d  # type: ignore[import-untyped]
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from common.constants import Material

# Import GameRNG using relative path
# Fallback removed
from utils.game_rng import GameRNG

HAS_SCIPY = True


try:
    from skimage.draw import disk as sk_draw_disk
    from skimage.draw import ellipse as sk_ellipse
    from skimage.draw import ellipse_perimeter as sk_ellipse_perimeter
    from skimage.draw import line as sk_line
    from skimage.draw import polygon as sk_polygon
    from skimage.graph import MCP

    HAS_ELLIPSE_PERIMETER = True
    from skimage.morphology import dilation as sk_morphology_dilation
    from skimage.morphology import disk as sk_morphology_disk

    HAS_SKIMAGE = True
except ImportError:
    HAS_ELLIPSE_PERIMETER = False
    HAS_SKIMAGE = False
    print("ERROR: scikit-image not found. Rasterization/Morphology cannot proceed.")

#     HAS_PERLIN = True
# except ImportError:
#     HAS_PERLIN = False # Noise blobs will fallback

# === Constants & Configuration ===
GRID_RESOLUTION: float = 1.0
CA_ITERATIONS: int = 8
CA_BIRTH_THRESHOLD: int = 5
CA_SURVIVAL_THRESHOLD: int = 4
DEFAULT_HEIGHT_M: tuple[float, float] = (2.0, 4.0)  # Default height range

CHUNK_PROPERTIES: dict[str, dict[str, tuple[float, float]]] = {
    "smooth": {"width_m": (3, 5), "height_m": (2.5, 3.5)},
    "flat": {"width_m": (4, 7), "height_m": (2.5, 3.5)},
    "steep": {"width_m": (2, 4), "height_m": (3, 5)},
    "rise": {"width_m": (2, 4), "height_m": (3, 4)},
    "cliff": {"width_m": (1, 3), "height_m": (2, 5)},
    "shaft": {"width_m": (1, 2), "height_m": (2, 4)},
    "big_room": {"width_m": (15, 30), "height_m": (4, 8)},
    "pocket": {"width_m": (5, 9), "height_m": (1.5, 3)},
    "pillar_hall": {"width_m": (48, 84), "height_m": (9, 20)},
}
# --- NPY DEBUG DUMP DISABLED ---
ENABLE_NPY_DEBUG_DUMP: bool = False
DEBUG_DUMP_WINDOW_RADIUS: int = 30


# ============================================================
# === HELPER FUNCTIONS (Defined FIRST) ===
# ============================================================


def _get_chunk_properties(type_name: str) -> dict[str, Any]:  # Unchanged
    """Safely gets properties, defaulting to 'smooth' if unknown."""
    base_type = type_name.split(":")[0]
    props = CHUNK_PROPERTIES.get(base_type)
    # Ensure a default height exists even if type is unknown
    default_props = CHUNK_PROPERTIES["smooth"].copy()
    if not props:
        props = default_props
    elif "height_m" not in props:
        props["height_m"] = default_props["height_m"]
    return props


def _assign_chunk_type_and_subtype(  # Unchanged logic
    parent_data: dict, child_data: dict
) -> tuple[str, str | None]:
    """Assigns base chunk type & potential subtype based on features or geometry."""
    feature = parent_data.get("feature")
    if feature and feature.startswith("big_room:"):
        parts = feature.split(":", 1)
        subtype = parts[1] if len(parts) > 1 else None
        return "big_room", subtype
    if feature == "cliff_edge":
        return "cliff", None
    if feature == "shaft_opening":
        return "shaft", None

    # Determine type based on incline
    incline = child_data.get("segment_incline_rate", 0.0)
    if incline < -0.25:
        return "rise", None
    if incline > 0.30:
        return "steep", None
    if abs(incline) < 0.05:
        return "flat", None
    return "smooth", None


def _rasterize_thick_line(  # Unchanged logic
    grid: np.ndarray,
    r0: int,
    c0: int,
    r1: int,
    c1: int,
    thickness_cells: int,
    value: int,
    chunk_type_mask: np.ndarray | None = None,
    type_id: int = 0,
) -> None:
    """Dilate only the bounding box touched by the segment."""
    rr, cc = sk_line(r0, c0, r1, c1)
    rr, cc = _stroke_cells(grid.shape, rr, cc, max(0, thickness_cells // 2))
    grid[rr, cc] = value
    if chunk_type_mask is not None:
        chunk_type_mask[rr, cc] = type_id


def _stroke_cells(
    shape: tuple[int, int], rows: np.ndarray, cols: np.ndarray, radius: int
) -> tuple[np.ndarray, np.ndarray]:
    valid = (rows >= 0) & (rows < shape[0]) & (cols >= 0) & (cols < shape[1])
    rows, cols = rows[valid], cols[valid]
    if not rows.size or radius <= 0:
        return rows, cols
    top = max(0, int(rows.min()) - radius)
    left = max(0, int(cols.min()) - radius)
    bottom = min(shape[0], int(rows.max()) + radius + 1)
    right = min(shape[1], int(cols.max()) + radius + 1)
    mask = np.zeros((bottom - top, right - left), dtype=bool)
    mask[rows - top, cols - left] = True
    rr, cc = np.where(
        sk_morphology_dilation(mask, footprint=sk_morphology_disk(radius))
    )
    return rr + top, cc + left


def _rasterize_polygon(  # Unchanged logic
    grid: np.ndarray,
    r_coords: np.ndarray,
    c_coords: np.ndarray,
    value: int,
    chunk_type_mask: np.ndarray | None = None,
    type_id: int = 0,
) -> None:
    """Rasterizes a filled polygon using skimage."""
    if not HAS_SKIMAGE:
        print("WARN: Polygon requires scikit-image.")
        return
    try:
        # Round coordinates and ensure they are integers for skimage
        rr, cc = sk_polygon(
            np.round(r_coords).astype(int),
            np.round(c_coords).astype(int),
            shape=grid.shape,
        )
        grid[rr, cc] = value
        if chunk_type_mask is not None and chunk_type_mask.shape == grid.shape:
            chunk_type_mask[rr, cc] = type_id
    except Exception as e:
        print(f"Error rasterizing polygon: {e}")


# --- Cavern Rasterization Helpers (Modified to accept and use 'rng') ---
def _rasterize_ellipse_cavern(  # Added rng parameter
    grid: np.ndarray,
    r_center: int,
    c_center: int,
    properties: dict,
    orientation_rad: float,
    value: int,
    chunk_type_mask: np.ndarray,
    type_id: int,
    rng: GameRNG,
):
    """Rasterizes an ellipse, using rng."""
    if not HAS_SKIMAGE:
        return
    # USE rng for random values
    diam1 = rng.get_float(*properties["width_m"])
    diam2 = rng.get_float(*properties["width_m"])
    ry = max(2, int(round(max(diam1, diam2) / 2.0 / GRID_RESOLUTION)))
    rx = max(1, int(round(min(diam1, diam2) / 2.0 / GRID_RESOLUTION)))
    try:
        # Call WITHOUT orientation for compatibility/simplicity
        rr, cc = sk_ellipse(r_center, c_center, ry, rx, shape=grid.shape)
        grid[rr, cc] = value
        chunk_type_mask[rr, cc] = type_id
    except Exception as e:
        print(f"Error drawing ellipse cavern: {e}")


def _rasterize_rect_cavern(  # Added rng parameter
    grid: np.ndarray,
    r_center: int,
    c_center: int,
    properties: dict,
    orientation_rad: float,
    value: int,
    chunk_type_mask: np.ndarray,
    type_id: int,
    rng: GameRNG,
):
    """Rasterizes a rectangle, using rng."""
    if not HAS_SKIMAGE:
        return
    # USE rng for random values
    rect_len = rng.get_float(*properties["width_m"])
    rect_wid = rng.get_float(*properties["width_m"]) * rng.get_float(0.5, 0.9)
    h_cells = max(3, int(round(rect_len / GRID_RESOLUTION)))
    w_cells = max(3, int(round(rect_wid / GRID_RESOLUTION)))
    cos_o = math.cos(orientation_rad)
    sin_o = math.sin(orientation_rad)
    hh = h_cells / 2.0
    hw = w_cells / 2.0
    # Calculate corner coordinates
    corners_r = np.array(
        [
            r_center + hh * sin_o - hw * cos_o,
            r_center + hh * sin_o + hw * cos_o,
            r_center - hh * sin_o + hw * cos_o,
            r_center - hh * sin_o - hw * cos_o,
        ]
    )
    corners_c = np.array(
        [
            c_center + hh * cos_o + hw * sin_o,
            c_center + hh * cos_o - hw * sin_o,
            c_center - hh * cos_o - hw * sin_o,
            c_center - hh * cos_o + hw * sin_o,
        ]
    )
    # Call polygon rasterizer
    _rasterize_polygon(grid, corners_r, corners_c, value, chunk_type_mask, type_id)


def _rasterize_multicircle_cavern(  # Added rng parameter
    grid: np.ndarray,
    r_center: int,
    c_center: int,
    properties: dict,
    value: int,
    chunk_type_mask: np.ndarray,
    type_id: int,
    rng: GameRNG,
):
    """Rasterizes multiple overlapping circles, using rng."""
    if not HAS_SKIMAGE:
        return
    # USE rng for random values
    num_lobes = rng.get_int(2, 5)
    base_radius_m = rng.get_float(*properties["width_m"]) / (1.0 + 0.5 * num_lobes)
    base_radius_cells = max(3, int(round(base_radius_m / GRID_RESOLUTION)))
    max_offset = base_radius_cells * 0.8
    temp_mask = np.zeros_like(grid, dtype=bool)
    for _ in range(num_lobes):
        offset_angle = rng.get_float(0, 2 * math.pi)
        offset_dist = rng.get_float(0, max_offset)
        lobe_r = r_center + offset_dist * math.sin(offset_angle)
        lobe_c = c_center + offset_dist * math.cos(offset_angle)
        lobe_rad = int(round(base_radius_cells * rng.get_float(0.6, 1.4)))
        try:
            rr, cc = sk_draw_disk(
                (int(lobe_r), int(lobe_c)), radius=max(1, lobe_rad), shape=grid.shape
            )
            temp_mask[rr, cc] = True
        except Exception as e:
            print(f"Error drawing disk lobe: {e}")
    grid[temp_mask] = value
    chunk_type_mask[temp_mask] = type_id


# Removed _get_noise_func (now uses rng.noise_2d)


def _rasterize_noisy_ellipse_cavern(  # Added rng parameter
    grid: np.ndarray,
    r_center: int,
    c_center: int,
    properties: dict,
    orientation_rad: float,  # Keep orientation for noise calculation if needed
    value: int,
    chunk_type_mask: np.ndarray,
    type_id: int,
    rng: GameRNG,
):
    """Rasterizes a noise-perturbed ellipse, using rng for noise."""
    if not HAS_SKIMAGE:
        return
    # USE rng for random values
    ry = max(
        3, int(round(rng.get_float(*properties["height_m"]) / 2.0 / GRID_RESOLUTION))
    )
    rx = max(
        3, int(round(rng.get_float(*properties["width_m"]) / 2.0 / GRID_RESOLUTION))
    )

    base_rr, base_cc = np.array([]), np.array([])
    try:  # Generate perimeter points (axis-aligned)
        if HAS_ELLIPSE_PERIMETER:
            # Generate perimeter without orientation for base shape
            base_rr, base_cc = sk_ellipse_perimeter(
                r_center, c_center, ry, rx, shape=grid.shape
            )
        else:  # Fallback using linspace
            t = np.linspace(0, 2 * np.pi, 100, endpoint=False)
            st, ct = np.sin(t), np.cos(t)
            base_c_raw = c_center + rx * ct
            base_r_raw = r_center + ry * st
            base_r_int, base_c_int = (
                np.round(base_r_raw).astype(int),
                np.round(base_c_raw).astype(int),
            )
            # Filter points within bounds
            valid = (
                (base_r_int >= 0)
                & (base_r_int < grid.shape[0])
                & (base_c_int >= 0)
                & (base_c_int < grid.shape[1])
            )
            if np.any(valid):
                # Get unique valid points
                points = np.unique(
                    np.column_stack((base_r_int[valid], base_c_int[valid])), axis=0
                )
                base_rr, base_cc = points[:, 0], points[:, 1]
    except Exception as e:
        print(f"Error generating ellipse perimeter: {e}")

    if len(base_rr) == 0:
        print("WARN: No points for noisy ellipse boundary.")
        return

    perturbed_r, perturbed_c = base_rr.astype(float), base_cc.astype(float)
    try:
        # USE GameRNG noise
        scale = max(ry, rx) * rng.get_float(0.05, 0.20)
        freq = rng.get_float(0.05, 0.2)
        # Use distinct offsets or dimensions for r and c noise
        noise_seed_offset = int(r_center + c_center)  # Simple offset based on position

        displace_r = scale * np.array(
            [
                rng.noise_2d(r, c, scale=1.0 / freq, seed_offset=noise_seed_offset)
                for r, c in zip(base_rr, base_cc, strict=False)
            ]
        )
        # Add a different offset for c displacement for variety
        displace_c = scale * np.array(
            [
                rng.noise_2d(
                    c, r, scale=1.0 / freq, seed_offset=noise_seed_offset + 100
                )
                for r, c in zip(base_rr, base_cc, strict=False)
            ]
        )

        perturbed_r += displace_r
        perturbed_c += displace_c
    except Exception as e:
        print(f"Error applying GameRNG noise: {e}")

    _rasterize_polygon(grid, perturbed_r, perturbed_c, value, chunk_type_mask, type_id)


def _rasterize_noise_blob_cavern(  # Added rng parameter
    grid: np.ndarray,
    r_center: int,
    c_center: int,
    properties: dict,
    value: int,
    chunk_type_mask: np.ndarray,
    type_id: int,
    rng: GameRNG,
):
    """Rasterizes a noise blob using GameRNG noise."""
    # USE GameRNG for size
    size_m = rng.get_float(*properties["width_m"])
    size_cells = max(10, int(round(size_m / GRID_RESOLUTION)))
    radius = size_cells // 2

    # Calculate bounds safely
    r_min, r_max = max(0, r_center - radius), min(grid.shape[0], r_center + radius + 1)
    c_min, c_max = max(0, c_center - radius), min(grid.shape[1], c_center + radius + 1)
    if r_min >= r_max or c_min >= c_max:
        return  # Area is zero or invalid

    # Generate noise values using GameRNG noise
    noise_vals = np.zeros((r_max - r_min, c_max - c_min), dtype=np.float64)
    freq = rng.get_float(3.0, 8.0) / size_cells  # Use rng
    noise_seed_offset = int(r_center + c_center)  # Simple offset
    try:
        for r_idx, r_world in enumerate(range(r_min, r_max)):
            for c_idx, c_world in enumerate(range(c_min, c_max)):
                noise_vals[r_idx, c_idx] = rng.noise_2d(
                    r_world, c_world, scale=1.0 / freq, seed_offset=noise_seed_offset
                )
    except Exception as e:
        print(f"Error generating GameRNG noise field: {e}")
        # Fallback? Or just continue with potentially zeros?
        # Let's continue, might result in smaller blob

    # Create blob mask
    threshold = rng.get_float(0.0, 0.25)  # Use rng
    blob_mask = noise_vals > threshold

    # Ensure center point is included
    center_r_idx, center_c_idx = r_center - r_min, c_center - c_min
    if (
        0 <= center_r_idx < blob_mask.shape[0]
        and 0 <= center_c_idx < blob_mask.shape[1]
    ):
        blob_mask[center_r_idx, center_c_idx] = True

    # Apply mask to grid and type_mask
    grid_slice = (slice(r_min, r_max), slice(c_min, c_max))
    try:
        grid[grid_slice][blob_mask] = value
        chunk_type_mask[grid_slice][blob_mask] = type_id
    except IndexError:
        print(
            f"Warn: Index error assigning noise blob mask. Slice: {grid_slice}, "
            f"Mask Shape: {blob_mask.shape}"
        )
    except Exception as e:
        print(f"Error assigning noise blob mask: {e}")


def _rasterize_pillar_hall(
    grid: np.ndarray,
    row: int,
    col: int,
    properties: dict[str, tuple[float, float]],
    orientation: float,
    value: int,
    types: np.ndarray,
    type_id: int,
    rng: GameRNG,
) -> None:
    """An elongated vault with freestanding rock pillars and routes on both sides."""
    length = rng.get_float(*properties["width_m"]) / (2 * GRID_RESOLUTION)
    width = length * rng.get_float(0.38, 0.58)
    extent = math.ceil(length)
    top, left = max(0, row - extent), max(0, col - extent)
    bottom, right = min(grid.shape[0], row + extent + 1), min(
        grid.shape[1], col + extent + 1
    )
    dy, dx = np.ogrid[top - row : bottom - row, left - col : right - col]
    along = dx * math.cos(orientation) + dy * math.sin(orientation)
    across = dy * math.cos(orientation) - dx * math.sin(orientation)
    floor = (along / length) ** 2 + (across / width) ** 2 <= 1
    for fraction in (-0.50, 0.0, 0.50):
        offset = rng.get_float(-0.35, 0.35) * width
        radius = max(2.5, width * 0.24)
        floor &= (along - fraction * length) ** 2 + (across - offset) ** 2 > radius**2
    grid[top:bottom, left:right][floor] = value
    types[top:bottom, left:right][floor] = type_id


# --- Map cavern subtype names to functions ---
CAVERN_GENERATORS: dict[str, Callable] = {
    "ellipse": _rasterize_ellipse_cavern,
    "pocket": _rasterize_ellipse_cavern,
    "pillar_hall": _rasterize_pillar_hall,
    "rectangle": _rasterize_rect_cavern,
    "multi_circle": _rasterize_multicircle_cavern,
    "noisy_ellipse": _rasterize_noisy_ellipse_cavern,
    "noise_blob": _rasterize_noise_blob_cavern,
}

# --- NPY Dump Helper (Removed) ---


# --- Grid Initialization Helpers (Unchanged Logic) ---
def _calculate_grid_bounds(
    nodes: list[dict],
) -> tuple[int, int, int, int] | None:  # Unchanged logic
    """Calculates the required grid bounds based on node coordinates."""
    try:
        all_x = [n["x"] for n in nodes if not math.isnan(n.get("x", float("nan")))]
        all_y = [n["y"] for n in nodes if not math.isnan(n.get("y", float("nan")))]
        if not all_x or not all_y:
            print("Error: No valid coordinates found for bounds calculation.")
            return None
        min_x, max_x = min(all_x), max(all_x)
        min_y, max_y = min(all_y), max(all_y)
    except Exception as e:
        print(f"Error calculating bounds: {e}")
        return None

    # Add padding around the min/max coordinates
    padding = 15
    if any(n.get("feature") == "big_room:pillar_hall" for n in nodes):
        padding = max(
            padding,
            math.ceil(
                CHUNK_PROPERTIES["pillar_hall"]["width_m"][1] / (2 * GRID_RESOLUTION)
            )
            + 2,
        )
    origin_offset_x = int(np.floor(min_x / GRID_RESOLUTION)) - padding
    origin_offset_y = int(np.floor(min_y / GRID_RESOLUTION)) - padding
    max_gx = int(np.ceil(max_x / GRID_RESOLUTION)) + padding
    max_gy = int(np.ceil(max_y / GRID_RESOLUTION)) + padding

    grid_width = max_gx - origin_offset_x
    grid_height = max_gy - origin_offset_y

    print(
        f"Grid Params: Offset=({origin_offset_x}, {origin_offset_y}), "
        f"Width={grid_width}, Height={grid_height}"
    )

    if grid_width <= 0 or grid_height <= 0:
        print("Error: Invalid grid dimensions calculated (non-positive).")
        return None

    return grid_width, grid_height, origin_offset_x, origin_offset_y


def _initialize_grids(
    height: int, width: int
) -> (
    tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, int]] | None
):  # Unchanged logic
    """Initializes the main grid, depth grid, and type grid."""
    try:
        grid = np.full((height, width), Material.SOLID_ROCK, dtype=np.int8)
        depth_grid = np.full((height, width), np.nan, dtype=np.float32)
        # Map chunk type names to integer IDs for the type grid
        chunk_type_names = list(CHUNK_PROPERTIES.keys())
        chunk_type_map = {name: i + 1 for i, name in enumerate(chunk_type_names)}
        type_grid = np.zeros((height, width), dtype=np.uint8)
        return grid, depth_grid, type_grid, chunk_type_map
    except (MemoryError, ValueError) as e:
        print(f"Error allocating grids (H:{height}, W:{width}): {e}")
        return None


# --- Rasterize Segment (Modified to accept/pass rng, removed NPY dumps) ---
def _rasterize_segment(  # Added rng parameter
    segment_index: int,
    parent_data: dict,
    child_node_data: dict,
    grid: np.ndarray,
    depth_grid: np.ndarray,
    type_grid: np.ndarray,
    chunk_type_map: dict[str, int],
    origin_offset_x: int,
    origin_offset_y: int,
    rng: GameRNG,
):
    """Determines type, calculates coords, dispatches rasterization, interpolates depth."""
    # Removed global debug dump variables
    grid_height, grid_width = grid.shape
    try:
        # Determine segment type and properties
        chunk_base_type, chunk_subtype = _assign_chunk_type_and_subtype(
            parent_data, child_node_data
        )
        profile = (
            chunk_subtype
            if chunk_subtype in {"pocket", "pillar_hall"}
            else chunk_base_type
        )
        properties = _get_chunk_properties(profile)
        chunk_type_id: int = chunk_type_map.get(profile) or chunk_type_map.get(
            "smooth", 1
        )

        # Get parent and child coordinates, check for NaN
        p_x, p_y = parent_data.get("x", 0.0), parent_data.get("y", 0.0)
        c_x, c_y = child_node_data.get("x", p_x), child_node_data.get("y", p_y)
        if math.isnan(p_x) or math.isnan(p_y) or math.isnan(c_x) or math.isnan(c_y):
            print(
                f"Warn: NaN coords in segment {parent_data['id']}->{child_node_data['id']}. Skipping."
            )
            return

        # Convert world coords to grid coords, clamping to bounds
        p_gx_clamped = max(
            0,
            min(grid_width - 1, int(round((p_x / GRID_RESOLUTION) - origin_offset_x))),
        )
        p_gy_clamped = max(
            0,
            min(grid_height - 1, int(round((p_y / GRID_RESOLUTION) - origin_offset_y))),
        )
        c_gx_clamped = max(
            0,
            min(grid_width - 1, int(round((c_x / GRID_RESOLUTION) - origin_offset_x))),
        )
        c_gy_clamped = max(
            0,
            min(grid_height - 1, int(round((c_y / GRID_RESOLUTION) - origin_offset_y))),
        )

        # --- Removed NPY Debug Dump Logic ---

        width_cells = 0  # Default width
        if chunk_base_type != "big_room":
            # USE rng for random values
            width_m = rng.get_float(*properties["width_m"])
            width_cells = max(1, int(round(width_m / GRID_RESOLUTION)))

        # --- Rasterization based on type ---
        if chunk_base_type == "cliff":
            # Simple rectangle for cliff edge point
            r_min = max(0, p_gy_clamped - width_cells // 2)
            r_max = min(grid_height, p_gy_clamped + width_cells // 2 + 1)
            c_min = max(0, p_gx_clamped - width_cells // 2)
            c_max = min(grid_width, p_gx_clamped + width_cells // 2 + 1)
            if r_max > r_min and c_max > c_min:
                grid[r_min:r_max, c_min:c_max] = Material.CLIFF_EDGE
                depth_grid[r_min:r_max, c_min:c_max] = parent_data["depth_m"]
                type_grid[r_min:r_max, c_min:c_max] = chunk_type_id
        elif chunk_base_type == "shaft":
            # Simple rectangle for shaft opening point
            r_min = max(0, p_gy_clamped - width_cells // 2)
            r_max = min(grid_height, p_gy_clamped + width_cells // 2 + 1)
            c_min = max(0, p_gx_clamped - width_cells // 2)
            c_max = min(grid_width, p_gx_clamped + width_cells // 2 + 1)
            if r_max > r_min and c_max > c_min:
                grid[r_min:r_max, c_min:c_max] = Material.SHAFT_OPENING
                depth_grid[r_min:r_max, c_min:c_max] = parent_data["depth_m"]
                type_grid[r_min:r_max, c_min:c_max] = chunk_type_id
        elif chunk_base_type == "big_room":
            cavern_func = CAVERN_GENERATORS.get(chunk_subtype)
            if cavern_func:
                orientation = math.atan2(
                    c_gy_clamped - p_gy_clamped, c_gx_clamped - p_gx_clamped
                )
                # --- Pass rng down to cavern function ---
                # Adjusted dispatch logic slightly for clarity
                if chunk_subtype in [
                    "ellipse",
                    "rectangle",
                    "noisy_ellipse",
                    "pocket",
                    "pillar_hall",
                ]:
                    cavern_func(
                        grid,
                        p_gy_clamped,
                        p_gx_clamped,
                        properties,
                        orientation,
                        Material.CAVE_FLOOR,
                        type_grid,
                        chunk_type_id,
                        rng,  # Pass rng
                    )
                elif chunk_subtype in ["multi_circle", "noise_blob"]:
                    cavern_func(
                        grid,
                        p_gy_clamped,
                        p_gx_clamped,
                        properties,
                        Material.CAVE_FLOOR,
                        type_grid,
                        chunk_type_id,
                        rng,  # Pass rng
                    )
                else:
                    print(
                        f"ERROR: Unhandled cavern function for subtype '{chunk_subtype}'"
                    )
                # Assign depth to newly painted floor cells within the cavern
                newly_painted_mask = (
                    (type_grid == chunk_type_id)
                    & np.isnan(depth_grid)
                    & (grid == Material.CAVE_FLOOR)
                )
                depth_grid[newly_painted_mask] = parent_data.get("depth_m", 0.0)
            else:  # Fallback if subtype unknown
                print(
                    f"Warning: Unknown big_room subtype '{chunk_subtype}'. "
                    "Drawing wide passage."
                )
                width_m = rng.get_float(*properties["width_m"])  # Use rng
                width_cells = max(1, int(round(width_m / GRID_RESOLUTION)))
                _rasterize_thick_line(
                    grid,
                    p_gy_clamped,
                    p_gx_clamped,
                    c_gy_clamped,
                    c_gx_clamped,
                    width_cells,
                    Material.CAVE_FLOOR,
                    type_grid,
                    chunk_type_id,
                )
                # Depth handled below for passages
        else:  # Natural cave passage types (smooth, flat, steep, rise)
            _rasterize_thick_line(
                grid,
                p_gy_clamped,
                p_gx_clamped,
                c_gy_clamped,
                c_gx_clamped,
                width_cells,
                Material.CAVE_FLOOR,
                type_grid,
                chunk_type_id,
            )

        # --- Depth Interpolation (for passages and big_room fallback) ---
        # Skip for cliffs/shafts (depth assigned at point) and successfully generated big rooms
        if chunk_base_type not in ["cliff", "shaft"] and not (
            chunk_base_type == "big_room" and cavern_func and chunk_subtype
        ):
            # Ensure width_cells has a value
            if width_cells == 0:  # Fallback if big_room had unknown subtype
                default_props = _get_chunk_properties("smooth")
                width_m = rng.get_float(*default_props["width_m"])  # Use rng
                width_cells = max(1, int(round(width_m / GRID_RESOLUTION)))

            # Calculate bounding box for interpolation efficiently
            r_min_bb = max(0, min(p_gy_clamped, c_gy_clamped) - width_cells)
            r_max_bb = min(
                grid_height, max(p_gy_clamped, c_gy_clamped) + width_cells + 1
            )
            c_min_bb = max(0, min(p_gx_clamped, c_gx_clamped) - width_cells)
            c_max_bb = min(
                grid_width, max(p_gx_clamped, c_gx_clamped) + width_cells + 1
            )

            if r_min_bb >= r_max_bb or c_min_bb >= c_max_bb:
                return  # Skip if bounding box is invalid

            sub_grid_slice = (slice(r_min_bb, r_max_bb), slice(c_min_bb, c_max_bb))

            # Find relevant cells within the bounding box
            mask = (
                (grid[sub_grid_slice] == Material.CAVE_FLOOR)
                & (type_grid[sub_grid_slice] == chunk_type_id)
                & (np.isnan(depth_grid[sub_grid_slice]))
            )
            potential_indices_r, potential_indices_c = np.where(mask)

            if len(potential_indices_r) > 0:
                # Convert sub-grid indices back to full grid indices
                painted_r = potential_indices_r + r_min_bb
                painted_c = potential_indices_c + c_min_bb

                # Perform interpolation (vectorized)
                seg_vec_r = float(c_gy_clamped - p_gy_clamped)
                seg_vec_c = float(c_gx_clamped - p_gx_clamped)
                seg_len_sq = seg_vec_r**2 + seg_vec_c**2
                interp_factor = 0.0  # Default if segment length is zero

                if seg_len_sq > 1e-6:  # Avoid division by zero
                    dot_product = (painted_r - p_gy_clamped) * seg_vec_r + (
                        painted_c - p_gx_clamped
                    ) * seg_vec_c
                    interp_factor = np.clip(dot_product / seg_len_sq, 0.0, 1.0)

                parent_depth = parent_data.get("depth_m", 0.0)
                child_depth = child_node_data.get("depth_m", parent_depth)
                interpolated_depth = (
                    parent_depth + (child_depth - parent_depth) * interp_factor
                )

                depth_grid[painted_r, painted_c] = interpolated_depth

        # --- Removed NPY Dump Call ---

    except Exception as e:
        print(
            f"Error rasterizing segment {segment_index} "
            f"({parent_data.get('id', '?')}- >{child_node_data.get('id', '?')})"
            f": {e}"
        )
        # traceback.print_exc() # Uncomment for full traceback during debugging


# ============================================================
# === MAIN ORCHESTRATING FUNCTIONS (Modified to accept/pass rng) ===
# ============================================================


def initialize_cave_grid(  # Added rng parameter
    augmented_nodes: list[dict], augmented_node_map: dict[int, dict], rng: GameRNG
) -> tuple[np.ndarray | None, np.ndarray | None, np.ndarray | None, tuple[int, int]]:
    """Creates initial 2D grid footprint by orchestrating helper functions."""
    # Removed global debug dump variables
    if not augmented_nodes:
        print("Error: No nodes provided for grid initialization.")
        return None, None, None, (0, 0)

    print("Initializing cave grid (refactored)...")
    bounds_info = _calculate_grid_bounds(augmented_nodes)
    if bounds_info is None:
        return None, None, None, (0, 0)

    grid_width, grid_height, origin_offset_x, origin_offset_y = bounds_info
    grid_data = _initialize_grids(grid_height, grid_width)
    if grid_data is None:
        return None, None, None, (0, 0)

    grid, depth_grid, type_grid, chunk_type_map = grid_data
    origin = (origin_offset_x, origin_offset_y)
    exits: list[tuple[dict[str, Any], dict[str, Any]]] = []
    first_child: dict[int, dict[str, Any]] = {}

    def paint(source: dict[str, Any], destination: dict[str, Any]) -> None:
        _rasterize_segment(
            destination["id"],
            source,
            destination,
            grid,
            depth_grid,
            type_grid,
            chunk_type_map,
            *origin,
            rng,
        )

    for node in augmented_nodes:
        parent = augmented_node_map.get(node.get("parent_id"))
        if parent is not None:
            first_child.setdefault(parent["id"], node)
            feature = parent.get("feature") or ""
            if feature.startswith("big_room:") or feature == "shaft_opening":
                exits.append((parent, node))
            elif feature != "cliff_edge":
                paint(parent, node)
        target = augmented_node_map.get(node.get("linked_node_id"))
        if target is not None:
            exits.append((node, target))

    # A feature belongs to a node, including branch tips. One footprint serves
    # all its exits. Paint fixed barriers after rooms so a room cannot erase them.
    for node in augmented_nodes:
        if (node.get("feature") or "").startswith("big_room:"):
            facing = (
                first_child.get(node["id"])
                or augmented_node_map.get(node.get("parent_id"))
                or node
            )
            paint(node, facing)
    for node in augmented_nodes:
        if node.get("feature") in {"shaft_opening", "cliff_edge"}:
            paint(node, node)
    for source, destination in exits:
        _join_tiles(
            grid,
            depth_grid,
            type_grid,
            _node_tile(source, origin, grid.shape),
            _node_tile(destination, origin, grid.shape),
            source.get("depth_m", 0.0),
            destination.get("depth_m", 0.0),
            2,
            chunk_type_map["smooth"],
        )

    if len(augmented_nodes) == 1 and not np.any(grid):
        node = augmented_nodes[0]
        row, col = _node_tile(node, origin, grid.shape)
        rr, cc = sk_draw_disk((row, col), radius=3, shape=grid.shape)
        grid[rr, cc] = Material.CAVE_FLOOR
        depth_grid[rr, cc] = node.get("depth_m", 0.0)
        type_grid[rr, cc] = chunk_type_map["pocket"]

    return grid, depth_grid, type_grid, (origin_offset_x, origin_offset_y)


@njit(cache=True)
def _run_ca_step_numpy(grid: np.ndarray) -> np.ndarray:
    """Numba CA step that only mutates ordinary cave floor and solid rock."""
    new_grid = grid.copy()
    height, width = grid.shape

    for r in range(height):
        for c in range(width):
            tile = grid[r, c]

            protected = (
                tile == Material.SHAFT_OPENING
                or tile == Material.CLIFF_EDGE
                or tile == Material.DOOR_CLOSED
                or tile == Material.DOOR_OPEN
            )
            if protected:
                continue

            floor_neighbors = 0
            for dr in range(-1, 2):
                for dc in range(-1, 2):
                    if dr == 0 and dc == 0:
                        continue

                    nr = r + dr
                    nc = c + dc

                    if 0 <= nr < height and 0 <= nc < width:
                        neighbor = grid[nr, nc]
                        if (
                            neighbor == Material.CAVE_FLOOR
                            or neighbor == Material.SHAFT_OPENING
                            or neighbor == Material.DOOR_OPEN
                        ):
                            floor_neighbors += 1

            if tile == Material.SOLID_ROCK:
                if floor_neighbors >= CA_BIRTH_THRESHOLD:
                    new_grid[r, c] = Material.CAVE_FLOOR
            elif tile == Material.CAVE_FLOOR:
                if floor_neighbors < CA_SURVIVAL_THRESHOLD:
                    new_grid[r, c] = Material.SOLID_ROCK

    return new_grid


def _run_ca_step_scipy(grid: np.ndarray) -> np.ndarray:
    """SciPy CA step that only mutates ordinary cave floor and solid rock."""
    kernel = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]])

    floor_like = (
        (grid == Material.CAVE_FLOOR)
        | (grid == Material.SHAFT_OPENING)
        | (grid == Material.DOOR_OPEN)
    )

    mutable_floor = grid == Material.CAVE_FLOOR
    mutable_rock = grid == Material.SOLID_ROCK

    protected = (
        (grid == Material.SHAFT_OPENING)
        | (grid == Material.CLIFF_EDGE)
        | (grid == Material.DOOR_CLOSED)
        | (grid == Material.DOOR_OPEN)
    )

    floor_neighbor_count = convolve2d(
        floor_like,
        kernel,
        mode="same",
        boundary="fill",
        fillvalue=0,
    )

    born = mutable_rock & (floor_neighbor_count >= CA_BIRTH_THRESHOLD)
    survived_floor = mutable_floor & (floor_neighbor_count >= CA_SURVIVAL_THRESHOLD)

    new_grid = grid.copy()

    # Only ordinary cave floor can die.
    new_grid[mutable_floor & ~survived_floor] = Material.SOLID_ROCK

    # Only solid rock can become ordinary cave floor.
    new_grid[born] = Material.CAVE_FLOOR

    # Restore protected semantic tiles exactly.
    new_grid[protected] = grid[protected]

    return new_grid


def run_cellular_automata(  # Unchanged logic
    initial_grid: np.ndarray, iterations: int = CA_ITERATIONS
) -> np.ndarray | None:
    """Applies CA rules using best available method."""
    if initial_grid is None:
        return None
    print(f"Running CA for {iterations} iterations...")
    grid = initial_grid.copy()
    ca_step_func = None
    if HAS_SCIPY:
        print("Using SciPy convolution for CA.")
        ca_step_func = _run_ca_step_scipy
    # elif HAS_NUMBA: # Numba JIT for CA step might need explicit type signatures
    #     print("Using Numba loop for CA.")
    #     ca_step_func = _run_ca_step_numpy
    else:
        print("Warning: SciPy not found. Using slower NumPy loop for CA.")
        # Fallback to a pure python/numpy loop if Numba isn't easily applied or available
        # For simplicity, let's assume SciPy exists or fail if not.
        # If a pure Python fallback is needed, implement _run_ca_step_numpy without @njit
        print("ERROR: SciPy required for CA step.")
        return initial_grid  # Or return None?

    if ca_step_func:
        for i in range(iterations):
            try:
                grid = ca_step_func(grid)
            except Exception as e:
                print(f"Error CA step {i + 1}: {e}")
                traceback.print_exc()  # Show full traceback
                return grid  # Return current state on error
    print("CA finished.")
    return grid


def create_map_dataframe(  # Added rng parameter
    final_grid: np.ndarray,
    depth_grid: np.ndarray,
    type_grid: np.ndarray,
    origin_offset: tuple[int, int],
    rng: GameRNG,
) -> pl.DataFrame | None:
    """Creates final Polars DataFrame including chamber IDs and open_above calculation."""
    if final_grid is None or depth_grid is None or type_grid is None:
        return None
    print("Creating DataFrame from final grid...")
    height, width = final_grid.shape
    ox, oy = origin_offset

    # Find indices of non-rock cells efficiently
    non_rock_y, non_rock_x = np.where(final_grid != Material.SOLID_ROCK)
    num_non_rock = len(non_rock_y)
    if num_non_rock == 0:
        print("Warning: No non-rock cells found to create DataFrame.")
        return pl.DataFrame()  # Return empty DataFrame

    print(f"Found {num_non_rock} non-rock cells.")

    # Extract data for non-rock cells
    mat_ids = final_grid[non_rock_y, non_rock_x]
    floor_depths_extracted = depth_grid[non_rock_y, non_rock_x]
    type_ids = type_grid[non_rock_y, non_rock_x]

    # Calculate world coordinates
    col_x = (non_rock_x + ox) * GRID_RESOLUTION
    col_y = (non_rock_y + oy) * GRID_RESOLUTION

    # Prepare basic columns
    col_floor_depth = np.nan_to_num(floor_depths_extracted, nan=0.0).round(2)
    # Ensure material ID uses an appropriate unsigned type
    col_mat_id = mat_ids.astype(np.uint16)
    # Define walkable based on material ID (e.g., excluding rock, cliffs)
    # Use central constants
    walkable_mask = (col_mat_id != Material.SOLID_ROCK) & (
        col_mat_id != Material.CLIFF_EDGE
    )
    col_walkable = walkable_mask & (col_mat_id != Material.DOOR_CLOSED)

    ranges = np.array(
        [
            CHUNK_PROPERTIES["smooth"]["height_m"],
            *(props["height_m"] for props in CHUNK_PROPERTIES.values()),
            DEFAULT_HEIGHT_M,
        ]
    )
    low, high = ranges[np.minimum(type_ids.astype(np.intp), len(ranges) - 1)].T
    samples = np.asarray(rng.get_floats(0.0, 1.0, num_non_rock))
    col_height = np.round(low + (high - low) * samples, 2).astype(np.float32)

    # Calculate ceiling depth
    col_ceil_depth = (col_floor_depth - col_height).round(2)

    # --- Chamber ID Calculation ---
    col_chamber_id = np.zeros(num_non_rock, dtype=np.int32)  # Default to 0 or -1?
    if HAS_SCIPY:
        print("Calculating cardinally connected walkable regions...")
        # Create boolean grid based on walkable status from DataFrame column
        walkable_grid_for_label = np.zeros(final_grid.shape, dtype=bool)
        walkable_grid_for_label[non_rock_y, non_rock_x] = (
            col_walkable  # Use derived walkable status
        )

        try:
            labeled_grid, num_chambers = ndi_label(walkable_grid_for_label)
            print(f"Found {num_chambers} distinct chambers.")
            # Extract chamber IDs for the non-rock cells
            col_chamber_id = labeled_grid[non_rock_y, non_rock_x].astype(np.int32)
        except Exception as e:
            print(f"Error during Chamber ID calculation: {e}")
            col_chamber_id.fill(-1)  # Indicate error
    else:
        print("Warning: SciPy not found, cannot calculate Chamber IDs.")
        col_chamber_id.fill(-1)  # Indicate missing

    # --- Create Polars DataFrame ---
    try:
        map_data = pl.DataFrame(
            {
                "x": col_x,  # Should be float for world coords
                "y": col_y,  # Should be float for world coords
                "floor_depth": col_floor_depth,
                "floor_elevation": -np.floor(
                    col_floor_depth.astype(np.float64) + 0.5
                ).astype(np.int32),
                "height": col_height,
                "ceiling_depth": col_ceil_depth,
                "material_id": col_mat_id,
                "walkable": col_walkable,
                "chamber_id": col_chamber_id,
                "open_above": True,  # Placeholder - Assume True for single stratum
                "features": np.uint32(0),  # Placeholder bitmask
                "tags": np.uint32(0),  # Placeholder bitmask
                "stratum_index": np.uint8(0),  # Placeholder - Assume stratum 0
            }
        )
        print("Initial DataFrame created.")

        # --- Calculate 'open_above' (Placeholder) ---
        # TODO: Refine 'open_above' when multi-strata are implemented
        print("Calculating 'open_above' column (placeholder)...")
        # For now, assume all floor cells are open above in single stratum
        # map_data = map_data.with_columns(pl.lit(True).alias("open_above"))
        print("Calculated 'open_above' column.")

    except Exception as e:
        print(f"Error creating DataFrame or calculating open_above: {e}")
        traceback.print_exc()
        return None

    return map_data


def _is_walkable_grid(grid: np.ndarray) -> np.ndarray:
    """Return walkable cells for connectivity repair."""
    return (
        (grid == Material.CAVE_FLOOR)
        | (grid == Material.SHAFT_OPENING)
        | (grid == Material.DOOR_OPEN)
    )


def _nearest_valid_depth(depth_grid: np.ndarray, row: int, col: int) -> float:
    """Return a usable nearby depth value, falling back to 0.0."""
    value = float(depth_grid[row, col])
    if np.isfinite(value):
        return value

    radius = 6
    row_min = max(0, row - radius)
    row_max = min(depth_grid.shape[0], row + radius + 1)
    col_min = max(0, col - radius)
    col_max = min(depth_grid.shape[1], col + radius + 1)

    window = depth_grid[row_min:row_max, col_min:col_max]
    finite_values = window[np.isfinite(window)]
    if finite_values.size == 0:
        return 0.0

    return float(finite_values[0])


def _join_tiles(
    grid: np.ndarray,
    depths: np.ndarray,
    types: np.ndarray,
    start: tuple[int, int],
    end: tuple[int, int],
    start_depth: float,
    end_depth: float,
    radius: int,
    type_id: int,
) -> bool:
    """Excavate a cardinally traversable stroke, preserving all existing terrain."""
    rows, cols = sk_line(*start, *end)
    diagonal = (np.diff(rows) != 0) & (np.diff(cols) != 0)
    center_r = np.concatenate((rows, rows[:-1][diagonal]))
    center_c = np.concatenate((cols, cols[1:][diagonal]))
    terrain = grid[center_r, center_c]
    if not np.all((terrain == Material.SOLID_ROCK) | _is_walkable_grid(terrain)):
        costs = np.where(_is_walkable_grid(grid), 1.0, np.inf)
        costs[grid == Material.SOLID_ROCK] = 2.0
        router = MCP(costs, fully_connected=False)
        distances, _ = router.find_costs([start], [end])
        if not np.isfinite(distances[end]):
            return False
        center_r, center_c = np.asarray(router.traceback(end)).T

    rows, cols = _stroke_cells(grid.shape, center_r, center_c, radius)
    rock = grid[rows, cols] == Material.SOLID_ROCK
    rows, cols = rows[rock], cols[rock]
    dr, dc = end[0] - start[0], end[1] - start[1]
    fraction = np.clip(
        ((rows - start[0]) * dr + (cols - start[1]) * dc) / max(1, dr * dr + dc * dc),
        0,
        1,
    )
    grid[rows, cols] = Material.CAVE_FLOOR
    depths[rows, cols] = start_depth + fraction * (end_depth - start_depth)
    types[rows, cols] = type_id
    return True


def _node_tile(
    node: dict[str, Any], origin: tuple[int, int], shape: tuple[int, int]
) -> tuple[int, int]:
    x = round(node["x"] / GRID_RESOLUTION - origin[0])
    y = round(node["y"] / GRID_RESOLUTION - origin[1])
    return max(0, min(shape[0] - 1, y)), max(0, min(shape[1] - 1, x))


def repair_connectivity(
    final_grid: np.ndarray,
    depth_grid: np.ndarray,
    type_grid: np.ndarray,
    *,
    augmented_nodes: list[dict[str, Any]] | None = None,
    augmented_node_map: dict[int, Any] | None = None,
    origin_offset: tuple[int, int] | None = None,
    min_component_cells: int = 32,
    corridor_radius_cells: int = 1,
    repair_type_id: int = 1,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Prefer backbone repairs, then bridge surviving components within excavatable rock."""
    grid, depths, types = final_grid.copy(), depth_grid.copy(), type_grid.copy()
    walkable = _is_walkable_grid(grid)
    labels, count = ndi_label(walkable)
    if count <= 1:
        return grid, depths, types

    def join(start: tuple[int, int], end: tuple[int, int]) -> bool:
        return _join_tiles(
            grid,
            depths,
            types,
            start,
            end,
            _nearest_valid_depth(depths, *start),
            _nearest_valid_depth(depths, *end),
            corridor_radius_cells,
            repair_type_id,
        )

    if augmented_nodes and augmented_node_map and origin_offset is not None:
        nearest = distance_transform_edt(
            ~walkable, return_distances=False, return_indices=True
        )
        anchors: dict[int, tuple[int, int]] = {}
        for node in augmented_nodes:
            row, col = _node_tile(node, origin_offset, grid.shape)
            anchors[node["id"]] = (int(nearest[0, row, col]), int(nearest[1, row, col]))
        for child in augmented_nodes:
            start = anchors.get(child.get("parent_id"))
            end = anchors[child["id"]]
            if start is not None and labels[start] != labels[end] and join(start, end):
                labels, count = ndi_label(_is_walkable_grid(grid))
                if count == 1:
                    return grid, depths, types

    # A continuous wall of protected tiles can divide the map into independently
    # repairable regions. Never erase an isolated region to report a successful join.
    walkable = _is_walkable_grid(grid)
    domains, _ = ndi_label(walkable | (grid == Material.SOLID_ROCK))
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    protected = set(
        np.unique(
            labels[(grid == Material.SHAFT_OPENING) | (grid == Material.DOOR_OPEN)]
        )
    )
    regions: dict[int, list[int]] = {}
    ids, offsets = np.unique(labels[walkable], return_index=True)
    for component, domain in zip(ids, domains[walkable][offsets], strict=True):
        regions.setdefault(int(domain), []).append(int(component))
    for components in regions.values():
        components.sort(key=lambda component: -sizes[component])
        main = labels == components[0]
        for component in components[1:]:
            if sizes[component] < min_component_cells and component not in protected:
                mask = labels == component
                grid[mask], depths[mask], types[mask] = Material.SOLID_ROCK, np.nan, 0
        # Relabel after every actual join: a single stroke may absorb other rooms.
        for component in components[1:]:
            if sizes[component] < min_component_cells and component not in protected:
                continue
            rr, cc = np.where(labels == component)
            if main[rr[0], cc[0]]:
                continue
            nearest = distance_transform_edt(
                ~main, return_distances=False, return_indices=True
            )
            tr, tc = nearest[:, rr, cc]
            i = np.argmin((tr - rr) ** 2 + (tc - cc) ** 2)
            start = (int(rr[i]), int(cc[i]))
            end = (int(tr[i]), int(tc[i]))
            if join(start, end):
                merged, _ = ndi_label(_is_walkable_grid(grid))
                main = merged == merged[end]
    return grid, depths, types


# === Main Orchestration Function (Modified to accept/pass rng) ===
def _grade_floor_depths(grid: np.ndarray, depths: np.ndarray) -> None:
    """Limit ordinary floor to a one-metre step along each cardinal passage."""
    walkable = _is_walkable_grid(grid)
    missing = walkable & ~np.isfinite(depths)
    if missing.any():
        sampled = walkable & np.isfinite(depths)
        if sampled.any():
            nearest = distance_transform_edt(
                ~sampled, return_indices=True, return_distances=False
            )
            depths[missing] = depths[tuple(nearest[:, missing])]
        else:
            depths[missing] = 0.0
    if not walkable.any():
        return
    # Each measured depth is an upper bound. A shallower neighbour supplies
    # another bound one metre deeper per step, propagated only through floor.
    values = np.rint(depths[walkable].astype(np.float64) * 100.0)
    depths[walkable] = values / 100.0
    indices = np.full(grid.shape, -1, dtype=np.int32)
    indices[walkable] = np.arange(values.size)
    horizontal = walkable[:, :-1] & walkable[:, 1:]
    vertical = walkable[:-1] & walkable[1:]
    a = np.concatenate((indices[:, :-1][horizontal], indices[:-1][vertical]))
    b = np.concatenate((indices[:, 1:][horizontal], indices[1:][vertical]))
    if not np.any(np.abs(values[a] - values[b]) > 100):
        return
    source = values.size
    rows = np.concatenate((a, b, np.full(source, source, dtype=np.int32)))
    cols = np.concatenate((b, a, np.arange(source, dtype=np.int32)))
    offset = float(values.min()) - 1.0
    weights = np.concatenate((np.full(2 * a.size, 100.0), values - offset))
    graph = coo_matrix((weights, (rows, cols)), shape=(source + 1, source + 1)).tocsr()
    depths[walkable] = (dijkstra(graph, indices=source)[:source] + offset) / 100.0


def generate_shaped_cave(  # Added rng parameter
    augmented_nodes: list[dict],
    augmented_node_map: dict[int, Any],
    rng: GameRNG,
    ca_iterations: int = CA_ITERATIONS,
    transition_payload: dict[str, Any] | None = None,
    *,
    save_debug_images: bool = True,
) -> pl.DataFrame | None:
    """Orchestrates the cave shaping process using augmented node data."""
    # Removed global debug dump variables
    print("--- Stage: Initializing Cave Grid ---")
    # Pass rng down
    init_result = initialize_cave_grid(augmented_nodes, augmented_node_map, rng)
    if init_result is None or init_result[0] is None:  # Check if grid creation failed
        print("Error: Failed to initialize cave grid.")
        return None
    initial_grid, depth_grid, type_grid, origin = init_result
    print(f"Grid Initialized. Size: {initial_grid.shape}. Origin Offset: {origin}")

    print("\n--- Stage: Running Cellular Automata ---")
    final_grid = run_cellular_automata(initial_grid, iterations=ca_iterations)
    if final_grid is None:
        print("Error: Cellular Automata failed.")
        return None
    print("Cellular Automata completed.")

    print("\n--- Stage: Repairing Connectivity ---")
    final_grid, depth_grid, type_grid = repair_connectivity(
        final_grid,
        depth_grid,
        type_grid,
        augmented_nodes=augmented_nodes,
        augmented_node_map=augmented_node_map,
        origin_offset=origin,
        min_component_cells=32,
        corridor_radius_cells=1,
        repair_type_id=1,
    )

    _grade_floor_depths(final_grid, depth_grid)

    # Theme adjustments based on transition payload
    if transition_payload:
        # 1. Substrate (Basalt/Volcanic theme)
        substrate_val = transition_payload.get("substrate")
        is_basalt = False
        if substrate_val is not None:
            try:
                is_basalt = int(substrate_val) == 6  # Substrate.BASALT is 6
            except (ValueError, TypeError):
                pass

        cave_type = str(transition_payload.get("cave_type", "")).lower()
        target_kind = str(transition_payload.get("target_kind", "")).lower()
        if (
            "lava" in cave_type
            or "basalt" in cave_type
            or "lava" in target_kind
            or "basalt" in target_kind
        ):
            is_basalt = True

        if is_basalt:
            final_grid[final_grid == Material.CAVE_FLOOR] = Material.LAVA_TUBE_FLOOR
            print(
                "Themed shaper: Basalt substrate detected. Mapped floor to LAVA_TUBE_FLOOR."
            )

        # 2. Flow Group (Wet/Water theme)
        try:
            flow_group = int(transition_payload.get("flow_group", 0))
        except (ValueError, TypeError):
            flow_group = 0

        if flow_group > 0:
            floor_mask = (final_grid == Material.CAVE_FLOOR) | (
                final_grid == Material.LAVA_TUBE_FLOOR
            )
            floor_ys, floor_xs = np.where(floor_mask)
            if len(floor_ys) > 0:
                floor_depths = depth_grid[floor_ys, floor_xs]
                floor_depths = np.nan_to_num(floor_depths, nan=0.0)
                num_flooded = max(1, int(len(floor_ys) * 0.15))
                # Find the threshold for the deepest 15% of cells
                threshold = np.partition(floor_depths, -num_flooded)[-num_flooded]
                flooded_indices = floor_depths >= threshold
                final_grid[floor_ys[flooded_indices], floor_xs[flooded_indices]] = (
                    Material.UNDERGROUND_WATER
                )
                print(
                    f"Themed shaper: Active flow group ({flow_group}) detected. Flooded {num_flooded} deepest floor cells with UNDERGROUND_WATER."
                )

    # Removed NPY dump call for post-CA state

    # Optionally save debug images (keep this for development)
    if save_debug_images:
        print("\n--- Stage: Saving Debug Images ---")
        # Fallback removed
        import matplotlib.pyplot as plt  # Local import

        def save_img(filename, data, cmap):
            if np.any(data != 0) and np.any(
                np.isfinite(data)
            ):  # Avoid saving empty/all-NaN
                plt.imsave(filename, np.nan_to_num(data), cmap=cmap)
                print(f"Saved {filename}")
            else:
                print(f"Skipping save of empty/invalid {filename}.")

        save_img("debug_initial_grid.png", initial_grid, cmap="viridis")
        save_img("debug_final_grid.png", final_grid, cmap="viridis")
        save_img("debug_depth_grid.png", depth_grid, cmap="magma")
        save_img("debug_type_grid.png", type_grid, cmap="tab20")

    print("\n--- Stage: Creating DataFrame ---")
    # Pass rng down
    map_dataframe = create_map_dataframe(final_grid, depth_grid, type_grid, origin, rng)
    if map_dataframe is not None:
        print(
            f"\nShaping complete. Generated DataFrame with {len(map_dataframe)} rows."
        )
    else:
        print("\nError: Failed to create DataFrame.")

    return map_dataframe


# === Example Usage (Modified for isolated testing) ===
if __name__ == "__main__":
    # This block should now only contain code for testing *shaper.py in isolation*
    print("Running shaper.py in isolation for testing...")
    # It needs to load test data (e.g., from a processed_cave_data.json)
    # and instantiate its own GameRNG.
    try:
        import json
        import time

        test_start_time = time.time()
        input_json_file = "processed_cave_data.json"  # Assumes this exists
        output_arrow_file = "shaper_test_output.arrow"
        print(f"--- Loading Test Data from {input_json_file} ---")

        with open(input_json_file) as f:
            processed_data = json.load(f)

        processed_nodes_list = processed_data.get("nodes", [])
        if not processed_nodes_list:
            print("Error: No 'nodes' in test JSON.")
            sys.exit(1)

        processed_node_map = {n["id"]: n for n in processed_nodes_list}
        print(f"Loaded {len(processed_nodes_list)} test nodes.")

        # Instantiate a local RNG for testing
        test_rng_seed = 2  # Use a fixed seed for test consistency
        test_rng = GameRNG(seed=test_rng_seed)
        print(f"Using Test RNG Seed: {test_rng_seed}")

        print("\n--- Running Test Shaping Pipeline ---")
        # Call generate_shaped_cave with test data and RNG
        test_map = generate_shaped_cave(
            processed_nodes_list,
            processed_node_map,
            rng=test_rng,
            ca_iterations=4,  # Fewer iterations for faster test
        )

        if test_map is not None and not test_map.is_empty():
            print("\n--- Test Map DataFrame (Sample) ---")
            print(test_map.head())
            try:
                print(f"\n--- Saving Test DataFrame to {output_arrow_file} ---")
                test_map.write_ipc(output_arrow_file)
                print("Test map saved successfully.")
            except Exception as e:
                print(f"Error saving test map DataFrame: {e}")
        elif test_map is not None:
            print("\nTest map DataFrame is empty.")
        else:
            print("\nTest map generation pipeline failed.")

        test_end_time = time.time()
        print(
            "\nTotal shaper.py isolation test time: "
            f"{test_end_time - test_start_time:.2f} seconds"
        )

    except FileNotFoundError:
        print(f"Test input file '{input_json_file}' not found.")
        print("Please generate it by running core.py and processor.py first.")
        print("Skipping isolated shaper test.")
    except Exception as e:
        print(f"Error during isolated shaper test: {e}")
        traceback.print_exc()
