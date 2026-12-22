//! Rich-VRP repair kernel: regret-k insertion with constant-time tests.
//!
//! Port of `src/mobiroute/vrp/insertion.py`. Every floating-point expression
//! keeps the Python evaluation order, ties break the same way and the noise
//! stream is the same SplitMix64, so the reference implementation and this
//! kernel return identical plans for one seed (see tests/test_vrp_native.py).
//!
//! Route state: earliest service start `begin`, latest start `late`, loads per
//! dimension, and for the shift cap the prefix/suffix extrema of `l_k - H_k`
//! and `e_k + G_k` (shortest feasible duration in O(1) per candidate).
//! Ride limits are checked lazily with Bellman-Ford on the cheapest candidates.
//!
//! Driver rests, whole or split into two parts, lengthen one or two travel
//! constraints; time-dependent travel (`src/mobiroute/vrp/traffic.py`) replaces
//! `+ t` by the arrival function of the Ichoua-Gendreau-Potvin model.

use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

mod bundles;

const EPS: f64 = 1e-9;
const TIME_EPS: f64 = 1e-6;
const LAZY_CHECKS: usize = 32;
const MISSING: f64 = 1e15;

/// Speed by time of day (Python `SpeedProfile`): `factors[k]` from `starts[k]`.
#[derive(Clone)]
struct Speed {
    starts: Vec<f64>,
    factors: Vec<f64>,
}

impl Speed {
    /// Arrival of a trip of `free_flow` minutes leaving at `depart` (Python `arrive`).
    #[inline]
    fn arrive(&self, depart: f64, free_flow: f64) -> f64 {
        if free_flow <= 0.0 {
            return depart;
        }
        let (starts, factors) = (&self.starts, &self.factors);
        // bisect_right(starts, depart) - 1, at least 0.
        let pos = starts.partition_point(|&x| x <= depart);
        let mut k = pos.saturating_sub(1);
        let (mut x, mut rest) = (depart, free_flow);
        while k + 1 < starts.len() {
            let f = factors[k];
            let room = (starts[k + 1] - x) * f;
            if room >= rest {
                return x + rest / f;
            }
            rest -= room;
            x = starts[k + 1];
            k += 1;
        }
        x + rest / factors[k]
    }

    /// Latest departure arriving by `arrive_at` (Python `depart_by`).
    #[inline]
    fn depart_by(&self, arrive_at: f64, free_flow: f64) -> f64 {
        if free_flow <= 0.0 || arrive_at.is_infinite() {
            return arrive_at;
        }
        let (starts, factors) = (&self.starts, &self.factors);
        // bisect_left(starts, arrive_at) - 1, at least 0.
        let pos = starts.partition_point(|&x| x < arrive_at);
        let mut k = pos.saturating_sub(1);
        let (mut x, mut rest) = (arrive_at, free_flow);
        while k > 0 {
            let f = factors[k];
            let room = (x - starts[k]) * f;
            if room >= rest {
                return x - rest / f;
            }
            rest -= room;
            x = starts[k];
            k -= 1;
        }
        x - rest / factors[0]
    }
}

struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    fn new(seed: u64) -> Self {
        Self { state: seed }
    }

    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn uniform(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / 9_007_199_254_740_992.0)
    }
}

#[inline(always)]
fn pick_max(a: f64, b: f64) -> f64 {
    if a > b {
        a
    } else {
        b
    }
}

#[inline(always)]
fn pick_min(a: f64, b: f64) -> f64 {
    if a < b {
        a
    } else {
        b
    }
}

type Candidate = (f64, usize, usize);
/// Tails, heads and weights of a constraint graph.
type Arcs = (Vec<usize>, Vec<usize>, Vec<f64>);

/// Where a route takes its driver's break (Python `Rest`): the gap and the
/// minutes of a whole break or of its second part, the same of the first part.
#[derive(Clone, Copy)]
struct Rest {
    gap: Option<usize>,
    minutes: f64,
    first: Option<usize>,
    first_minutes: f64,
}

const NO_REST: Rest = Rest {
    gap: None,
    minutes: 0.0,
    first: None,
    first_minutes: 0.0,
};

/// Bellman-Ford over flat arc lists, `dist` holding 0 at the source and
/// infinity elsewhere: `true` iff the graph has no negative cycle.
///
/// Arcs are relaxed head to tail in list order, as in the Python reference.
/// The loop lives in its own frame over borrowed slices: nothing there needs
/// dropping when an index check panics, so unwinding (the release profile's
/// choice) adds no landing pads to the hot loop.
#[inline(never)]
fn no_negative_cycle(tails: &[usize], heads: &[usize], weights: &[f64], dist: &mut [f64]) -> bool {
    for _ in 0..dist.len().saturating_sub(1) {
        let mut changed = false;
        for ((&tail, &head), &weight) in tails.iter().zip(heads).zip(weights) {
            let cand = dist[head] + weight;
            if cand < dist[tail] - 1e-12 {
                dist[tail] = cand;
                changed = true;
            }
        }
        if !changed {
            return true;
        }
    }
    tails
        .iter()
        .zip(heads)
        .zip(weights)
        .all(|((&tail, &head), &weight)| dist[head] + weight >= dist[tail] - TIME_EPS)
}

#[inline(always)]
/// The `k` smallest values of `row` in ascending order (all of them if fewer),
/// written to `out`. Equal values are interchangeable, so every prefix sum the
/// regret uses equals the one taken from a fully sorted row.
fn smallest_k(row: &[f64], k: usize, out: &mut Vec<f64>) {
    out.clear();
    for &v in row {
        if out.len() == k {
            if v.partial_cmp(&out[k - 1]) != Some(std::cmp::Ordering::Less) {
                continue;
            }
            out.pop();
        }
        let mut at = out.len();
        while at > 0 && v < out[at - 1] {
            at -= 1;
        }
        out.insert(at, v);
    }
}

fn less(a: &Candidate, b: &Candidate) -> bool {
    a.0 < b.0 || (a.0 == b.0 && (a.1 < b.1 || (a.1 == b.1 && a.2 < b.2)))
}

struct RouteState {
    t: usize,
    nodes: Vec<usize>,
    seq: Vec<usize>,
    begin: Vec<f64>,
    late: Vec<f64>,
    /// Loads after positions 0..=m, `dims` values per position.
    load: Vec<f64>,
    h: Vec<f64>,
    g_total: f64,
    lm_pre: Vec<f64>,
    lm_suf: Vec<f64>,
    a_pre: Vec<f64>,
    a_suf: Vec<f64>,
    has_ride: bool,
    /// Driving minutes along the route (rest rule).
    drive: f64,
    /// Start position of each position's trip; `None` for a route without reloads.
    trip_start: Option<Vec<usize>>,
}

#[pyclass(module = "mobiroute_native")]
#[derive(Clone)]
pub struct VrpKernel {
    n: usize,
    dims: usize,
    e: Vec<f64>,
    l: Vec<f64>,
    s: Vec<f64>,
    n_types: usize,
    time: Vec<Arc<Vec<f64>>>,
    cost: Vec<Arc<Vec<f64>>>,
    svc_rate: Vec<f64>,
    open_cost: Vec<f64>,
    cap: Vec<f64>,
    count: Vec<usize>,
    start: Vec<usize>,
    end: Vec<usize>,
    t_min: Vec<f64>,
    start_lim: Vec<f64>,
    end_lim: Vec<f64>,
    max_dur: Vec<f64>,
    pick: Vec<i64>,
    deliv: Vec<i64>,
    demand: Vec<f64>,
    max_ride: Vec<f64>,
    /// Cost of leaving each order out in regret sums: an optional order's
    /// penalty, `MISSING` for a must-serve one.
    refuse: Vec<f64>,
    allowed: Vec<bool>,
    node_req: Vec<i64>,
    has_ride: bool,
    max_cost: f64,
    /// Rest rule per type: most driving between rests (inf: none), rest length.
    brk_drive: Vec<f64>,
    brk_len: Vec<f64>,
    /// Parts of a split break per type (`None`: the break is not split).
    brk_split: Vec<Option<(f64, f64)>>,
    /// Speed by time of day per type (`None`: static travel times).
    speed: Vec<Option<Speed>>,
    /// Vehicle type reloading at each node, -1 for every other node.
    reload_of: Vec<i64>,
    has_reload: bool,
}

