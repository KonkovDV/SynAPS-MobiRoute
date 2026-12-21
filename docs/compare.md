# Comparing methods and plans

[Русская версия](compare.ru.md)

`mobiroute.vrp.compare` runs several methods on a set of days, adds plans
made elsewhere, checks every plan with the same verifier, prices every plan
with the same cost model, and compares each method with a reference by
paired statistics. It answers the two questions of a pilot: is the engine's
plan better than the client's for the same day, and which of the engine's
methods should run. A choice between methods becomes a measurement: how
often one is better, by how much, and how likely such a result would be if
the two were equally good.

## What is compared

* Days: a list of `Instance`s, one per operating day with its orders, fleet
  and rules, read for example with `io.load_benchmark` or `geo.load`. Day
  names must be unique: outside plans and table rows are keyed by them.
* Methods, under the names `vrp-solve --solver` uses:
  * `alns`: adaptive large neighbourhood search with
    `AlnsConfig(iterations, time_limit, seed)`. Without `iterations` it
    uses the whole time limit;
  * `ortools`: the OR-Tools Routing baseline with the time limit as its
    wall-clock budget;
  * `exact`: CP-SAT warm-started from the best of four ALNS plans, as
    `vrp-solve --solver exact` runs it: a deterministic warm run on half of
    the time limit, a cold run on the other half when the warm one does not
    prove optimality, and the verified plan with the lowest search objective
    among these runs and the ALNS start. Days of more than `exact_cap`
    orders (30 by default) are skipped, and the run records why.
* Outside plans: `external={"client": {"day name": plan}}`, plans read from
  files in the shape of `solution.json` with `Solution.from_json`. They are
  verified and scored exactly as the methods' plans.
* A reference: one of the methods or outside labels, by default the first
  method. Every other method or label is paired with it.

A day and a method give one run. A method that does not model a rule of the
day (OR-Tools and CP-SAT refuse drivers' rests, reload stops, speed profiles
and paid shifts with an error code, and OR-Tools also a day that mixes
pickup-only and delivery-only orders) leaves an empty cell with that code
instead of stopping the comparison; a day with no outside plan leaves an
empty cell too.

### What a run records

| Field | Meaning |
| --- | --- |
| `verified` | the plan keeps every rule (`verdict.feasible`) |
| `complete` | every mandatory order has a vehicle |
| `served`, `left_out` | orders served; mandatory orders left without a vehicle |
| `cost` | `verdict.cost.total`: fixed and variable money of the routes, without search penalties |
| `distance`, `vehicles` | from the same verdict |
| `empty_km` | kilometres with nothing on board (`kpi.plan_kpi`); only a feasible plan has a schedule |
| `seconds` | wall clock of the method, verification excluded; none for outside plans |
| `skipped` | why there is no plan: `EXACT_SIZE_CAP:45>30`, a solver's error code, or `NO_PLAN` |

## Why one verifier and one objective

Every solver keeps its own books. OR-Tools works in scaled integers, rounding
times up and costs to the nearest unit; the CP-SAT model rounds travel up to
its time grid; ALNS keeps route costs in a memo. A client's plan comes from a
spreadsheet or a dispatcher's experience, and nobody has checked it against
the windows and capacities. If each plan were scored by whoever made it, the
comparison would measure rounding and bookkeeping as much as planning.

