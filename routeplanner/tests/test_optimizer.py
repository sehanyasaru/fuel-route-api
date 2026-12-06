"""The DP must give the true minimum cost: compare with brute force on small random cases."""
import heapq
import itertools

import numpy as np
import pytest

from routeplanner.services.optimizer import InfeasibleRouteError, plan_fuel_stops


def brute_force(positions, prices, total, cap, mpg, start_fuel, penalty=0.0):
    """Dijkstra over (next node, fuel) with integer miles; any purchase amount allowed."""
    nodes = sorted(zip(positions, prices)) + [(total, 0.0)]
    pq = [(0.0, -1, start_fuel)]
    best = {}
    pos_prev = 0
    while pq:
        cost, i, fuel = heapq.heappop(pq)
        if (i, fuel) in best:
            continue
        best[(i, fuel)] = cost
        if i == len(nodes) - 1:
            return cost
        here = 0 if i < 0 else nodes[i][0]
        options = [(fuel, 0.0)]
        if i >= 0:
            options += [(fuel + b, b / mpg * nodes[i][1] + penalty) for b in range(1, cap - fuel + 1)]
        nxt = nodes[i + 1][0]
        for f, c in options:
            if f >= nxt - here:
                heapq.heappush(pq, (cost + c, i + 1, f - (nxt - here)))
    return np.inf


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("penalty", [0.0, 3.0])
def test_matches_brute_force(seed, penalty):
    rng = np.random.default_rng(seed)
    n, cap, total = rng.integers(3, 8), 40, int(rng.integers(50, 120))
    positions = np.sort(rng.integers(0, total, n)).astype(float)
    positions[0] = 0
    prices = rng.uniform(2.5, 4.5, n).round(2)
    start_fuel = int(rng.integers(0, 10))
    expected = brute_force([int(p) for p in positions], list(prices), total, cap, 10, start_fuel, penalty)
    if not np.isfinite(expected):
        with pytest.raises(InfeasibleRouteError):
            plan_fuel_stops(positions, prices, total, range_miles=cap, mpg=10,
                            start_fuel_miles=start_fuel, stop_penalty=penalty, resolution_miles=1)
        return
    plan = plan_fuel_stops(positions, prices, total, range_miles=cap, mpg=10,
                           start_fuel_miles=start_fuel, stop_penalty=penalty, resolution_miles=1)
    assert plan.total_cost + penalty * len(plan.purchases) == pytest.approx(expected, abs=1e-6)
    assert plan.total_gallons == pytest.approx((total - start_fuel) / 10, abs=1e-9)


def test_fills_up_at_cheap_station_to_skip_expensive_one():
    plan = plan_fuel_stops([0, 400, 800], [3.0, 5.0, 3.0], 1200, range_miles=500, mpg=10)
    by_station = {p.station: p.gallons for p in plan.purchases}
    assert by_station[0] == pytest.approx(50.0)   # full tank at the cheap start
    assert by_station[1] == pytest.approx(30.0)   # only the minimum needed at $5 to reach the next $3
    assert by_station[2] == pytest.approx(40.0)   # just enough to finish, nothing left over
    assert plan.total_cost == pytest.approx(50 * 3 + 30 * 5 + 40 * 3)


def test_gap_longer_than_range_is_infeasible():
    with pytest.raises(InfeasibleRouteError, match="No reachable fuel station"):
        plan_fuel_stops([0, 100, 700], [3, 3, 3], 900, range_miles=500, mpg=10)


def test_short_trip_with_enough_starting_fuel_needs_no_stops():
    plan = plan_fuel_stops([10, 20], [3, 3], 300, range_miles=500, mpg=10, start_fuel_miles=400)
    assert plan.purchases == [] and plan.total_cost == 0


def test_stop_penalty_reduces_stops():
    rng = np.random.default_rng(1)
    pos = np.sort(rng.uniform(0, 2000, 120)); pos[0] = 0
    prices = rng.uniform(2.9, 3.6, 120)
    free = plan_fuel_stops(pos, prices, 2000)
    costly = plan_fuel_stops(pos, prices, 2000, stop_penalty=20)
    assert len(costly.purchases) < len(free.purchases)
    assert costly.total_cost >= free.total_cost - 1e-9
    for plan in (free, costly):
        assert plan.total_gallons == pytest.approx(200.0)