struct Slot {
    state: RouteState,
    empty: bool,
    offered: bool,
}

impl VrpKernel {
    #[inline(always)]
    fn tm(&self, t: usize, a: usize, b: usize) -> f64 {
        self.time[t][a * self.n + b]
    }

    #[inline(always)]
    fn cs(&self, t: usize, a: usize, b: usize) -> f64 {
        self.cost[t][a * self.n + b]
    }

    /// Earliest service starts along `seq` leaving `seq[0]` at `depart` under
    /// time-dependent travel (Python `traffic.forward`).
    fn forward(&self, sp: &Speed, t: usize, seq: &[usize], depart: f64) -> Vec<f64> {
        let (e, s) = (&self.e, &self.s);
        let mut out = Vec::with_capacity(seq.len());
        out.push(depart);
        for k in 1..seq.len() {
            let (a, b) = (seq[k - 1], seq[k]);
            let arr = sp.arrive(out[k - 1] + s[a], self.tm(t, a, b));
            out.push(if arr > e[b] { arr } else { e[b] });
        }
        out
    }

    /// Latest service starts keeping every later stop on time (Python `traffic.backward`).
    fn backward(&self, sp: &Speed, t: usize, seq: &[usize], lim: &[f64]) -> Vec<f64> {
        let s = &self.s;
        let m2 = seq.len();
        let mut late = vec![0.0; m2];
        late[m2 - 1] = lim[m2 - 1];
        for k in (0..m2 - 1).rev() {
            let (a, b) = (seq[k], seq[k + 1]);
            let back = sp.depart_by(late[k + 1], self.tm(t, a, b)) - s[a];
            late[k] = pick_min(lim[k], back);
        }
        late
    }

    fn state(&self, t: usize, nodes: Vec<usize>) -> RouteState {
        let (e, l, s) = (&self.e, &self.l, &self.s);
        let mut seq = Vec::with_capacity(nodes.len() + 2);
        seq.push(self.start[t]);
        seq.extend_from_slice(&nodes);
        seq.push(self.end[t]);
        let m2 = seq.len();
        let mut lim: Vec<f64> = seq.iter().map(|&node| l[node]).collect();
        lim[0] = self.start_lim[t];
        lim[m2 - 1] = self.end_lim[t];
        let (begin, late) = if let Some(sp) = self.speed[t].as_ref() {
            (
                self.forward(sp, t, &seq, self.t_min[t]),
                self.backward(sp, t, &seq, &lim),
            )
        } else {
            let mut begin = vec![0.0; m2];
            begin[0] = self.t_min[t];
            for k in 1..m2 {
                let (a, b) = (seq[k - 1], seq[k]);
                let arr = begin[k - 1] + s[a] + self.tm(t, a, b);
                begin[k] = pick_max(arr, e[b]);
            }
            let mut late = vec![0.0; m2];
            late[m2 - 1] = lim[m2 - 1];
            for k in (0..m2 - 1).rev() {
                let (a, b) = (seq[k], seq[k + 1]);
                let back = late[k + 1] - s[a] - self.tm(t, a, b);
                late[k] = pick_min(lim[k], back);
            }
            (begin, late)
        };
        let mut drive = 0.0;
        for k in 1..m2 {
            drive += self.tm(t, seq[k - 1], seq[k]);
        }
        let (load, trip_start) = if self.has_reload && nodes.iter().any(|&n| self.reload_of[n] >= 0)
        {
            let (load, starts) = self.trip_loads(&nodes);
            (load, Some(starts))
        } else {
            (self.single_trip_loads(&nodes), None)
        };
        let mut h = vec![0.0; m2];
        for k in 1..m2 {
            let (a, b) = (seq[k - 1], seq[k]);
            h[k] = h[k - 1] + s[a] + self.tm(t, a, b);
        }
        let g_total = h[m2 - 1];
        let mut lm_pre = vec![0.0; m2];
        let mut lm_suf = vec![0.0; m2];
        let mut cur_min = f64::INFINITY;
        for k in 0..m2 {
            cur_min = pick_min(lim[k] - h[k], cur_min);
            lm_pre[k] = cur_min;
        }
        cur_min = f64::INFINITY;
        for k in (0..m2).rev() {
            cur_min = pick_min(lim[k] - h[k], cur_min);
            lm_suf[k] = cur_min;
        }
        let mut a_pre = vec![f64::NEG_INFINITY; m2];
        let mut a_suf = vec![f64::NEG_INFINITY; m2 + 1];
        let mut cur_max = f64::NEG_INFINITY;
        for k in 1..m2 {
            cur_max = pick_max(e[seq[k]] + (g_total - h[k]), cur_max);
            a_pre[k] = cur_max;
        }
        cur_max = f64::NEG_INFINITY;
        for k in (1..m2).rev() {
            cur_max = pick_max(e[seq[k]] + (g_total - h[k]), cur_max);
            a_suf[k] = cur_max;
        }
        let has_ride = self.has_ride
            && nodes.iter().any(|&n| {
                self.node_req[n] >= 0 && self.max_ride[self.node_req[n] as usize] < f64::INFINITY
            });
        RouteState {
            t,
            nodes,
            seq,
            begin,
            late,
            load,
            h,
            g_total,
            lm_pre,
            lm_suf,
            a_pre,
            a_suf,
            has_ride,
            drive,
            trip_start,
        }
    }

    /// Loads after positions 0..=m of a route without reloads (Python `single_trip_loads`).
    fn single_trip_loads(&self, nodes: &[usize]) -> Vec<f64> {
        let dims = self.dims;
        let mut initial = vec![0.0; dims];
        for &node in nodes {
            let r = self.node_req[node] as usize;
            if self.pick[r] < 0 {
                for d in 0..dims {
                    initial[d] += self.demand[r * dims + d];
                }
            }
        }
        let mut load = Vec::with_capacity((nodes.len() + 1) * dims);
        load.extend_from_slice(&initial);
        let mut cur = initial;
        for &node in nodes {
            let r = self.node_req[node] as usize;
            let sign = if node as i64 == self.pick[r] {
                1.0
            } else {
                -1.0
            };
            for d in 0..dims {
                cur[d] += sign * self.demand[r * dims + d];
            }
            load.extend_from_slice(&cur);
        }
        load
    }

    /// Loads per trip and each position's trip start (Python `trip_loads`).
    fn trip_loads(&self, nodes: &[usize]) -> (Vec<f64>, Vec<usize>) {
        let dims = self.dims;
        let mut trip_of = Vec::with_capacity(nodes.len());
        let mut trip = 0usize;
        for &node in nodes {
            if self.reload_of[node] >= 0 {
                trip += 1;
            }
            trip_of.push(trip);
        }
        let mut start = vec![0.0; (trip + 1) * dims];
        for (idx, &node) in nodes.iter().enumerate() {
            let r = self.node_req[node];
            if r >= 0 && self.pick[r as usize] < 0 {
                let r = r as usize;
                let row = trip_of[idx] * dims;
                for d in 0..dims {
                    start[row + d] += self.demand[r * dims + d];
                }
            }
        }
        let mut cur: Vec<f64> = start[0..dims].to_vec();
        let mut collected = vec![0.0; dims];
        let mut load = Vec::with_capacity((nodes.len() + 1) * dims);
        load.extend_from_slice(&cur);
        let mut trip_start = Vec::with_capacity(nodes.len() + 1);
        trip_start.push(0usize);
        for (idx, &node) in nodes.iter().enumerate() {
            if self.reload_of[node] >= 0 {
                let row = trip_of[idx] * dims;
                for d in 0..dims {
                    cur[d] = cur[d] - collected[d] + start[row + d];
                }
                collected.iter_mut().for_each(|x| *x = 0.0);
                trip_start.push(idx + 1);
            } else {
                let r = self.node_req[node] as usize;
                if node as i64 == self.pick[r] {
                    for d in 0..dims {
                        cur[d] += self.demand[r * dims + d];
                    }
                    if self.deliv[r] < 0 {
                        for d in 0..dims {
                            collected[d] += self.demand[r * dims + d];
                        }
                    }
                } else {
                    for d in 0..dims {
                        cur[d] -= self.demand[r * dims + d];
                    }
                }
                let last = *trip_start.last().expect("trip start");
                trip_start.push(last);
            }
            load.extend_from_slice(&cur);
        }
        (load, trip_start)
    }