So every plan, whoever made it, is re-timed and re-priced by `vrp.verify`
([one verifier, no trust in solvers](architecture.md#one-verifier-no-trust-in-solvers)),
and its cost comes from the instance's cost model, the same for all. A plan
that breaks a rule is shown with the codes of its violations, and its cost is
shown for information, but it is not scored: a cheaper plan that cannot be
driven is not cheaper. A plan that leaves a mandatory order without a vehicle
is not scored either: it does less work than the others.

## The statistics

### Paired relative differences

For a method and the reference, let $`D`$ be the days on which both plans
are verified and complete, $`n = |D|`$. The other days are counted as
excluded and listed with the reason. On a day $`d \in D`$ with the method's
value $`x_d`$ and the reference's $`y_d`$ (cost or distance):

```math
r_d = \frac{x_d - y_d}{y_d}
```

$`r_d < 0`$ means the method is better on day $`d`$. Pairing removes the
spread between days, since a heavy day is expensive for every method; the
ratio puts large and small days on one scale. A day with $`y_d = 0`$ is a tie
when $`x_d = 0`$ and is excluded otherwise. With $`\varepsilon = 10^{-9}`$,
far below any difference that matters in money and above the rounding error
of summing the same legs in another order, the days split into wins, ties
and losses:

```math
w = \big|\{d : r_d \le -\varepsilon\}\big|, \qquad
l = \big|\{d : r_d \ge \varepsilon\}\big|, \qquad
t = n - w - l
```

The report gives the mean $`\bar r = \frac{1}{n}\sum_{d \in D} r_d`$ and the
median of $`r_d`$, in percent.

### Bootstrap interval of the mean

$`B = 10\,000`$ samples of $`n`$ days are drawn with replacement from a fixed
seed, and each gives a mean:

```math
\bar r^{*}_b = \frac{1}{n} \sum_{i=1}^{n} r_{J_{bi}}, \qquad
J_{bi} \sim \mathrm{U}\{1, \dots, n\}, \qquad b = 1, \dots, B
```

The 95% interval runs between the 2.5% and 97.5% quantiles of the
$`B`$ means (linear interpolation between order statistics):

```math
\mathrm{CI}_{95\%} = \big[\, q_{0.025}(\bar r^{*}),\ q_{0.975}(\bar r^{*}) \,\big]
```

This is the percentile interval of Efron and Tibshirani (1993). It assumes no
shape of the distribution, which matters for routing: a method that is a
little better on most days can be much worse on one hard day, and a $`t`$
interval would assume that away. The seed is fixed, so the same differences
give the same interval on every run and machine.

### Sign test

If the two methods were equally good, every day that is not a tie would be a
win with probability one half. The sign test asks how unusual the split
$`w : l`$ is under that hypothesis:

```math
p = \min\Big(1,\ 2 \sum_{i=0}^{\min(w, l)} \binom{w + l}{i}\, 2^{-(w + l)}\Big)
```

Nine wins and one loss give $`p = 2 \cdot (1 + 10) / 1024 = 0.021484375`$.
The sum is computed in integers, so the value is exact.

### Wilcoxon signed-rank test

The $`m`$ days that are not ties ($`|r_d| \ge \varepsilon`$) are ranked by
$`|r_d|`$ from 1 for the smallest, equal values sharing their average rank
$`R_d`$; the statistic sums the ranks of each sign (Wilcoxon 1945):

```math
W^{+} = \sum_{r_d > 0} R_d, \qquad
W^{-} = \sum_{r_d < 0} R_d, \qquad
W^{+} + W^{-} = \frac{m(m+1)}{2}
```

For $`m \le 25`$ with distinct ranks the p-value is exact. Under the
hypothesis every sign pattern of the ranks is equally likely, and the number
$`N_m(s)`$ of patterns with $`W^{+} = s`$ is the number of subsets of
$`\{1, \dots, m\}`$ that sum to $`s`$, counted by adding one rank at a time:

```math
N_k(s) = N_{k-1}(s) + N_{k-1}(s - k), \qquad N_0(s) = [s = 0]
```

```math
p = \min\Big(1,\ 2^{1-m} \sum_{s \le \min(W^{+},\, W^{-})} N_m(s)\Big)
```

Above 25 days, or when some $`|r_d|`$ are equal (the exact count assumes
distinct ranks), the normal approximation is used, with a correction for each
group of $`t_g`$ equal ranks and half a rank of continuity correction:

```math
\mu = \frac{m(m+1)}{4}, \qquad
\sigma^2 = \frac{m(m+1)(2m+1)}{24} - \sum_g \frac{t_g^3 - t_g}{48}
```

```math
z = \frac{\max\big(0,\ |W^{+} - \mu| - \tfrac{1}{2}\big)}{\sigma}, \qquad
p = 2\big(1 - \Phi(z)\big)
```

The result says which of the two was used (`WilcoxonResult.method` and
`tied_ranks`), and the report marks an approximate p-value. At 25 days the
two agree within a few thousandths.

### Why two tests

The sign test assumes only that days are independent. It reads the direction
of each day and nothing else, so one extreme day cannot sway it, and it also
throws information away: nine small wins and one large loss count as nine to
one. Wilcoxon's test also reads the sizes, through their ranks, which makes
it stronger; it assumes that under the hypothesis the differences are
symmetric about zero. Demšar (2006) recommends it for comparing two methods
over many data sets, ahead of the paired
$`t`$ test, which needs normal and commensurable differences, and of the
sign test. When the two tests disagree, the report says that more days are
needed. The seed study of the search uses the same Wilcoxon test
([benchmarks/seed-study.md](benchmarks/seed-study.md)).

The functions are public (`sign_test`, `wilcoxon_signed_rank`,
`bootstrap_mean_ci`, `paired_statistics`), so each number can be checked by
hand. The tests check the exact Wilcoxon p-value against an enumeration of
all $`2^m`$ sign patterns, and the approximation against the exact value at
25 days.

## How to read the report

`to_markdown(cmp, lang="ru")` writes the report in Russian, with decimal
commas; `lang="en"` in English. `to_dict(cmp)` gives the same for JSON, with
the values and the difference of every day, so that each statistic can be
recomputed.

1. Runs: one row per day and method, with the verified flag, served orders,
   mandatory orders left out, cost, distance, vehicles, empty kilometres,
   seconds, and a note: how the plan was made, the codes of the rules it
   breaks, or why there is no plan.
2. Paired comparison: one row per method and metric, with $`n`$,
   wins / ties / losses, the mean and median difference in percent (negative:
   the method is better), the 95% interval of the mean and the p-values of
   both tests. Below the table, the days left out of each method's
   statistics, with the reason.
3. Reading: one line per row, computed from its numbers, for example

   > ALNS is cheaper than OR-Tools on 9 of 10 days, by 2.2% on average
   > (95% CI 1.5–2.7%), p = 0.021 by the sign test, p = 0.004 by the Wilcoxon
   > signed-rank test. Both tests reject equal performance at the 5% level.

   On fewer than six days that are not ties the sign test cannot reach
   $`p < 0.05`$, nor can the exact Wilcoxon test, and the line says so
   instead of a conclusion.

Read the excluded days first. A method that fails on the hard days is
excluded there and looks better on the days that remain; a client's plan
that breaks a rule is not cheaper on that day, since it cannot be driven as
written. Then the interval: $`[-2.72, -1.47]`$ says that on days like these
the mean saving is likely between 1.5 and 2.7 percent. The p-values then
say how often a result at least this lopsided would occur if the methods
were equally good.

## From the command line

```bash
# the client's plans: one plan JSON per day in pilot/client/, named after the day file
mobiroute vrp-compare --day pilot/days --methods alns,ortools \
  --plans client=pilot/client --reference client --time-limit 30 --out-dir out-compare
```

`--day` takes a day file (this engine's JSON, a literature file or a
`.geo.json` with offline matrices) or a directory of them, and repeats.
`--plans LABEL=DIR` adds the plans of another system: `DIR/<day>.json` in
the shape of `solution.json`, found by the day file's name or the day's
name; a day without a plan is listed as `NO_PLAN`. `--methods ""` compares
outside plans only. Each run is printed as it ends; the report goes to
`out-compare/compare.md` (in the language of `--lang`, Russian by default)
and every number to `compare.json`. A refused input exits with status 2 and
its code (`COMPARE_UNKNOWN_METHOD:…`, `COMPARE_PLANS_SPEC_INVALID:…`).

A day exported from spreadsheets goes through `mobiroute vrp-import` first
([tables](tables.md)).

## From Python

```python
import json
from pathlib import Path

from mobiroute.vrp.compare import compare, to_dict, to_markdown
from mobiroute.vrp.io import load_benchmark
from mobiroute.vrp.solution import Solution

days, client = [], {}
for name in ("monday", "tuesday", "wednesday"):  # one JSON instance and one plan per day
    inst, _sha256 = load_benchmark(f"pilot/{name}.json")
    days.append(inst)
    text = Path(f"pilot/{name}-plan.json").read_text(encoding="utf-8")
    client[inst.name] = Solution.from_json(text, inst)

cmp = compare(
    days, ["alns", "ortools"], external={"client": client}, reference="client", time_limit=30
)
print(to_markdown(cmp, lang="en"))
Path("compare.json").write_text(json.dumps(to_dict(cmp), indent=2), encoding="utf-8")
```

`progress=print` prints every run as it is done. A comparison takes about
the time limit times the number of days times the number of methods.

## Limits

* The days must be comparable. Every plan of a day must be a plan for the
  orders, fleet and rules the instance describes. If the client planned
  orders that are not in the instance, or another fleet, the verifier flags
  the plan (an unknown order, too many vehicles), or the plan does other work
  and the comparison means nothing. Build the instance from the same export
  as the client's plan.
* Equal conditions. The methods share a time limit per day, but a run of
  ALNS or OR-Tools on a time limit depends on the machine and its load (the
  exact method here runs on CP-SAT's deterministic time). The report writes
  the conditions next to the numbers, as Barr et al. (1995) ask of every
  experiment with heuristics.
* A p-value on five days says little. With $`m`$ days that are not ties, the
  smallest two-sided p-value of the sign test, and of the exact Wilcoxon
  test, is $`2^{1-m}`$: 0.0625 on five days, 0.03125 on six (the normal
  approximation is not to be trusted on so few days either). On few days
  the bootstrap interval is also too narrow, since five values show little
  of the spread of the next fifty.
* Several methods. Every row tests one method against the reference; over
  several rows a p-value below 0.05 by chance alone grows likely. For several
  methods judged together Demšar (2006) describes the Friedman test with
  post-hoc tests, which this module does not run.
* Cost and distance are correlated: two rows of one method are not two
  independent confirmations.
* Optional orders. `cost` is the money of the routes; the refusal prices of
  optional orders are not in it. Plans that refuse different optional orders
  do different work: read the served orders before the cost.
* Independent days. Consecutive days of one depot share customers and
  habits; both tests treat the days as independent observations.

## References

* Barr, R.S., Golden, B.L., Kelly, J.P., Resende, M.G.C., Stewart, W.R. (1995). Designing and reporting on computational experiments with heuristic methods. *Journal of Heuristics* 1(1):9–32.
* Demšar, J. (2006). Statistical comparisons of classifiers over multiple data sets. *Journal of Machine Learning Research* 7:1–30.
* Efron, B., Tibshirani, R.J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall.
* Wilcoxon, F. (1945). Individual comparisons by ranking methods. *Biometrics Bulletin* 1(6):80–83.
