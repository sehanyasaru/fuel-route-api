"""Cheapest refuelling plan along a fixed route (exact dynamic programme).

Problem: stations sit at known mile markers along the route, each with a price per
gallon. The vehicle holds `range_miles` worth of fuel and burns 1 gallon per `mpg`
miles. Choose where to stop and how much to buy so the trip is completed at minimum
total cost.

Method: dynamic programming over (station, fuel in tank), with fuel discretised to
`resolution_miles` (0.1 mile = 0.01 gallon at 10 mpg). For every station the
"buy" step is a prefix minimum, so each station costs O(levels) with numpy:

    after_buy[g] = min( arrive[g],                                   # no stop
                        price*g + min_{f<g}(arrive[f] - price*f) + stop_penalty )
    arrive_next[f] = after_buy[f + distance_to_next]

This is exact (not a heuristic) for the discretised problem and runs in a few
milliseconds for hundreds of candidate stations. `stop_penalty` (dollars, default 0)
lets callers trade a little fuel cost for fewer stops.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


class InfeasibleRouteError(ValueError):
    """Some stretch of the route has no station within the vehicle's range."""


@dataclass
class Purchase:
    station: int          # index into the caller's station list
    gallons: float
    cost: float


@dataclass
class FuelPlan:
    purchases: list[Purchase] = field(default_factory=list)
    total_gallons: float = 0.0
    total_cost: float = 0.0


def plan_fuel_stops(
    positions: np.ndarray,
    prices: np.ndarray,
    total_miles: float,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    start_fuel_miles: float = 0.0,
    stop_penalty: float = 0.0,
    resolution_miles: float = 0.1,
) -> FuelPlan:
    """positions: mile marker of each candidate station (0 = start); prices: $/gal.

    Stations are visited in mile-marker order. A station at mile 0 can be used
    before departure (how a trip that starts with an empty tank is modelled)."""
    positions = np.asarray(positions, dtype=float)
    prices = np.asarray(prices, dtype=float)
    if total_miles <= start_fuel_miles + 1e-9:
        return FuelPlan()

    order = np.argsort(positions, kind="stable")
    keep = order[(positions[order] >= 0) & (positions[order] < total_miles)]

    res = resolution_miles
    cap = int(round(range_miles / res))
    levels = np.arange(cap + 1)
    unit_price = prices / mpg * res                        # $ per fuel unit, per station
    node_pos = np.concatenate([[0.0], positions[keep], [total_miles]])
    node_units = np.round(node_pos / res).astype(int)
    legs = np.diff(node_units)                             # units needed between consecutive nodes

    arrive = np.full(cap + 1, np.inf)
    arrive[min(cap, int(round(start_fuel_miles / res)))] = 0.0
    back_from: list[np.ndarray] = []                       # for each node: chosen arrival level per after-buy level
    back_bought: list[np.ndarray] = []

    for k in range(len(node_pos) - 1):
        if k == 0:                                         # virtual start node: cannot buy here
            after, src, bought = arrive, levels.copy(), np.zeros(cap + 1, dtype=bool)
        else:
            p = unit_price[keep[k - 1]]
            base = arrive - p * levels                     # cost "per unit already in tank" form
            run_min = np.minimum.accumulate(base)
            idx = np.where(base <= run_min, levels, 0)     # latest level reaching the running minimum
            run_arg = np.maximum.accumulate(idx)
            # strict prefix (f < g): shift by one
            prev_min = np.concatenate([[np.inf], run_min[:-1]])
            prev_arg = np.concatenate([[0], run_arg[:-1]])
            buy_cost = p * levels + prev_min + stop_penalty
            bought = buy_cost < arrive
            after = np.where(bought, buy_cost, arrive)
            src = np.where(bought, prev_arg, levels)
        back_from.append(src)
        back_bought.append(bought)
        d = legs[k]
        nxt = np.full(cap + 1, np.inf)
        if d <= cap:
            nxt[: cap + 1 - d] = after[d:]
        if not np.isfinite(nxt).any():
            gap_start = node_pos[k]
            raise InfeasibleRouteError(
                f"No reachable fuel station between mile {gap_start:.0f} and mile {node_pos[k + 1]:.0f} "
                f"(vehicle range {range_miles:.0f} miles).")
        arrive = nxt

    # Backtrack from the destination with the cheapest arrival state.
    level = int(np.argmin(arrive))
    total = float(arrive[level])
    purchases: list[Purchase] = []
    for k in range(len(node_pos) - 2, -1, -1):
        g = level + legs[k]
        f = int(back_from[k][g])
        if k > 0 and back_bought[k][g] and g > f:
            st = int(keep[k - 1])
            gallons = (g - f) * res / mpg
            purchases.append(Purchase(st, gallons, gallons * float(prices[st])))
        level = f
    purchases.reverse()
    if not np.isfinite(total):
        raise InfeasibleRouteError("No feasible refuelling plan for this route.")
    return FuelPlan(purchases, sum(p.gallons for p in purchases), sum(p.cost for p in purchases))