    /// Positions where a single-node order fits on board trip by trip.
    fn single_positions(&self, st: &RouteState, fits: &[bool], prefix: bool) -> Vec<usize> {
        let trip_start = st.trip_start.as_ref().expect("route with reloads");
        let m = st.seq.len() - 2;
        let mut ok = vec![false; m + 1];
        if prefix {
            for i in 0..=m {
                ok[i] = fits[i] && (trip_start[i] == i || ok[i - 1]);
            }
        } else {
            for i in (0..=m).rev() {
                let ends_here = i == m || trip_start[i + 1] == i + 1;
                ok[i] = fits[i] && (ends_here || ok[i + 1]);
            }
        }
        (0..=m).filter(|&i| ok[i]).collect()
    }

    fn fits(&self, st: &RouteState, r: usize) -> Vec<bool> {
        let dims = self.dims;
        let positions = st.load.len() / dims;
        let cap = &self.cap[st.t * dims..st.t * dims + dims];
        let q = &self.demand[r * dims..r * dims + dims];
        if dims == 1 {
            let room = cap[0] - q[0] + EPS;
            return st.load.iter().map(|&x| x <= room).collect();
        }
        (0..positions)
            .map(|k| (0..dims).all(|d| st.load[k * dims + d] + q[d] <= cap[d] + EPS))
            .collect()
    }

    /// Whether `r` fits on top of the load after position `k`; the same
    /// comparison as `fits()`, without building the whole vector.
    #[inline]
    fn fits_at(&self, st: &RouteState, r: usize, k: usize) -> bool {
        let dims = self.dims;
        let cap = &self.cap[st.t * dims..st.t * dims + dims];
        let q = &self.demand[r * dims..r * dims + dims];
        if dims == 1 {
            return st.load[k] <= cap[0] - q[0] + EPS;
        }
        (0..dims).all(|d| st.load[k * dims + d] + q[d] <= cap[d] + EPS)
    }

