//! Which promises to move together: destroy and repair in which an order may
//! leave its window at a price.
//!
//! Mirrors `BundleSearch._explore` (`src/mobiroute/vrp/bundles.py`) move by
//! move: the same draws from the same stream, the same sums in the same
//! order, so both return the same routes (see tests/test_vrp_native.py).

use std::cell::{OnceCell, RefCell};
use std::collections::HashMap;
use std::rc::Rc;

use pyo3::prelude::*;

use super::{pick_max, pick_min, Candidate, RouteState, SplitMix64, VrpKernel, EPS};

type Window = (f64, f64);

/// No offer buys more certainty of a yes than this (Python `consent.SURE`).
const SURE: f64 = 0.95;

/// One request to one customer (Python `Ask`).
#[derive(Clone, Copy, FromPyObject)]
pub(super) struct Ask {
    pub order: usize,
    pub node: usize,
    pub now: Window,
    pub window: Window,
}

impl Ask {
    /// How far the new window lies from today's (Python `Ask.minutes`).
    fn minutes(&self) -> f64 {
        pick_max(
            pick_max(0.0, self.window.0 - self.now.1),
            self.now.0 - self.window.1,
        )
    }
}

/// What a search needs to know beside the day itself (Python `Terms`).
#[derive(FromPyObject)]
pub(super) struct Terms {
    /// Penalty of leaving each order out.
    pub penalty: Vec<f64>,
    /// Orders whose customers must not be asked.
    pub never: Vec<bool>,
    /// For every order the others, the closest first.
    pub near: Vec<Vec<usize>>,
    pub reload_nodes: Vec<Vec<usize>>,
    pub max_reloads: Vec<usize>,
    pub hours: Window,
    pub width: f64,
    pub grid: f64,
    pub per_ask: f64,
    pub per_hour: f64,
    pub call: f64,
    /// Money a deal is taken to keep.
    pub stake: f64,
}

/// Type, stops, asks and money of a route.
pub(super) type Column = (usize, Vec<usize>, Vec<(usize, usize, Window, Window)>, f64);
/// What a search returns: the routes of every plan it accepted, in the order
/// they were first seen, and the best plan as positions among them.
pub(super) type Seen = (Vec<Column>, Vec<usize>);

impl Terms {
    /// What one more ask takes from a deal (Python `Consent.takes`).
    fn takes(&self, minutes: f64) -> f64 {
        let m = pick_max(self.per_ask + self.per_hour * minutes.abs() / 60.0, 1e-9);
        let discount = m * pick_min((self.stake / m).ln_1p(), -(-SURE).ln_1p());
        discount + self.stake * pick_max(m / (self.stake + m), 1.0 - SURE) + self.call
    }

    /// Whether an ask that brings `now` into `start` or a part of it may take
    /// less than `room` (Python `_hopeful`).
    fn hopeful(&self, start: Window, now: Window, room: f64) -> bool {
        let away = if start.0 > now.1 + EPS {
            pick_min(start.0 - self.grid, self.hours.1 - self.width) - now.1
        } else if start.1 < now.0 - EPS {
            now.0 - pick_max(start.1 + self.grid, self.hours.0 + self.width)
        } else {
            return true;
        };
        self.takes(pick_max(0.0, away - EPS)) < room
    }

    /// The window to ask for (Python `ask_window`).
    fn window(&self, start: Window, later: bool) -> Window {
        let (first, last) = start;
        let (open, close) = self.hours;
        if later {
            let mut lo = (first / self.grid - EPS).ceil() * self.grid;
            if lo > last + EPS {
                lo -= self.grid;
            }
            let lo = pick_max(pick_min(lo, close - self.width), open);
            (lo, pick_min(lo + self.width, close))
        } else {
            let mut hi = (last / self.grid + EPS).floor() * self.grid;
            if hi < first - EPS {
                hi += self.grid;
            }
            let hi = pick_min(pick_max(hi, open + self.width), close);
            (pick_max(hi - self.width, open), hi)
        }
    }
}

