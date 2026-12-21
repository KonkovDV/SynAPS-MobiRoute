# Warm start: CP-SAT from the ALNS plan

20 random instances of the full model with 14 orders (the generator of the exact-vs-ALNS study), two or three vehicle types, ride limits on 40% of pairs, every order optional at a price of 1000. ALNS runs 2000 iterations: once with seed 1, and four times with seeds 1-4, the best plan kept, as the exact mode starts. CP-SAT runs twice with `deterministic=True`, eight workers and a 20 s limit (10 s of deterministic time): cold, and with the best of the four plans as a hint. *Best known* is the lowest verified objective of all these and of 12 longer ALNS runs (10000 iterations, seeds 5-16); objectives include the price of refused orders.

* CP-SAT proves the optimum: cold 1 / 20, warm 1 / 20
* one ALNS run at the best known value: 17 / 20; mean gap 0.16%, worst 2.17%
* the best of four ALNS runs: 17 / 20; mean gap 0.14%, worst 1.84%
* warm CP-SAT at the best known value: 17 / 20, never worse than its start: True
* cold CP-SAT worse than the best of four (or no plan): 12 / 20
* both runs, cheaper verified plan kept (what `vrp-solve --solver exact` does): at the best known value 17 / 20
* mean time: cold 6.86 s, warm 8.72 s; every run ended by the deterministic stop or a proof: True

| Seed | Types | Best known | ALNS | Best of four | Cold CP-SAT | Status | Warm CP-SAT | Status | Left out | Warm time |
| ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- | ---: | ---: |
| 2000 | 2 | 2236.93 | 2285.51 | 2278.11 | 2950.29 | FEASIBLE | 2278.11 | FEASIBLE | 0 | 10.26 s |
| 2001 | 3 | 3968.40 | 3979.82 | 3979.82 | 3979.82 | FEASIBLE | 3979.82 | FEASIBLE | 3 | 8.90 s |
| 2002 | 2 | 3220.60 | 3220.60 | 3220.60 | 4082.40 | FEASIBLE | 3220.60 | FEASIBLE | 2 | 7.35 s |
| 2003 | 3 | 2974.28 | 2974.28 | 2974.28 | 2975.87 | FEASIBLE | 2974.28 | FEASIBLE | 1 | 10.59 s |
| 2004 | 2 | 5353.99 | 5353.99 | 5353.99 | 5353.99 | FEASIBLE | 5353.99 | FEASIBLE | 4 | 6.98 s |
| 2005 | 3 | 1177.73 | 1177.73 | 1177.73 | 1869.84 | FEASIBLE | 1177.73 | FEASIBLE | 0 | 13.75 s |
| 2006 | 2 | 5776.22 | 5776.22 | 5776.22 | 5776.22 | FEASIBLE | 5776.22 | FEASIBLE | 5 | 7.16 s |
| 2007 | 3 | 2477.32 | 2477.32 | 2477.32 | 2477.32 | FEASIBLE | 2477.32 | FEASIBLE | 1 | 9.33 s |
| 2008 | 2 | 5231.68 | 5231.68 | 5231.68 | 5231.68 | FEASIBLE | 5231.68 | FEASIBLE | 4 | 11.22 s |
| 2009 | 3 | 3122.95 | 3122.95 | 3122.95 | 3180.11 | FEASIBLE | 3122.95 | FEASIBLE | 1 | 9.61 s |
| 2010 | 2 | 2087.52 | 2087.52 | 2087.52 | 2930.22 | FEASIBLE | 2087.52 | FEASIBLE | 1 | 7.96 s |
| 2011 | 3 | 1513.07 | 1513.07 | 1513.07 | 1642.55 | FEASIBLE | 1513.07 | FEASIBLE | 0 | 10.96 s |
| 2012 | 2 | 7499.87 | 7499.87 | 7499.87 | 7499.87 | OPTIMAL | 7499.87 | OPTIMAL | 7 | 3.08 s |
| 2013 | 3 | 2841.50 | 2863.13 | 2863.05 | 3757.97 | FEASIBLE | 2863.05 | FEASIBLE | 1 | 10.53 s |
| 2014 | 2 | 4493.93 | 4493.93 | 4493.93 | 4493.93 | FEASIBLE | 4493.93 | FEASIBLE | 3 | 6.19 s |
| 2015 | 3 | 2470.42 | 2470.42 | 2470.42 | 2470.82 | FEASIBLE | 2470.42 | FEASIBLE | 1 | 8.48 s |
| 2016 | 2 | 6928.89 | 6928.89 | 6928.89 | 6928.89 | FEASIBLE | 6928.89 | FEASIBLE | 6 | 5.71 s |
| 2017 | 3 | 5156.62 | 5156.62 | 5156.62 | 5162.25 | FEASIBLE | 5156.62 | FEASIBLE | 4 | 8.41 s |
| 2018 | 2 | 4155.35 | 4155.35 | 4155.35 | 4199.33 | FEASIBLE | 4155.35 | FEASIBLE | 3 | 7.95 s |
| 2019 | 3 | 1670.99 | 1670.99 | 1670.99 | 1856.23 | FEASIBLE | 1670.99 | FEASIBLE | 0 | 9.93 s |

Seeds where one ALNS run stops short of the best known plan: 2000, 2001, 2013, by 2.17% at most. Until 0.7 it also stopped 16% short on seed 2004: the better plan serves one more order, and getting there takes two changes at once, the new pair into a route and a stop already on it moved. One destroy-and-repair step makes one of them; the exact re-sequencing of short routes (`vrp.reseat`) makes both, and ALNS now ends at the value CP-SAT proves with a longer budget.

The hint has a price: started from the ALNS plan, CP-SAT can stay near it. Seeds where the cold run ends lower: none. `mobiroute vrp-solve --solver exact` therefore runs both, each on half of `--time-limit`, skips the cold run when the warm one proves the optimum, and keeps the cheapest verified plan, ALNS's included.

Reproducibility costs proofs. With the batch size of the interleaved search left to OR-Tools 9.15, the 0.6.1 run of this study got 5 optimality proofs, but 2 of 8 identical runs of one instance returned another plan; with the batch size fixed (as `solve_exact` does) every run repeats, and 1 of 20 cold and 1 of 20 warm runs end with a proof in the budget. A longer one proves more: with 60 s, seed 2004 is proven optimal (the slow test in `tests/test_vrp_engine.py`).

Reproduce: `python benchmark/warm_start_study.py`.
