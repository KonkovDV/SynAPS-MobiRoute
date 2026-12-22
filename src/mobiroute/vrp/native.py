"""Bridge to the Rust repair kernel (``mobiroute_native.VrpKernel``).

The kernel is optional: without the compiled extension every solver falls
back to the Python reference in :mod:`mobiroute.vrp.insertion`, which gives
the same plans, only slower. ``MOBIROUTE_DISABLE_NATIVE=1`` forces the
fallback.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Any

from mobiroute.vrp.fleet import Assignment
from mobiroute.vrp.insertion import Compiled
from mobiroute.vrp.solution import Route, Solution

NativeRepair = Callable[[Solution, int, float, int, "int | None"], Solution]
#: Major.minor of ``mobiroute_native`` whose ``VrpKernel`` matches this module.
KERNEL_ABI = "0.9"


def _module() -> Any | None:
    if os.environ.get("MOBIROUTE_DISABLE_NATIVE") == "1":
        return None
    try:
        import mobiroute_native
    except ImportError:
        return None
    if not hasattr(mobiroute_native, "VrpKernel"):
        return None
    # The kernel's constructor follows the package version: an older build
    # would misread the arrays, so it is ignored rather than trusted.
    if not str(getattr(mobiroute_native, "__version__", "")).startswith(KERNEL_ABI + "."):
        return None
    return mobiroute_native


def available() -> bool:
    return _module() is not None


def kernel_args(c: Compiled) -> tuple[Any, ...]:
    """The kernel's constructor arguments: flat arrays, shared matrices stored once.

    Rest rules (whole or split) and speed profiles go in as they are, so the
    kernel covers every rule the Python reference does.
    """
    matrices: list[list[float]] = []
    index: dict[int, int] = {}

    def slot(matrix: tuple[tuple[float, ...], ...]) -> int:
        key = id(matrix)
        if key not in index:
            index[key] = len(matrices)
            matrices.append([value for row in matrix for value in row])
        return index[key]

    time_idx = [slot(m) for m in c.time]
    cost_idx = [slot(m) for m in c.cost]
    n_types = c.n_types
    allowed = [False] * (len(c.pick) * n_types)
    for r, types in enumerate(c.allowed):
        for t in types:
            allowed[r * n_types + t] = True
    return (
        c.n,
        c.dims,
        c.e,
        c.l,
        c.s,
        matrices,
        time_idx,
        cost_idx,
        c.svc_rate,
        c.open_cost,
        [q for cap in c.cap for q in cap],
        c.count,
        c.start,
        c.end,
        c.t_min,
        c.start_lim,
        c.end_lim,
        c.max_dur,
        c.pick,
        c.deliv,
        [q for demand in c.demand for q in demand],
        c.max_ride,
        c.refuse,
        allowed,
        c.node_req,
        c.max_cost,
        c.brk_drive,
        c.brk_len,
        c.reload_of,
        c.brk_split,
        [None if sp is None else (list(sp.starts), list(sp.factors)) for sp in c.speed],
    )


def native_assignment() -> Assignment | None:
    """The kernel's twin of :func:`mobiroute.vrp.fleet.min_cost_assignment`, if it is there."""
    module = _module()
    if module is None:
        return None
    solve = module.min_cost_assignment

    def assign(options: Sequence[dict[int, float]], capacity: Sequence[int]) -> list[int] | None:
        found: list[int] | None = solve([sorted(o.items()) for o in options], list(capacity))
        return found

    return assign


def build_kernel(c: Compiled) -> Any | None:
    """The Rust kernel for this instance, or ``None`` if the extension is unavailable.

    A live snapshot carries driving already done (``prior_driving``). The
    kernel has no argument for that offset, so the Python reference repairs
    the snapshot and the two cannot disagree.
    """
    module = _module()
    if module is None:
        return None
    if any(
        driven > 0.0 or taken for driven, taken in zip(c.prior_drive, c.break_taken, strict=True)
    ):
        return None
    return module.VrpKernel(*kernel_args(c))


def native_repair(c: Compiled) -> NativeRepair | None:
    """Regret repair on the Rust kernel, or ``None`` if the kernel is unavailable."""
    kernel = build_kernel(c)
    if kernel is None:
        return None

    def repair(sol: Solution, regret: int, noise: float, seed: int, cap: int | None) -> Solution:
        routes, unassigned = kernel.repair(
            [(r.vehicle_type, r.nodes) for r in sol.routes if r.nodes],
            sorted(sol.unassigned),
            regret,
            noise,
            seed,
            cap,
        )
        return Solution([Route(t, list(nodes)) for t, nodes in routes], set(unassigned))

    return repair