/// A place for an order in a route, with the ask it needs.
#[derive(Clone, Copy)]
struct Place {
    total: f64,
    slot: usize,
    i: usize,
    j: usize,
    ask: Option<Ask>,
}

/// One route of a plan under search; never changed, only replaced.
pub(super) struct Road {
    pub t: usize,
    pub nodes: Vec<usize>,
    pub asks: Vec<Ask>,
    pub money: f64,
    takes: f64,
    /// The route as it is and with one trip more (Python `slots_of`), built
    /// when an order is first tried here.
    slots: OnceCell<Vec<(RouteState, f64)>>,
    memo: RefCell<Vec<(usize, Option<Place>)>>,
}

struct Plan {
    roads: Vec<Rc<Road>>,
    left: Vec<usize>,
    value: f64,
}

/// A vehicle type, its stops and the windows agreed on: what makes a route
/// different from all others seen.
type Key = (usize, Vec<usize>, Vec<(u64, u64)>);

pub(super) struct Search<'a> {
    base: &'a VrpKernel,
    /// The day with the windows of the plan at hand.
    day: VrpKernel,
    terms: &'a Terms,
    rng: SplitMix64,
    empty: Vec<Rc<Road>>,
    seen: HashMap<Key, usize>,
    found: Vec<Rc<Road>>,
    scratch: Vec<Candidate>,
}

impl<'a> Search<'a> {
    pub fn new(base: &'a VrpKernel, terms: &'a Terms, seed: u64) -> Self {
        Self {
            base,
            day: base.clone(),
            terms,
            rng: SplitMix64::new(seed),
            empty: Vec::new(),
            seen: HashMap::new(),
            found: Vec::new(),
            scratch: Vec::new(),
        }
    }

    /// Destroy and repair with annealing.
    pub fn run(
        mut self,
        roads: Vec<(usize, Vec<usize>, Vec<Ask>)>,
        left: Vec<usize>,
        rounds: usize,
        mut heat: f64,
        cooling: f64,
    ) -> Seen {
        for (_, _, asks) in &roads {
            for a in asks {
                (self.day.e[a.node], self.day.l[a.node]) = a.window;
            }
        }
        let roads: Vec<Rc<Road>> = roads
            .into_iter()
            .map(|(t, nodes, asks)| Rc::new(self.road(t, nodes, asks)))
            .collect();
        self.empty = (0..self.base.n_types)
            .map(|t| Rc::new(self.road(t, Vec::new(), Vec::new())))
            .collect();
        let mut now = self.sum(roads, left);
        let mut least = now.value;
        let mut best = self.keep(&now);
        for _ in 0..rounds {
            let new = self.round(&now);
            let worse = new.value - now.value;
            if worse <= 0.0 || self.rng.uniform() < (-worse / heat).exp() {
                let at = self.keep(&new);
                if new.value < least {
                    least = new.value;
                    best = at;
                }
                now = new;
            }
            heat *= cooling;
        }
        let columns = self
            .found
            .iter()
            .map(|road| {
                let asks = road
                    .asks
                    .iter()
                    .map(|a| (a.order, a.node, a.now, a.window))
                    .collect();
                (road.t, road.nodes.clone(), asks, road.money)
            })
            .collect();
        (columns, best)
    }

    /// Keep the routes of an accepted plan; their positions among all kept.
    fn keep(&mut self, plan: &Plan) -> Vec<usize> {
        let mut at = Vec::with_capacity(plan.roads.len());
        for road in &plan.roads {
            let windows = road
                .asks
                .iter()
                .map(|a| (a.window.0.to_bits(), a.window.1.to_bits()))
                .collect();
            let next = self.found.len();
            let k = *self
                .seen
                .entry((road.t, road.nodes.clone(), windows))
                .or_insert(next);
            if k == next {
                self.found.push(Rc::clone(road));
            }
            at.push(k);
        }
        at
    }

    fn pick(&mut self, n: usize) -> usize {
        (self.rng.uniform() * n as f64) as usize
    }

