//! Min-cost assignment of routes to vehicle types (Python `fleet.min_cost_assignment`).
//!
//! Successive shortest paths by Bellman-Ford on the residual graph of a
//! transportation problem: source, routes, types, sink. Vehicles of two types
//! often cost the same, and then several assignments are optimal. Arcs are
//! stored and scanned in the order of the Python reference, with its
//! tolerance, so both settle on the same one.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

const TIE: f64 = 1e-12;

#[derive(Clone, Copy)]
struct Arc {
    to: usize,
    cap: usize,
    cost: f64,
    /// Index of the reverse arc in the list of `to`.
    back: usize,
}

fn add(graph: &mut [Vec<Arc>], from: usize, to: usize, cap: usize, cost: f64) {
    let (here, there) = (graph[from].len(), graph[to].len());
    graph[from].push(Arc {
        to,
        cap,
        cost,
        back: there,
    });
    graph[to].push(Arc {
        to: from,
        cap: 0,
        cost: -cost,
        back: here,
    });
}

fn solve(options: &[Vec<(usize, f64)>], capacity: &[usize]) -> Option<Vec<usize>> {
    let (rows, cols) = (options.len(), capacity.len());
    let (source, sink) = (rows + cols, rows + cols + 1);
    let n = rows + cols + 2;
    let mut graph: Vec<Vec<Arc>> = vec![Vec::new(); n];
    for (r, row) in options.iter().enumerate() {
        add(&mut graph, source, r, 1, 0.0);
        for &(k, cost) in row {
            add(&mut graph, r, rows + k, 1, cost);
        }
    }
    for (k, &units) in capacity.iter().enumerate() {
        if units > 0 {
            add(&mut graph, rows + k, sink, units, 0.0);
        }
    }
    let mut dist = vec![f64::INFINITY; n];
    let mut prev = vec![(usize::MAX, usize::MAX); n];
    for _ in 0..rows {
        dist.fill(f64::INFINITY);
        dist[source] = 0.0;
        for _ in 0..n - 1 {
            let mut changed = false;
            for u in 0..n {
                if dist[u] == f64::INFINITY {
                    continue;
                }
                for (idx, arc) in graph[u].iter().enumerate() {
                    if arc.cap > 0 && dist[u] + arc.cost < dist[arc.to] - TIE {
                        dist[arc.to] = dist[u] + arc.cost;
                        prev[arc.to] = (u, idx);
                        changed = true;
                    }
                }
            }
            if !changed {
                break;
            }
        }
        if dist[sink] == f64::INFINITY {
            return None;
        }
        let mut v = sink;
        while v != source {
            let (u, idx) = prev[v];
            graph[u][idx].cap -= 1;
            let back = graph[u][idx].back;
            graph[v][back].cap += 1;
            v = u;
        }
    }
    let column = |r: usize| {
        let taken = |a: &&Arc| (rows..rows + cols).contains(&a.to) && a.cap == 0;
        graph[r].iter().find(taken).map(|a| a.to - rows)
    };
    (0..rows).map(column).collect()
}

/// Column of every row at the least total cost, column `k` at most
/// `capacity[k]` times, or `None` if some row cannot be placed. A row lists
/// the columns open to it with their costs, in ascending order.
#[pyfunction]
pub fn min_cost_assignment(
    py: Python<'_>,
    options: Vec<Vec<(usize, f64)>>,
    capacity: Vec<usize>,
) -> PyResult<Option<Vec<usize>>> {
    let known = |&(k, cost): &(usize, f64)| k < capacity.len() && cost.is_finite();
    if !options.iter().flatten().all(known) {
        return Err(PyValueError::new_err("ASSIGNMENT_OPTION_INVALID"));
    }
    Ok(py.detach(|| solve(&options, &capacity)))
}
