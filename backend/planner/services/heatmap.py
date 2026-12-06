"""Weather grid covering the trip corridor, one frame per forecast hour.

The grid is regular in Web-Mercator space (equal longitude steps, equal
Mercator-y steps). That lets the browser draw each frame as a tiny image
stretched over the map with no reprojection, which keeps the time slider
smooth. Only cells inside the corridor - within a buffer of any route - carry
data; resolution adapts so the number of forecast lookups stays bounded.
"""
import math
from dataclasses import dataclass

from planner.services import geo
from planner.services.geo import LatLon
from planner.services.routing import Route

HEATMAP_HOURS = 48
_MAX_CELLS = 120
_MILES_PER_DEGREE = 69.17


@dataclass(frozen=True)
class Grid:
    south: float
    west: float
    north: float
    east: float
    rows: int  # row 0 is the northern edge
    cols: int
    cells: list[int]  # row-major indices of the cells inside the corridor
    centers: list[LatLon]  # centre of each corridor cell, same order as ``cells``


def corridor_buffer_miles(routes: list[Route]) -> float:
    longest = max(route.distance_mi for route in routes)
    return max(12.0, min(45.0, longest * 0.08))


def _build(routes: list[Route], buffer_mi: float, cell_mi: float) -> Grid:
    lats = [lat for route in routes for lat, _ in route.coords]
    lons = [lon for route in routes for _, lon in route.coords]
    mid_lat = (min(lats) + max(lats)) / 2
    cos_mid = max(0.2, math.cos(math.radians(mid_lat)))

    lat_pad = buffer_mi / _MILES_PER_DEGREE
    lon_pad = buffer_mi / (_MILES_PER_DEGREE * cos_mid)
    west = min(lons) - lon_pad
    y_south = geo.mercator_y(min(lats) - lat_pad)
    y_north = geo.mercator_y(max(lats) + lat_pad)

    # Square cells in Mercator space; ``cell_mi`` is their size at the middle latitude.
    step_lon = cell_mi / (_MILES_PER_DEGREE * cos_mid)
    step_y = math.radians(step_lon)
    cols = max(2, math.ceil((max(lons) + lon_pad - west) / step_lon))
    rows = max(2, math.ceil((y_north - y_south) / step_y))
    y_south = y_north - rows * step_y

    reach = max(1.0, buffer_mi / cell_mi)  # corridor half-width, in cells
    span = math.ceil(reach)
    inside: set[int] = set()
    for route in routes:
        samples = max(2, math.ceil(route.distance_mi / (cell_mi / 2)) + 1)
        for lat, lon in route.sample(samples):
            col_f = (lon - west) / step_lon
            row_f = (y_north - geo.mercator_y(lat)) / step_y
            for row in range(max(0, int(row_f) - span), min(rows, int(row_f) + span + 1)):
                for col in range(max(0, int(col_f) - span), min(cols, int(col_f) + span + 1)):
                    if (row + 0.5 - row_f) ** 2 + (col + 0.5 - col_f) ** 2 <= reach * reach:
                        inside.add(row * cols + col)

    cells = sorted(inside)
    centers = [
        (
            geo.inverse_mercator_y(y_north - (index // cols + 0.5) * step_y),
            west + (index % cols + 0.5) * step_lon,
        )
        for index in cells
    ]
    return Grid(
        south=geo.inverse_mercator_y(y_south),
        west=west,
        north=geo.inverse_mercator_y(y_north),
        east=west + cols * step_lon,
        rows=rows,
        cols=cols,
        cells=cells,
        centers=centers,
    )


def build_grid(routes: list[Route]) -> Grid:
    """Finest corridor grid that stays within the forecast-lookup budget."""
    buffer_mi = corridor_buffer_miles(routes)
    cell_mi = max(3.0, buffer_mi / 3)
    while True:
        grid = _build(routes, buffer_mi, cell_mi)
        if len(grid.cells) <= _MAX_CELLS:
            return grid
        # Cell count scales with 1/size^2, so jump straight towards the target.
        cell_mi *= max(1.1, math.sqrt(len(grid.cells) / _MAX_CELLS))