    // -- plans ------------------------------------------------------------

    fn road(&self, t: usize, nodes: Vec<usize>, asks: Vec<Ask>) -> Road {
        let mut takes = 0.0;
        for a in &asks {
            takes += self.terms.takes(a.minutes());
        }
        let money = if nodes.is_empty() {
            0.0
        } else {
            self.money(t, &nodes)
        };
        Road {
            t,
            nodes,
            asks,
            money,
            takes,
            slots: OnceCell::new(),
            memo: RefCell::new(Vec::new()),
        }
    }

    /// Fee, arcs and service of a route (Python `_money`).
    fn money(&self, t: usize, nodes: &[usize]) -> f64 {
        let k = self.base;
        let mut total = k.open_cost[t];
        let mut at = k.start[t];
        let mut service = 0.0;
        for &node in nodes {
            total += k.cs(t, at, node);
            service += k.s[node];
            at = node;
        }
        total += k.cs(t, at, k.end[t]);
        total + k.svc_rate[t] * service
    }

    fn sum(&self, roads: Vec<Rc<Road>>, mut left: Vec<usize>) -> Plan {
        left.sort_unstable();
        let mut value = 0.0;
        for road in &roads {
            value += road.money;
        }
        for &r in &left {
            value += self.terms.penalty[r];
        }
        for road in &roads {
            value += road.takes;
        }
        Plan { roads, left, value }
    }

    /// Write the windows these routes agreed on into the working copy.
    fn agree(&mut self, roads: &[Rc<Road>]) {
        self.day.e.copy_from_slice(&self.base.e);
        self.day.l.copy_from_slice(&self.base.l);
        for road in roads {
            for a in &road.asks {
                (self.day.e[a.node], self.day.l[a.node]) = a.window;
            }
        }
    }

    // -- one round ----------------------------------------------------------

    fn round(&mut self, now: &Plan) -> Plan {
        self.agree(&now.roads);
        let mut gone = self.choose(now);
        let mut roads: Vec<Rc<Road>> = Vec::with_capacity(now.roads.len() + 1);
        for road in &now.roads {
            let order_of = |n: usize| self.base.node_req[n];
            if !road
                .nodes
                .iter()
                .any(|&n| order_of(n) >= 0 && gone[order_of(n) as usize])
            {
                roads.push(Rc::clone(road));
                continue;
            }
            let rest: Vec<usize> = road
                .nodes
                .iter()
                .copied()
                .filter(|&n| order_of(n) < 0 || !gone[order_of(n) as usize])
                .collect();
            let kept = self.tidy(&rest);
            if !kept.is_empty() && self.remainder_ok(road.t, &road.nodes, &kept) {
                let asks = road
                    .asks
                    .iter()
                    .copied()
                    .filter(|a| !gone[a.order])
                    .collect();
                roads.push(Rc::new(self.road(road.t, kept, asks)));
            } else {
                for &n in &kept {
                    if self.base.node_req[n] >= 0 {
                        gone[self.base.node_req[n] as usize] = true;
                    }
                }
            }
        }
        self.agree(&roads);
        for &r in &now.left {
            gone[r] = true;
        }
        let pending = (0..gone.len()).filter(|&r| gone[r]).collect();
        self.repair(roads, pending)
    }