    /// Positions a single stop may take on a route without reloads: a delivery
    /// from the depot needs room from the start (a prefix), a collection to the
    /// end (a suffix).
    fn single_bounds(&self, st: &RouteState, r: usize, prefix: bool) -> (usize, usize) {
        let m = st.seq.len() - 2;
        if prefix {
            let mut last = 0;
            while last <= m && self.fits_at(st, r, last) {
                last += 1;
            }
            (0, last)
        } else {
            let mut first = m + 1;
            while first > 0 && self.fits_at(st, r, first - 1) {
                first -= 1;
            }
            (first, m + 1)
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn min_duration_ok(
        &self,
        st: &RouteState,
        i: usize,
        j: Option<usize>,
        p: usize,
        d: usize,
        mid_min: f64,
        mid_amax: f64,
    ) -> bool {
        let t = st.t;
        let (s, e, l) = (&self.s, &self.e, &self.l);
        let seq = &st.seq;
        let h = &st.h;
        let a = seq[i];
        let b = seq[i + 1];
        let hp = h[i] + s[a] + self.tm(t, a, p);
        let (g0, dep, amax);
        match j {
            None => {
                let delta =
                    (s[a] + self.tm(t, a, p) + s[p] + self.tm(t, p, b)) - (s[a] + self.tm(t, a, b));
                g0 = st.g_total + delta;
                dep = pick_min(pick_min(st.lm_pre[i], st.lm_suf[i + 1] - delta), l[p] - hp);
                amax = pick_max(
                    pick_max(st.a_pre[i] + delta, st.a_suf[i + 1]),
                    e[p] + (g0 - hp),
                );
            }
            Some(jj) if jj == i => {
                let hd = hp + s[p] + self.tm(t, p, d);
                let delta =
                    (s[a] + self.tm(t, a, p) + s[p] + self.tm(t, p, d) + s[d] + self.tm(t, d, b))
                        - (s[a] + self.tm(t, a, b));
                g0 = st.g_total + delta;
                dep = pick_min(
                    pick_min(pick_min(st.lm_pre[i], st.lm_suf[i + 1] - delta), l[p] - hp),
                    l[d] - hd,
                );
                amax = pick_max(
                    pick_max(
                        pick_max(st.a_pre[i] + delta, st.a_suf[i + 1]),
                        e[p] + (g0 - hp),
                    ),
                    e[d] + (g0 - hd),
                );
            }
            Some(jj) => {
                let cj = seq[jj];
                let nx = seq[jj + 1];
                let d1 =
                    (s[a] + self.tm(t, a, p) + s[p] + self.tm(t, p, b)) - (s[a] + self.tm(t, a, b));
                let d2 = (s[cj] + self.tm(t, cj, d) + s[d] + self.tm(t, d, nx))
                    - (s[cj] + self.tm(t, cj, nx));
                let delta = d1 + d2;
                let hd = h[jj] + d1 + s[cj] + self.tm(t, cj, d);
                g0 = st.g_total + delta;
                dep = pick_min(
                    pick_min(
                        pick_min(
                            pick_min(st.lm_pre[i], mid_min - d1),
                            st.lm_suf[jj + 1] - delta,
                        ),
                        l[p] - hp,
                    ),
                    l[d] - hd,
                );
                amax = pick_max(
                    pick_max(
                        pick_max(
                            pick_max(st.a_pre[i] + delta, mid_amax + d2),
                            st.a_suf[jj + 1],
                        ),
                        e[p] + (g0 - hp),
                    ),
                    e[d] + (g0 - hd),
                );
            }
        }
        let duration = if g0 > amax - dep { g0 } else { amax - dep };
        duration <= self.max_dur[t] + EPS
    }

    /// Tails, heads and weights of the constraints on a fixed sequence (Python
    /// `_route_graph`); `rests` lengthens the travel of the gaps with the break.
    fn route_graph(&self, t: usize, nodes: &[usize], rests: Rest) -> Arcs {
        let (e, l, s) = (&self.e, &self.l, &self.s);
        let mut seq = Vec::with_capacity(nodes.len() + 2);
        seq.push(self.start[t]);
        seq.extend_from_slice(nodes);
        seq.push(self.end[t]);
        let m = seq.len();
        let z = m;
        let last = m - 1;
        let mut tails: Vec<usize> = Vec::with_capacity(4 * m);
        let mut heads: Vec<usize> = Vec::with_capacity(4 * m);
        let mut weights: Vec<f64> = Vec::with_capacity(4 * m);
        for k in 0..m {
            let node = seq[k];
            let (lo, hi) = if k == 0 {
                (self.t_min[t], self.start_lim[t])
            } else if k == last {
                (e[node], self.end_lim[t])
            } else {
                (e[node], l[node])
            };
            if hi < f64::INFINITY {
                tails.push(z);
                heads.push(k);
                weights.push(hi);
            }
            tails.push(k);
            heads.push(z);
            weights.push(-lo);
        }
        for k in 0..m - 1 {
            let (a, b) = (seq[k], seq[k + 1]);
            tails.push(k + 1);
            heads.push(k);
            if rests.gap == Some(k) {
                weights.push(-(s[a] + self.tm(t, a, b) + rests.minutes));
            } else if rests.first == Some(k) {
                weights.push(-(s[a] + self.tm(t, a, b) + rests.first_minutes));
            } else {
                weights.push(-(s[a] + self.tm(t, a, b)));
            }
        }
        for k in 1..last {
            let node = seq[k];
            if self.node_req[node] < 0 {
                continue;
            }
            let r = self.node_req[node] as usize;
            if self.pick[r] == node as i64 && self.max_ride[r] < f64::INFINITY {
                let target = self.deliv[r];
                if let Some(kd) = (1..last).find(|&x| seq[x] as i64 == target) {
                    tails.push(k);
                    heads.push(kd);
                    weights.push(self.max_ride[r] + s[node]);
                }
            }
        }
        if self.max_dur[t] < f64::INFINITY {
            tails.push(0);
            heads.push(last);
            weights.push(self.max_dur[t]);
        }
        (tails, heads, weights)
    }

    /// Bellman-Ford on the route's difference constraints (Python `exact_feasible`).
    fn exact_feasible(&self, t: usize, nodes: &[usize], rests: Rest) -> bool {
        let z = nodes.len() + 2;
        let (tails, heads, weights) = self.route_graph(t, nodes, rests);
        let mut dist = vec![f64::INFINITY; z + 1];
        dist[z] = 0.0;
        no_negative_cycle(&tails, &heads, &weights, &mut dist)
    }

    /// Exact feasibility of a fixed sequence under time-dependent travel (Python
    /// `traffic.route_ok`): windows by the earliest schedule, the shift cap by
    /// a departure between the earliest one and the latest one still on time.
    fn traffic_route_ok(&self, sp: &Speed, t: usize, nodes: &[usize]) -> bool {
        let mut seq = Vec::with_capacity(nodes.len() + 2);
        seq.push(self.start[t]);
        seq.extend_from_slice(nodes);
        seq.push(self.end[t]);
        let last = seq.len() - 1;
        let mut lim: Vec<f64> = seq.iter().map(|&node| self.l[node]).collect();
        lim[0] = self.start_lim[t];
        lim[last] = self.end_lim[t];
        let begin = self.forward(sp, t, &seq, self.t_min[t]);
        if begin.iter().zip(lim.iter()).any(|(&b, &hi)| b > hi + EPS) {
            return false;
        }
        let cap = self.max_dur[t];
        if cap == f64::INFINITY {
            return true;
        }
        if begin[last] - begin[0] <= cap + EPS {
            return true;
        }
        let latest = self.backward(sp, t, &seq, &lim)[0];
        self.within_cap(sp, t, &seq, latest)
    }

    /// Whether some departure up to `hi` is back within the shift cap (Python
    /// `traffic.first_within`): walk the linear pieces of the return time from
    /// the left, jumping over departures that cannot keep the cap.
    fn within_cap(&self, sp: &Speed, t: usize, seq: &[usize], hi: f64) -> bool {
        let (starts, factors) = (&sp.starts, &sp.factors);
        let n = starts.len();
        let cap = self.max_dur[t];
        // bisect_right(starts, x) - 1, at least 0.
        let period = |x: f64| starts.partition_point(|&b| b <= x).saturating_sub(1);
        let mut x = self.t_min[t];
        for _ in 0..(2 * n + 1) * seq.len() + 8 {
            let (mut at, mut slope, mut room) = (x, 1.0_f64, f64::INFINITY);
            for k in 1..seq.len() {
                let (a, b) = (seq[k - 1], seq[k]);
                let leave = at + self.s[a];
                let free_flow = self.tm(t, a, b);
                let arr = sp.arrive(leave, free_flow);
                if slope > 0.0 {
                    if free_flow > 0.0 {
                        let (u, v) = (period(leave), period(arr));
                        if u + 1 < n {
                            room = room.min((starts[u + 1] - leave) / slope);
                        }
                        slope = slope * factors[u] / factors[v];
                        if v + 1 < n {
                            room = room.min((starts[v + 1] - arr) / slope);
                        }
                    }
                    if arr < self.e[b] {
                        room = room.min((self.e[b] - arr) / slope);
                        slope = 0.0;
                    }
                }
                at = if arr > self.e[b] { arr } else { self.e[b] };
            }
            let over = at - x - cap;
            if over <= EPS {
                return true;
            }
            if slope < 1.0 {
                let step = over / (1.0 - slope);
                if step <= room {
                    return x + step <= hi + EPS;
                }
            }
            x += over.max(room);
            if x > hi + EPS || x == f64::INFINITY {
                return false;
            }
        }
        false
    }

    /// Exact feasibility with the rest rule (Python `route_exact`).
    fn route_exact(&self, t: usize, nodes: &[usize]) -> bool {
        if let Some(sp) = self.speed[t].as_ref() {
            return self.traffic_route_ok(sp, t, nodes);
        }
        let mut legal = false;
        self.rest_options(t, nodes, &mut |rests| {
            legal = self.exact_feasible(t, nodes, rests);
            legal
        });
        legal
    }

    /// Calls `visit` with every place the driver may take the break until it
    /// says stop (Python `rest_options`); never if the driving limit is out of
    /// reach.
    fn rest_options(&self, t: usize, nodes: &[usize], visit: &mut dyn FnMut(Rest) -> bool) {
        let limit = self.brk_drive[t];
        if limit == f64::INFINITY {
            visit(NO_REST);
            return;
        }
        let mut seq = Vec::with_capacity(nodes.len() + 2);
        seq.push(self.start[t]);
        seq.extend_from_slice(nodes);
        seq.push(self.end[t]);
        let legs: Vec<f64> = (0..seq.len() - 1)
            .map(|k| self.tm(t, seq[k], seq[k + 1]))
            .collect();
        let mut total = 0.0;
        for &leg in &legs {
            total += leg;
        }
        if total <= limit + EPS {
            visit(NO_REST);
            return;
        }
        if total > 2.0 * limit + EPS {
            return;
        }
        let low = total - limit - EPS;
        let high = limit + EPS;
        let mut done = 0.0;
        let mut admissible: Vec<usize> = Vec::new();
        for (k, &leg) in legs.iter().enumerate() {
            let after = done + leg;
            if (low <= done && done <= high) || (low <= after && after <= high) {
                admissible.push(k);
                if visit(Rest {
                    gap: Some(k),
                    minutes: self.brk_len[t],
                    ..NO_REST
                }) {
                    return;
                }
            }
            done = after;
        }
        if let Some((part1, part2)) = self.brk_split[t] {
            // The second part goes where a whole break could, the first in any
            // earlier gap: the driving counter resets only after the second.
            for &k in &admissible {
                for first in 0..k {
                    if visit(Rest {
                        gap: Some(k),
                        minutes: part2,
                        first: Some(first),
                        first_minutes: part1,
                    }) {
                        return;
                    }
                }
            }
        }
    }

    /// Extra driving of inserting `p`/`d` at `i`/`j` (Python `drive_delta`).
    fn drive_delta(&self, st: &RouteState, p: i64, d: i64, i: usize, j: usize) -> f64 {
        let t = st.t;
        let seq = &st.seq;
        let (a, b) = (seq[i], seq[i + 1]);
        if p < 0 || d < 0 {
            let u = if p >= 0 { p as usize } else { d as usize };
            return self.tm(t, a, u) + self.tm(t, u, b) - self.tm(t, a, b);
        }
        let (p, d) = (p as usize, d as usize);
        if j == i {
            return self.tm(t, a, p) + self.tm(t, p, d) + self.tm(t, d, b) - self.tm(t, a, b);
        }
        let (cj, nx) = (seq[j], seq[j + 1]);
        (self.tm(t, a, p) + self.tm(t, p, b) - self.tm(t, a, b))
            + (self.tm(t, cj, d) + self.tm(t, d, nx) - self.tm(t, cj, nx))
    }

    fn splice(nodes: &[usize], i: usize, j: usize, p: usize, d: Option<usize>) -> Vec<usize> {
        let mut out = Vec::with_capacity(nodes.len() + 2);
        match d {
            None => {
                out.extend_from_slice(&nodes[..i]);
                out.push(p);
                out.extend_from_slice(&nodes[i..]);
            }
            Some(dd) if j == i => {
                out.extend_from_slice(&nodes[..i]);
                out.push(p);
                out.push(dd);
                out.extend_from_slice(&nodes[i..]);
            }
            Some(dd) => {
                out.extend_from_slice(&nodes[..i]);
                out.push(p);
                out.extend_from_slice(&nodes[i..j]);
                out.push(dd);
                out.extend_from_slice(&nodes[j..]);
            }
        }
        out
    }

    fn apply(&self, nodes: &[usize], r: usize, i: usize, j: usize) -> Vec<usize> {
        let (p, d) = (self.pick[r], self.deliv[r]);
        if p >= 0 && d >= 0 {
            Self::splice(nodes, i, j, p as usize, Some(d as usize))
        } else {
            let u = if p >= 0 { p } else { d } as usize;
            Self::splice(nodes, i, i, u, None)
        }
    }

    fn single_candidates(
        &self,
        st: &RouteState,
        u: usize,
        r: usize,
        fits: &[bool],
        extra: f64,
        check_dur: bool,
        lazy: bool,
        prefix: bool,
        out: &mut Vec<Candidate>,
    ) -> Option<Candidate> {
        let t = st.t;
        let (seq, begin, late) = (&st.seq, &st.begin, &st.late);
        let s = &self.s;
        let (eu, lu, su) = (self.e[u], self.l[u], self.s[u]);
        let mut best: Option<Candidate> = None;
        // A delivery from the depot rides from its trip's start, a collection to
        // its trip's end; without reloads the trip is the whole route.
        let mut visit = |i: usize| {
            let (a, b) = (seq[i], seq[i + 1]);
            let arr = begin[i] + s[a] + self.tm(t, a, u);
            let bu = pick_max(arr, eu);
            if bu > lu + EPS || bu + su + self.tm(t, u, b) > late[i + 1] + EPS {
                return;
            }
            if check_dur && !self.min_duration_ok(st, i, None, u, u, 0.0, 0.0) {
                return;
            }
            let cand = (
                (self.cs(t, a, u) + self.cs(t, u, b) - self.cs(t, a, b)) + extra,
                i,
                i,
            );
            if lazy {
                out.push(cand);
            } else if best.as_ref().is_none_or(|bst| less(&cand, bst)) {
                best = Some(cand);
            }
        };
        if st.trip_start.is_some() {
            for i in self.single_positions(st, fits, prefix) {
                visit(i);
            }
        } else {
            let (lo, hi) = self.single_bounds(st, r, prefix);
            for i in lo..hi {
                visit(i);
            }
        }
        best
    }

    fn pair_candidates(
        &self,
        st: &RouteState,
        p: usize,
        d: usize,
        fits: &[bool],
        extra: f64,
        check_dur: bool,
        lazy: bool,
        out: &mut Vec<Candidate>,
    ) -> Option<Candidate> {
        let t = st.t;
        let (seq, begin, late) = (&st.seq, &st.begin, &st.late);
        let (e, l, s) = (&self.e, &self.l, &self.s);
        let (ep, lp, sp) = (e[p], l[p], s[p]);
        let (ed, ld, sd) = (e[d], l[d], s[d]);
        let tpd = self.tm(t, p, d);
        let cpd = self.cs(t, p, d);
        let m = seq.len() - 2;
        let mut best: Option<Candidate> = None;
        for i in 0..m + 1 {
            if !fits[i] {
                continue;
            }
            let (a, b) = (seq[i], seq[i + 1]);
            let arr = begin[i] + s[a] + self.tm(t, a, p);
            let bp = pick_max(arr, ep);
            if bp > lp + EPS {
                continue;
            }
            let arr_d = bp + sp + tpd;
            let bd = pick_max(arr_d, ed);
            if bd <= ld + EPS
                && bd + sd + self.tm(t, d, b) <= late[i + 1] + EPS
                && (!check_dur || self.min_duration_ok(st, i, Some(i), p, d, 0.0, 0.0))
            {
                let cand = (
                    (self.cs(t, a, p) + cpd + self.cs(t, d, b) - self.cs(t, a, b)) + extra,
                    i,
                    i,
                );
                if lazy {
                    out.push(cand);
                } else if best.as_ref().is_none_or(|bst| less(&cand, bst)) {
                    best = Some(cand);
                }
            }
            let detour_p = self.cs(t, a, p) + self.cs(t, p, b) - self.cs(t, a, b);
            let mut tcur = bp + sp + self.tm(t, p, b);
            let mut mid_min = f64::INFINITY;
            let mut mid_amax = f64::NEG_INFINITY;
            for j in i + 1..m + 1 {
                let cj = seq[j];
                let ej = e[cj];
                let bj = pick_max(tcur, ej);
                if bj > l[cj] + EPS || !fits[j] {
                    break;
                }
                if check_dur {
                    mid_min = pick_min(l[cj] - st.h[j], mid_min);
                    mid_amax = pick_max(ej + (st.g_total - st.h[j]), mid_amax);
                }
                let nx = seq[j + 1];
                let arr_d = bj + s[cj] + self.tm(t, cj, d);
                let bd = pick_max(arr_d, ed);
                if bd <= ld + EPS
                    && bd + sd + self.tm(t, d, nx) <= late[j + 1] + EPS
                    && (!check_dur || self.min_duration_ok(st, i, Some(j), p, d, mid_min, mid_amax))
                {
                    let cand = (
                        detour_p
                            + (self.cs(t, cj, d) + self.cs(t, d, nx) - self.cs(t, cj, nx))
                            + extra,
                        i,
                        j,
                    );
                    if lazy {
                        out.push(cand);
                    } else if best.as_ref().is_none_or(|bst| less(&cand, bst)) {
                        best = Some(cand);
                    }
                }
                tcur = bj + s[cj] + self.tm(t, cj, nx);
            }
        }
        best
    }

    /// Every insertion of `r` that keeps the windows under time-dependent travel
    /// (Python `traffic.candidates`); `positions` are the admissible spots of a
    /// single-node order. The shift cap is left to the exact check.
    #[allow(clippy::too_many_arguments)]
    fn traffic_candidates(
        &self,
        sp: &Speed,
        st: &RouteState,
        r: usize,
        fits: &[bool],
        extra: f64,
        positions: &[usize],
        out: &mut Vec<Candidate>,
    ) {
        let t = st.t;
        let (seq, begin, late) = (&st.seq, &st.begin, &st.late);
        let (e, lat, s) = (&self.e, &self.l, &self.s);
        let (p, d) = (self.pick[r], self.deliv[r]);
        let m = seq.len() - 2;
        if p < 0 || d < 0 {
            let u = if p >= 0 { p as usize } else { d as usize };
            for &i in positions {
                let (a, b) = (seq[i], seq[i + 1]);
                let arr = sp.arrive(begin[i] + s[a], self.tm(t, a, u));
                let bu = if arr > e[u] { arr } else { e[u] };
                if bu > lat[u] + EPS {
                    continue;
                }
                if sp.arrive(bu + s[u], self.tm(t, u, b)) > late[i + 1] + EPS {
                    continue;
                }
                out.push((
                    (self.cs(t, a, u) + self.cs(t, u, b) - self.cs(t, a, b)) + extra,
                    i,
                    i,
                ));
            }
            return;
        }
        let (p, d) = (p as usize, d as usize);
        for i in 0..m + 1 {
            if !fits[i] {
                continue;
            }
            let (a, b) = (seq[i], seq[i + 1]);
            let arr = sp.arrive(begin[i] + s[a], self.tm(t, a, p));
            let bp = if arr > e[p] { arr } else { e[p] };
            if bp > lat[p] + EPS {
                continue;
            }
            let arr_d = sp.arrive(bp + s[p], self.tm(t, p, d));
            let bd = if arr_d > e[d] { arr_d } else { e[d] };
            if bd <= lat[d] + EPS && sp.arrive(bd + s[d], self.tm(t, d, b)) <= late[i + 1] + EPS {
                out.push((
                    (self.cs(t, a, p) + self.cs(t, p, d) + self.cs(t, d, b) - self.cs(t, a, b))
                        + extra,
                    i,
                    i,
                ));
            }
            let detour_p = self.cs(t, a, p) + self.cs(t, p, b) - self.cs(t, a, b);
            let mut tcur = sp.arrive(bp + s[p], self.tm(t, p, b));
            for j in i + 1..m + 1 {
                let cj = seq[j];
                let bj = if tcur > e[cj] { tcur } else { e[cj] };
                if bj > lat[cj] + EPS || !fits[j] {
                    break;
                }
                let nx = seq[j + 1];
                let arr_d = sp.arrive(bj + s[cj], self.tm(t, cj, d));
                let bd = if arr_d > e[d] { arr_d } else { e[d] };
                if bd <= lat[d] + EPS
                    && sp.arrive(bd + s[d], self.tm(t, d, nx)) <= late[j + 1] + EPS
                {
                    out.push((
                        detour_p
                            + (self.cs(t, cj, d) + self.cs(t, d, nx) - self.cs(t, cj, nx))
                            + extra,
                        i,
                        j,
                    ));
                }
                tcur = sp.arrive(bj + s[cj], self.tm(t, cj, nx));
            }
        }
    }

    /// What request `r` adds to the route wherever it goes (Python `_flat_cost`).
    fn flat_cost(&self, st: &RouteState, r: usize) -> f64 {
        let t = st.t;
        let (p, d) = (self.pick[r], self.deliv[r]);
        let sp = if p >= 0 { self.s[p as usize] } else { 0.0 };
        let sd = if d >= 0 { self.s[d as usize] } else { 0.0 };
        let mut extra = self.svc_rate[t] * (sp + sd);
        if st.nodes.is_empty() {
            // An unused vehicle costs nothing, so the first order pays the whole
            // route: the start -> end leg every candidate subtracts is added back.
            extra += self.open_cost[t];
            extra += self.cs(t, st.seq[0], st.seq[1]);
        }
        extra
    }

    /// Places for `r` that loads and windows allow: all of them in `out` if
    /// `lazy`, else the cheapest one returned.
    fn scan(
        &self,
        st: &RouteState,
        r: usize,
        check_dur: bool,
        lazy: bool,
        out: &mut Vec<Candidate>,
    ) -> Option<Candidate> {
        let t = st.t;
        let (p, d) = (self.pick[r], self.deliv[r]);
        // The per-position vector is read only by pairs and by trips cut at
        // reloads; a single stop on a plain route needs just its bounds.
        let fits = if (p >= 0 && d >= 0) || st.trip_start.is_some() {
            self.fits(st, r)
        } else {
            Vec::new()
        };
        let extra = self.flat_cost(st, r);
        if let Some(sp) = self.speed[t].as_ref() {
            let positions: Vec<usize> = if p >= 0 && d >= 0 {
                Vec::new()
            } else if st.trip_start.is_some() {
                self.single_positions(st, &fits, d >= 0)
            } else {
                let (lo, hi) = self.single_bounds(st, r, d >= 0);
                (lo..hi).collect()
            };
            self.traffic_candidates(sp, st, r, &fits, extra, &positions, out);
            None
        } else if p >= 0 && d >= 0 {
            self.pair_candidates(
                st, p as usize, d as usize, &fits, extra, check_dur, lazy, out,
            )
        } else {
            let u = if d >= 0 { d } else { p } as usize;
            self.single_candidates(st, u, r, &fits, extra, check_dur, lazy, d >= 0, out)
        }
    }

    /// Every place for `r` that loads, windows and the driving limit allow,
    /// cheapest first (Python `insertions`).
    fn insertions(&self, st: &RouteState, r: usize, out: &mut Vec<Candidate>) {
        let t = st.t;
        self.scan(st, r, false, true, out);
        if self.brk_drive[t] < f64::INFINITY {
            let room = 2.0 * self.brk_drive[t] - st.drive + EPS;
            let (p, d) = (self.pick[r], self.deliv[r]);
            out.retain(|cand| self.drive_delta(st, p, d, cand.1, cand.2) <= room);
        }
        out.sort_by(|a, b| {
            a.0.partial_cmp(&b.0)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then(a.1.cmp(&b.1))
                .then(a.2.cmp(&b.2))
        });
    }

    fn best_insertion_state(&self, st: &RouteState, r: usize) -> Option<Candidate> {
        let t = st.t;
        if !self.allowed[r * self.n_types + t] {
            return None;
        }
        let rests = self.brk_drive[t] < f64::INFINITY;
        let timed = self.speed[t].is_some();
        let lazy =
            (self.has_ride && (st.has_ride || self.max_ride[r] < f64::INFINITY)) || rests || timed;
        let mut out: Vec<Candidate> = Vec::new();
        if !lazy {
            return self.scan(st, r, self.max_dur[t] < f64::INFINITY, false, &mut out);
        }
        self.insertions(st, r, &mut out);
        for cand in out.iter().take(LAZY_CHECKS) {
            let nodes = self.apply(&st.nodes, r, cand.1, cand.2);
            if self.route_exact(t, &nodes) {
                return Some(*cand);
            }
        }
        None
    }

    fn evaluate(&self, r: usize, slot: &Slot, rng: &mut Option<SplitMix64>, amp: f64) -> f64 {
        if !slot.offered {
            return MISSING;
        }
        let found = self.best_insertion_state(&slot.state, r);
        if let Some(gen) = rng.as_mut() {
            let jitter = amp * (2.0 * gen.uniform() - 1.0);
            return match found {
                None => MISSING,
                Some(c) => {
                    let value = c.0 + jitter;
                    if value > 0.0 {
                        value
                    } else {
                        0.0
                    }
                }
            };
        }
        match found {
            None => MISSING,
            Some(c) => c.0,
        }
    }

    fn repair_inner(
        &self,
        routes: Vec<(usize, Vec<usize>)>,
        unassigned: Vec<usize>,
        regret: usize,
        noise: f64,
        seed: u64,
        max_vehicles: Option<usize>,
    ) -> (Vec<(usize, Vec<usize>)>, Vec<usize>) {
        let mut rng = if noise > 0.0 {
            Some(SplitMix64::new(seed))
        } else {
            None
        };
        let amp = noise * self.max_cost;
        let mut slots: Vec<Slot> = Vec::new();
        let mut used = vec![0usize; self.n_types];
        for (t, nodes) in routes {
            if !nodes.is_empty() {
                slots.push(Slot {
                    state: self.state(t, nodes),
                    empty: false,
                    offered: true,
                });
                used[t] += 1;
            }
        }
        let limit = max_vehicles.unwrap_or_else(|| self.count.iter().sum());
        if used.iter().sum::<usize>() < limit {
            for t in 0..self.n_types {
                if used[t] < self.count[t] {
                    slots.push(Slot {
                        state: self.state(t, Vec::new()),
                        empty: true,
                        offered: true,
                    });
                }
            }
        }
        let mut pending = unassigned;
        pending.sort_unstable();
        pending.dedup();
        let mut table: Vec<Vec<f64>> = Vec::with_capacity(pending.len());
        for &r in &pending {
            let row: Vec<f64> = slots
                .iter()
                .map(|slot| self.evaluate(r, slot, &mut rng, amp))
                .collect();
            table.push(row);
        }
        let k = regret.max(1);
        let mut unserved: Vec<usize> = Vec::new();
        let mut sorted_row: Vec<f64> = Vec::new();
        while !pending.is_empty() {
            let mut pick: Option<(usize, (f64, f64, usize))> = None;
            for (idx, &r) in pending.iter().enumerate() {
                // Regret-k needs the k smallest costs in ascending order, not a
                // sorted row: a linear selection gives the same values, O(S).
                smallest_k(&table[idx], k, &mut sorted_row);
                let c1 = if sorted_row.is_empty() {
                    MISSING
                } else {
                    sorted_row[0]
                };
                if c1 >= MISSING {
                    continue;
                }
                let key = if k == 1 {
                    (0.0, c1, r)
                } else {
                    // Leaving the order out is one more option, merged into
                    // the routes after the best one (as `regret_repair` sorts
                    // it in): its penalty for an optional order, MISSING for
                    // a must-serve one, which leaves the old sums as they were.
                    let refuse = self.refuse[r];
                    let mut refused = false;
                    let mut next = 1;
                    let mut rg = 0.0;
                    for _ in 1..k {
                        let route = if next < sorted_row.len() {
                            sorted_row[next]
                        } else {
                            MISSING
                        };
                        let ch = if !refused && refuse < route {
                            refused = true;
                            refuse
                        } else {
                            next += 1;
                            route
                        };
                        rg += ch - c1;
                    }
                    (-rg, c1, r)
                };
                let better = match &pick {
                    None => true,
                    Some((_, pk)) => {
                        key.0 < pk.0
                            || (key.0 == pk.0 && (key.1 < pk.1 || (key.1 == pk.1 && key.2 < pk.2)))
                    }
                };
                if better {
                    pick = Some((idx, key));
                }
            }
            let Some((pidx, _)) = pick else {
                unserved.extend_from_slice(&pending);
                break;
            };
            let pick_r = pending[pidx];
            let values = &table[pidx];
            let mut best_slot = 0;
            for x in 1..slots.len() {
                if values[x] < values[best_slot] {
                    best_slot = x;
                }
            }
            let found = self
                .best_insertion_state(&slots[best_slot].state, pick_r)
                .expect("chosen slot must accept the request");
            let t = slots[best_slot].state.t;
            let new_nodes = self.apply(&slots[best_slot].state.nodes, pick_r, found.1, found.2);
            slots[best_slot].state = self.state(t, new_nodes);
            pending.remove(pidx);
            table.remove(pidx);
            let mut refresh = vec![best_slot];
            if slots[best_slot].empty {
                slots[best_slot].empty = false;
                used[t] += 1;
                if used.iter().sum::<usize>() >= limit {
                    for slot in slots.iter_mut() {
                        if slot.empty {
                            slot.offered = false;
                        }
                    }
                    for row in table.iter_mut() {
                        for (x, slot) in slots.iter().enumerate() {
                            if slot.empty {
                                row[x] = MISSING;
                            }
                        }
                    }
                } else if used[t] < self.count[t] {
                    slots.push(Slot {
                        state: self.state(t, Vec::new()),
                        empty: true,
                        offered: true,
                    });
                    refresh.push(slots.len() - 1);
                }
            }
            for (idx, &r) in pending.iter().enumerate() {
                for &x in &refresh {
                    let value = self.evaluate(r, &slots[x], &mut rng, amp);
                    let row = &mut table[idx];
                    if x < row.len() {
                        row[x] = value;
                    } else {
                        row.push(value);
                    }
                }
            }
        }
        let out_routes = slots
            .into_iter()
            .filter(|slot| !slot.state.nodes.is_empty())
            .map(|slot| (slot.state.t, slot.state.nodes))
            .collect();
        unserved.sort_unstable();
        (out_routes, unserved)
    }

    fn request_nodes(&self, r: usize) -> [i64; 2] {
        [self.pick[r], self.deliv[r]]
    }

    fn eject_inner(
        &self,
        routes: &[(usize, Vec<usize>)],
        v: usize,
        penalty: &[i64],
    ) -> Option<(usize, Vec<usize>, Vec<usize>)> {
        let mut options: Vec<(i64, usize, Vec<usize>)> = Vec::new();
        for (ri, (t, nodes)) in routes.iter().enumerate() {
            if !self.allowed[v * self.n_types + *t] {
                continue;
            }
            let mut on: Vec<usize> = nodes
                .iter()
                .filter(|&&n| self.node_req[n] >= 0)
                .map(|&n| self.node_req[n] as usize)
                .collect();
            on.sort_unstable();
            on.dedup();
            options.push((0, ri, Vec::new()));
            for &a in &on {
                options.push((penalty[a], ri, vec![a]));
            }
            for x in 0..on.len() {
                for y in x + 1..on.len() {
                    let (a, b) = (on[x], on[y]);
                    options.push((penalty[a] + penalty[b], ri, vec![a, b]));
                }
            }
        }
        options.sort();
        let mut best: Option<(i64, f64, usize, Vec<usize>, usize, usize, Vec<usize>)> = None;
        for (score, ri, eject) in options {
            if let Some(bst) = &best {
                if score > bst.0 {
                    break;
                }
            }
            let (t, nodes) = &routes[ri];
            let gone: Vec<i64> = eject
                .iter()
                .flat_map(|&e| self.request_nodes(e))
                .filter(|&n| n >= 0)
                .collect();
            let kept: Vec<usize> = nodes
                .iter()
                .copied()
                .filter(|&n| !gone.contains(&(n as i64)))
                .collect();
            if !eject.is_empty() && !self.route_exact(*t, &kept) {
                continue;
            }
            let st = self.state(*t, kept);
            let Some(found) = self.best_insertion_state(&st, v) else {
                continue;
            };
            let better = match &best {
                None => true,
                Some(bst) => {
                    score < bst.0
                        || (score == bst.0 && (found.0 < bst.1 || (found.0 == bst.1 && ri < bst.2)))
                }
            };
            if better {
                best = Some((score, found.0, ri, eject, found.1, found.2, st.nodes));
            }
        }
        best.map(|(_, _, ri, eject, i, j, kept)| (ri, self.apply(&kept, v, i, j), eject))
    }

    fn check_route(&self, t: usize, nodes: &[usize]) -> PyResult<()> {
        if t >= self.n_types {
            return Err(PyValueError::new_err("VRP_KERNEL_TYPE_OUT_OF_RANGE"));
        }
        if nodes
            .iter()
            .any(|&n| n >= self.n || (self.node_req[n] < 0 && self.reload_of[n] != t as i64))
        {
            return Err(PyValueError::new_err("VRP_KERNEL_NOT_A_SERVICE_NODE"));
        }
        Ok(())
    }
}

#[pymethods]
impl VrpKernel {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(
        n: usize,
        dims: usize,
        e: Vec<f64>,
        l: Vec<f64>,
        s: Vec<f64>,
        matrices: Vec<Vec<f64>>,
        time_idx: Vec<usize>,
        cost_idx: Vec<usize>,
        svc_rate: Vec<f64>,
        open_cost: Vec<f64>,
        cap: Vec<f64>,
        count: Vec<usize>,
        start: Vec<usize>,
        end: Vec<usize>,
        t_min: Vec<f64>,
        start_lim: Vec<f64>,
        end_lim: Vec<f64>,
        max_dur: Vec<f64>,
        pick: Vec<i64>,
        deliv: Vec<i64>,
        demand: Vec<f64>,
        max_ride: Vec<f64>,
        refuse: Vec<f64>,
        allowed: Vec<bool>,
        node_req: Vec<i64>,
        max_cost: f64,
        brk_drive: Vec<f64>,
        brk_len: Vec<f64>,
        reload_of: Vec<i64>,
        brk_split: Vec<Option<(f64, f64)>>,
        speed: Vec<Option<(Vec<f64>, Vec<f64>)>>,
    ) -> PyResult<Self> {
        let n_types = time_idx.len();
        let n_req = pick.len();
        let bad = |what: &str| PyValueError::new_err(format!("VRP_KERNEL_SHAPE:{what}"));
        if brk_split.len() != n_types || speed.len() != n_types {
            return Err(bad("types"));
        }
        let mut profiles: Vec<Option<Speed>> = Vec::with_capacity(n_types);
        for entry in speed {
            match entry {
                None => profiles.push(None),
                Some((starts, factors)) => {
                    let ordered = starts.windows(2).all(|w| w[1] > w[0]);
                    if starts.is_empty()
                        || starts.len() != factors.len()
                        || !ordered
                        || starts.iter().any(|x| !x.is_finite())
                        || factors.iter().any(|&f| !(f > 0.0 && f.is_finite()))
                    {
                        return Err(bad("speed"));
                    }
                    profiles.push(Some(Speed { starts, factors }));
                }
            }
        }
        if dims == 0
            || e.len() != n
            || l.len() != n
            || s.len() != n
            || node_req.len() != n
            || reload_of.len() != n
        {
            return Err(bad("nodes"));
        }
        if matrices.iter().any(|m| m.len() != n * n) {
            return Err(bad("matrix"));
        }
        let per_type = [
            cost_idx.len(),
            svc_rate.len(),
            open_cost.len(),
            count.len(),
            start.len(),
            end.len(),
            t_min.len(),
            start_lim.len(),
            end_lim.len(),
            max_dur.len(),
            brk_drive.len(),
            brk_len.len(),
        ];
        if n_types == 0 || per_type.iter().any(|&x| x != n_types) || cap.len() != n_types * dims {
            return Err(bad("types"));
        }
        if time_idx
            .iter()
            .chain(cost_idx.iter())
            .any(|&x| x >= matrices.len())
        {
            return Err(bad("matrix index"));
        }
        if start.iter().chain(end.iter()).any(|&x| x >= n) {
            return Err(bad("depot"));
        }
        if deliv.len() != n_req
            || max_ride.len() != n_req
            || refuse.len() != n_req
            || demand.len() != n_req * dims
            || allowed.len() != n_req * n_types
        {
            return Err(bad("requests"));
        }
        if pick.iter().chain(deliv.iter()).any(|&x| x >= n as i64)
            || node_req.iter().any(|&x| x >= n_req as i64)
        {
            return Err(bad("request nodes"));
        }
        let shared: Vec<Arc<Vec<f64>>> = matrices.into_iter().map(Arc::new).collect();
        let has_ride = max_ride.iter().any(|&x| x < f64::INFINITY);
        if reload_of.iter().any(|&x| x >= n_types as i64) {
            return Err(bad("reload types"));
        }
        let has_reload = reload_of.iter().any(|&x| x >= 0);
        Ok(Self {
            n,
            dims,
            e,
            l,
            s,
            n_types,
            time: time_idx.iter().map(|&k| Arc::clone(&shared[k])).collect(),
            cost: cost_idx.iter().map(|&k| Arc::clone(&shared[k])).collect(),
            svc_rate,
            open_cost,
            cap,
            count,
            start,
            end,
            t_min,
            start_lim,
            end_lim,
            max_dur,
            pick,
            deliv,
            demand,
            max_ride,
            refuse,
            allowed,
            node_req,
            has_ride,
            max_cost,
            brk_drive,
            brk_len,
            brk_split,
            speed: profiles,
            reload_of,
            has_reload,
        })
    }

    /// Regret-k repair; returns `(routes, unassigned)` like the Python reference.
    #[pyo3(signature = (routes, unassigned, regret, noise, seed, max_vehicles=None))]
    fn repair(
        &self,
        py: Python<'_>,
        routes: Vec<(usize, Vec<usize>)>,
        unassigned: Vec<usize>,
        regret: usize,
        noise: f64,
        seed: u64,
        max_vehicles: Option<usize>,
    ) -> PyResult<(Vec<(usize, Vec<usize>)>, Vec<usize>)> {
        for (t, nodes) in &routes {
            self.check_route(*t, nodes)?;
        }
        if unassigned.iter().any(|&r| r >= self.pick.len()) {
            return Err(PyValueError::new_err("VRP_KERNEL_REQUEST_OUT_OF_RANGE"));
        }
        Ok(py.detach(|| self.repair_inner(routes, unassigned, regret, noise, seed, max_vehicles)))
    }

    /// Cheapest feasible `(delta, i, j)` of request `r` in route `(t, nodes)`.
    fn best_insertion(
        &self,
        t: usize,
        nodes: Vec<usize>,
        r: usize,
    ) -> PyResult<Option<(f64, usize, usize)>> {
        self.check_route(t, &nodes)?;
        if r >= self.pick.len() {
            return Err(PyValueError::new_err("VRP_KERNEL_REQUEST_OUT_OF_RANGE"));
        }
        let st = self.state(t, nodes);
        Ok(self.best_insertion_state(&st, r))
    }

    /// Guided-ejection step: fit request `v` into one route by ejecting at most
    /// two orders, choosing the ejection set with the lowest penalty sum, then
    /// the cheapest insertion, then the lowest route index. Mirrors
    /// `Alns._eject_insert`; returns `(route index, new nodes, ejected)`.
    fn eject_insert(
        &self,
        py: Python<'_>,
        routes: Vec<(usize, Vec<usize>)>,
        v: usize,
        penalty: Vec<i64>,
    ) -> PyResult<Option<(usize, Vec<usize>, Vec<usize>)>> {
        for (t, nodes) in &routes {
            self.check_route(*t, nodes)?;
        }
        if v >= self.pick.len() || penalty.len() != self.pick.len() {
            return Err(PyValueError::new_err("VRP_KERNEL_REQUEST_OUT_OF_RANGE"));
        }
        Ok(py.detach(|| self.eject_inner(&routes, v, &penalty)))
    }

    /// Destroy and repair in which orders may leave their windows at a price,
    /// one search per seed, side by side. Returns the routes of the plans each
    /// of them accepted and which of them make its best plan. Mirrors
    /// `BundleSearch._explore`; the caller keeps traffic and paid waiting to
    /// the Python reference.
    fn explore(
        &self,
        py: Python<'_>,
        roads: Vec<(usize, Vec<usize>, Vec<bundles::Ask>)>,
        left: Vec<usize>,
        terms: bundles::Terms,
        rounds: usize,
        heat: f64,
        cooling: f64,
        seeds: Vec<u64>,
    ) -> PyResult<Vec<bundles::Seen>> {
        let n_req = self.pick.len();
        let bad = |what: &str| PyValueError::new_err(format!("VRP_KERNEL_SHAPE:{what}"));
        if self.speed.iter().any(Option::is_some) {
            return Err(bad("traffic"));
        }
        for (t, nodes, asks) in &roads {
            self.check_route(*t, nodes)?;
            if asks.iter().any(|a| a.order >= n_req || a.node >= self.n) {
                return Err(bad("asks"));
            }
        }
        if terms.penalty.len() != n_req || terms.never.len() != n_req || terms.near.len() != n_req {
            return Err(bad("orders"));
        }
        if left
            .iter()
            .chain(terms.near.iter().flatten())
            .any(|&r| r >= n_req)
        {
            return Err(PyValueError::new_err("VRP_KERNEL_REQUEST_OUT_OF_RANGE"));
        }
        if terms.reload_nodes.len() != self.n_types
            || terms.max_reloads.len() != self.n_types
            || terms.reload_nodes.iter().flatten().any(|&n| n >= self.n)
        {
            return Err(bad("reloads"));
        }
        if !(terms.grid > 0.0 && terms.width >= 0.0 && terms.hours.0 <= terms.hours.1) {
            return Err(bad("hours"));
        }
        Ok(py.detach(|| {
            seeds
                .par_iter()
                .map(|&seed| {
                    bundles::Search::new(self, &terms, seed).run(
                        roads.clone(),
                        left.clone(),
                        rounds,
                        heat,
                        cooling,
                    )
                })
                .collect()
        }))
    }

    /// Exact timing feasibility of a fixed sequence (ride and shift limits included).
    fn exact_feasible_route(&self, t: usize, nodes: Vec<usize>) -> PyResult<bool> {
        self.check_route(t, &nodes)?;
        Ok(self.route_exact(t, &nodes))
    }
}