    /// Orders to take out (Python `_choose`).
    fn choose(&mut self, now: &Plan) -> Vec<bool> {
        let n = self.base.pick.len();
        let mut gone = vec![false; n];
        let kind = self.rng.uniform();
        let asked: Vec<usize> = now
            .roads
            .iter()
            .flat_map(|road| road.asks.iter().map(|a| a.order))
            .collect();
        let mut chosen: Vec<usize> = Vec::new();
        if kind < 0.45 && !now.roads.is_empty() {
            let x = self.pick(now.roads.len());
            for &node in &now.roads[x].nodes {
                let r = self.base.node_req[node];
                if r >= 0 && !gone[r as usize] {
                    gone[r as usize] = true;
                    chosen.push(r as usize);
                }
            }
            if chosen.len() > STRETCH {
                let first = self.pick(chosen.len());
                let end = (first + STRETCH).min(chosen.len());
                chosen = chosen[first..end].to_vec();
                gone.fill(false);
                for &r in &chosen {
                    gone[r] = true;
                }
            }
        } else if kind < 0.6 && !asked.is_empty() {
            chosen.push(asked[self.pick(asked.len())]);
        } else {
            chosen.push(self.pick(n));
        }
        for &r in &chosen {
            gone[r] = true;
        }
        let room = n.min(chosen.len() + 1 + self.pick(6));
        while chosen.len() < room {
            let from = chosen[self.pick(chosen.len())];
            let free: Vec<usize> = self.terms.near[from]
                .iter()
                .copied()
                .filter(|&r| !gone[r])
                .collect();
            if free.is_empty() {
                break;
            }
            let u = self.rng.uniform();
            let r = free[(free.len() as f64 * (u * u * (u * u))) as usize];
            chosen.push(r);
            gone[r] = true;
        }
        gone
    }

    /// Regret-2 insertion; an order may keep its promise or move it at a price.
    fn repair(&mut self, roads: Vec<Rc<Road>>, mut pending: Vec<usize>) -> Plan {
        let noise = if self.rng.uniform() < 0.5 { 0.0 } else { 0.25 };
        let mut used = vec![0usize; self.base.n_types];
        for road in &roads {
            used[road.t] += 1;
        }
        let mut columns = roads;
        for road in &self.empty {
            if used[road.t] < self.base.count[road.t] {
                columns.push(Rc::clone(road));
            }
        }
        let mut table: Vec<Vec<Option<Place>>> = Vec::with_capacity(pending.len());
        for &r in &pending {
            let row = (0..columns.len())
                .map(|x| self.best(r, &columns[x]))
                .collect();
            table.push(row);
        }
        while !pending.is_empty() {
            let mut pick: Option<(f64, f64, usize, usize)> = None;
            for (y, row) in table.iter().enumerate() {
                let r = pending[y];
                let penalty = self.terms.penalty[r];
                let mut first = self.base.refuse[r];
                let mut second = first;
                let mut at = usize::MAX;
                for (x, place) in row.iter().enumerate() {
                    let Some(place) = place else { continue };
                    if place.total >= penalty {
                        continue;
                    }
                    let mut total = place.total;
                    if noise > 0.0 {
                        total *= 1.0 + noise * (self.rng.uniform() - 0.5);
                    }
                    if at == usize::MAX || total < first {
                        second = first;
                        first = total;
                        at = x;
                    } else if total < second {
                        second = total;
                    }
                }
                if at == usize::MAX {
                    continue;
                }
                let regret = first - second;
                // Orders come in ascending number, so an equal key keeps the earlier one.
                if pick.is_none_or(|p| regret < p.0 || (regret == p.0 && first < p.1)) {
                    pick = Some((regret, first, y, at));
                }
            }
            let Some((_, _, y, x)) = pick else { break };
            let r = pending.remove(y);
            let place = table.remove(y)[x].expect("a chosen place exists");
            let old = Rc::clone(&columns[x]);
            let mut asks = old.asks.clone();
            if let Some(ask) = place.ask {
                asks.push(ask);
                (self.day.e[ask.node], self.day.l[ask.node]) = ask.window;
            }
            let state = &old.slots.get().expect("an order was tried here")[place.slot].0;
            let nodes = self.base.apply(&state.nodes, r, place.i, place.j);
            columns[x] = Rc::new(self.road(old.t, nodes, asks));
            for (y, &q) in pending.iter().enumerate() {
                table[y][x] = self.best(q, &columns[x]);
            }
            if old.nodes.is_empty() {
                used[old.t] += 1;
                if used[old.t] < self.base.count[old.t] {
                    for (y, &q) in pending.iter().enumerate() {
                        let place = self.best(q, &old);
                        table[y].push(place);
                    }
                    columns.push(old);
                }
            }
        }
        columns.retain(|road| !road.nodes.is_empty());
        self.sum(columns, pending)
    }

    // -- one place ------------------------------------------------------------

    /// The cheapest place for `r` in this route, with the promise kept or moved.
    fn best(&mut self, r: usize, road: &Rc<Road>) -> Option<Place> {
        if let Some(&(_, found)) = road.memo.borrow().iter().find(|m| m.0 == r) {
            return found;
        }
        let found = if self.base.allowed[r * self.base.n_types + road.t] {
            self.search(r, road)
        } else {
            None
        };
        road.memo.borrow_mut().push((r, found));
        found
    }

    fn search(&mut self, r: usize, road: &Rc<Road>) -> Option<Place> {
        let slots = road.slots.get_or_init(|| self.slots(road));
        let mut total = f64::INFINITY;
        let mut best: Option<Place> = None;
        let mut found = std::mem::take(&mut self.scratch);
        for u in [self.base.pick[r], self.base.deliv[r]] {
            if u < 0 {
                continue;
            }
            let u = u as usize;
            let now = (self.day.e[u], self.day.l[u]);
            if !self.terms.never[r] {
                self.day.e[u] = pick_min(now.0, self.terms.hours.0);
                self.day.l[u] = pick_max(now.1, self.terms.hours.1);
            }
            for (x, (state, extra)) in slots.iter().enumerate() {
                found.clear();
                self.day.insertions(state, r, &mut found);
                for &(delta, i, j) in &found {
                    let cost = delta + extra;
                    if cost >= total {
                        break;
                    }
                    let Some(start) = self.day.placed_range(state, r, u, i, j) else {
                        continue;
                    };
                    if !self.terms.hopeful(start, now, total - cost) {
                        continue;
                    }
                    if self.base.has_reload {
                        let nodes = self.base.apply(&state.nodes, r, i, j);
                        if self.tidy(&nodes) != nodes {
                            continue;
                        }
                    }
                    let mut weigh = |start: Window| {
                        let mut ask = None;
                        let mut takes = 0.0;
                        let mut window = now;
                        let away = outside(start, now);
                        if away != 0.0 {
                            window = self.terms.window(start, away > 0.0);
                            let moved = Ask {
                                order: r,
                                node: u,
                                now,
                                window,
                            };
                            takes = self.terms.takes(moved.minutes());
                            ask = Some(moved);
                        }
                        if pick_max(window.0, start.0) > pick_min(window.1, start.1) + EPS {
                            return;
                        }
                        if cost + takes < total {
                            total = cost + takes;
                            best = Some(Place {
                                total,
                                slot: x,
                                i,
                                j,
                                ask,
                            });
                        }
                    };
                    if self.day.plain(state, r, i, j) {
                        weigh(start);
                    } else {
                        let nodes = self.base.apply(&state.nodes, r, i, j);
                        let at = nodes.iter().position(|&n| n == u).expect("placed");
                        for start in self.day.starts(state.t, &nodes, at) {
                            weigh(start);
                        }
                    }
                }
            }
            (self.day.e[u], self.day.l[u]) = now;
        }
        self.scratch = found;
        best
    }

    /// The route as it is, and with one empty trip more wherever it may start
    /// one (Python `slots_of`), with the money its plan does not show yet.
    fn slots(&self, road: &Road) -> Vec<(RouteState, f64)> {
        let t = road.t;
        let nodes = &road.nodes;
        let mut out = vec![(self.day.state(t, nodes.clone()), 0.0)];
        let reload_of = &self.base.reload_of;
        let reloads: Vec<usize> = (0..nodes.len())
            .filter(|&x| reload_of[nodes[x]] >= 0)
            .collect();
        if nodes.is_empty() || reloads.len() >= self.terms.max_reloads[t] {
            return out;
        }
        let spare = self.terms.reload_nodes[t]
            .iter()
            .find(|n| !nodes.contains(n));
        let Some(&stop) = spare else { return out };
        let money = self.money(t, nodes);
        let places = std::iter::once(0)
            .chain(reloads)
            .chain(std::iter::once(nodes.len()));
        for x in places {
            let mut longer = nodes.clone();
            longer.insert(x, stop);
            if self.day.route_exact(t, &longer) {
                let extra = self.money(t, &longer) - money;
                out.push((self.day.state(t, longer), extra));
            }
        }
        out
    }

    /// Drop reload stops that end an empty trip (Python `tidy_reloads`).
    fn tidy(&self, nodes: &[usize]) -> Vec<usize> {
        let reload_of = &self.base.reload_of;
        let mut out: Vec<usize> = Vec::with_capacity(nodes.len());
        for &node in nodes {
            if reload_of[node] >= 0 && out.last().is_none_or(|&prev| reload_of[prev] >= 0) {
                continue;
            }
            out.push(node);
        }
        while out.last().is_some_and(|&last| reload_of[last] >= 0) {
            out.pop();
        }
        out
    }

    /// Whether a legal route stays legal without some of its stops (Python
    /// `remainder_ok`).
    fn remainder_ok(&self, t: usize, nodes: &[usize], kept: &[usize]) -> bool {
        let k = &self.day;
        if k.brk_drive[t] == f64::INFINITY && !self.longer_leg(t, nodes, kept) {
            return true;
        }
        k.route_exact(t, kept)
    }

    fn longer_leg(&self, t: usize, nodes: &[usize], kept: &[usize]) -> bool {
        let k = self.base;
        let end = k.end[t];
        let (mut last, mut at) = (k.start[t], k.start[t]);
        let mut way = 0.0;
        let mut pos = 0;
        for &node in nodes.iter().chain(std::iter::once(&end)) {
            way += k.tm(t, at, node);
            if node == *kept.get(pos).unwrap_or(&end) {
                if at != last && k.tm(t, last, node) > way + EPS {
                    return true;
                }
                last = node;
                way = 0.0;
                pos += 1;
            } else {
                way += k.s[node];
            }
            at = node;
        }
        false
    }
}

const STRETCH: usize = 12;

/// Minutes between the window and the possible moments (Python `Spot.outside`).
fn outside(start: Window, now: Window) -> f64 {
    if start.0 > now.1 + EPS {
        start.0 - now.1
    } else if start.1 < now.0 - EPS {
        start.1 - now.0
    } else {
        0.0
    }
}

impl VrpKernel {
    /// Whether the closed form of the start range is exact for this place: no
    /// ride limit, no break.
    fn plain(&self, st: &RouteState, r: usize, i: usize, j: usize) -> bool {
        if self.has_ride && (st.has_ride || self.max_ride[r] < f64::INFINITY) {
            return false;
        }
        let limit = self.brk_drive[st.t];
        limit == f64::INFINITY
            || st.drive + self.drive_delta(st, self.pick[r], self.deliv[r], i, j) <= limit + EPS
    }

    /// The moments at which stop `u` can start once `r` is inserted at `(i, j)`,
    /// from the route state (Python `placed_range`).
    fn placed_range(
        &self,
        st: &RouteState,
        r: usize,
        u: usize,
        i: usize,
        j: usize,
    ) -> Option<Window> {
        let t = st.t;
        let (s, e, lat, h) = (&self.s, &self.e, &self.l, &st.h);
        let (seq, cap) = (&st.seq, self.max_dur[t]);
        let (a, b) = (seq[i], seq[i + 1]);
        let (p, d) = (self.pick[r], self.deliv[r]);
        let (mut first, mut last, home, out, to_u, after);
        if p < 0 || d < 0 {
            to_u = h[i] + s[a] + self.tm(t, a, u);
            after = s[u] + self.tm(t, u, b) + (st.g_total - h[i + 1]);
            first = pick_max(st.begin[i] + s[a] + self.tm(t, a, u), e[u]);
            last = pick_min(st.late[i + 1] - self.tm(t, u, b) - s[u], lat[u]);
            let delta = to_u + after - st.g_total;
            home = pick_max(st.a_pre[i] + delta, st.a_suf[i + 1]);
            out = pick_min(st.lm_pre[i], st.lm_suf[i + 1] - delta);
        } else {
            let (p, d) = (p as usize, d as usize);
            let to_p = h[i] + s[a] + self.tm(t, a, p);
            let first_p = pick_max(st.begin[i] + s[a] + self.tm(t, a, p), e[p]);
            let mut last_p = lat[p];
            let (mut at, mut prev) = (to_p, p);
            let mut now = first_p;
            let (mut mid_home, mut mid_out) = (f64::NEG_INFINITY, f64::INFINITY);
            for &node in &seq[i + 1..j + 1] {
                at += s[prev] + self.tm(t, prev, node);
                now = pick_max(now + s[prev] + self.tm(t, prev, node), e[node]);
                last_p = pick_min(last_p, lat[node] - (at - to_p));
                mid_home = pick_max(mid_home, e[node] - at);
                mid_out = pick_min(mid_out, lat[node] - at);
                prev = node;
            }
            let nx = seq[j + 1];
            let to_d = at + s[prev] + self.tm(t, prev, d);
            now = pick_max(now + s[prev] + self.tm(t, prev, d), e[d]);
            last = pick_min(lat[d], st.late[j + 1] - self.tm(t, d, nx) - s[d]);
            let whole = to_d + s[d] + self.tm(t, d, nx) + (st.g_total - h[j + 1]);
            let delta = whole - st.g_total;
            let (other, to_other) = if u == d { (p, to_p) } else { (d, to_d) };
            home = pick_max(
                pick_max(
                    pick_max(st.a_pre[i] + delta, mid_home + whole),
                    st.a_suf[j + 1],
                ),
                e[other] + whole - to_other,
            );
            out = pick_min(
                pick_min(pick_min(st.lm_pre[i], mid_out), st.lm_suf[j + 1] - delta),
                lat[other] - to_other,
            );
            if u == d {
                first = now;
                to_u = to_d;
            } else {
                first = first_p;
                last = pick_min(last_p, last - (to_d - to_p));
                to_u = to_p;
            }
            after = whole - to_u;
        }
        if cap < f64::INFINITY {
            if to_u + after > cap + EPS || home - out > cap + EPS {
                return None;
            }
            first = pick_max(first, home + to_u - cap);
            last = pick_min(last, cap + out - after);
        }
        (first <= last + EPS).then_some((first, last))
    }

    /// Every interval of moments of `nodes[k]` over the places of the break
    /// (Python `starts` and `start_range`).
    fn starts(&self, t: usize, nodes: &[usize], k: usize) -> Vec<Window> {
        let z = nodes.len() + 2;
        let mut out: Vec<Window> = Vec::new();
        self.rest_options(t, nodes, &mut |rests| {
            let (tails, heads, weights) = self.route_graph(t, nodes, rests);
            if let Some(early) = distances_to(z, &tails, &heads, &weights) {
                let reversed = |v: &[usize]| v.iter().rev().copied().collect::<Vec<_>>();
                let weights: Vec<f64> = weights.iter().rev().copied().collect();
                if let Some(late) = distances_to(z, &reversed(&heads), &reversed(&tails), &weights)
                {
                    let found = (-early[k + 1], late[k + 1]);
                    if !out.contains(&found) {
                        out.push(found);
                    }
                }
            }
            false
        });
        out
    }
}

/// Shortest paths to `root` among `root + 1` vertices, or `None` if the
/// constraints clash (Python `_distances_to`).
fn distances_to(
    root: usize,
    tails: &[usize],
    heads: &[usize],
    weights: &[f64],
) -> Option<Vec<f64>> {
    let mut dist = vec![f64::INFINITY; root + 1];
    dist[root] = 0.0;
    super::no_negative_cycle(tails, heads, weights, &mut dist).then_some(dist)
}
