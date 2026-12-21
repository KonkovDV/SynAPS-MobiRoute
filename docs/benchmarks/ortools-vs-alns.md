# OR-Tools Routing vs ALNS at equal time

Both solvers get 10 s of wall clock per instance on one core (Linux x86_64, Python 3.13.18). OR-Tools: PARALLEL_CHEAPEST_INSERTION + GUIDED_LOCAL_SEARCH, integer time grid of 0.01 min rounded up, every order in a disjunction so a plan always comes back. ALNS: seed 1. Both plans are re-timed and re-priced by the independent verifier.

| Instance | Orders | Solver | Served | Vehicles | Distance | Cost | Gap to ref. | Verified |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | :---: |
| C101 | 100 | OR-Tools PCI+GLS | 100 | 10 | 828.94 | 828.94 | 0.00% | yes |
| C101 | 100 | ALNS (this repo) | 100 | 10 | 828.94 | 828.94 | 0.00% | yes |
| R101 | 100 | OR-Tools PCI+GLS | 100 | 19 | 1653.53 | 1653.53 | 0.17% | yes |
| R101 | 100 | ALNS (this repo) | 100 | 19 | 1651.10 | 1651.10 | 0.02% | yes |
| RC101 | 100 | OR-Tools PCI+GLS | 100 | 16 | 1669.37 | 1669.37 | — | yes |
| RC101 | 100 | ALNS (this repo) | 100 | 14 | 1704.55 | 1704.55 | 0.45% | yes |
| C201 | 100 | OR-Tools PCI+GLS | 100 | 3 | 591.56 | 591.56 | 0.00% | yes |
| C201 | 100 | ALNS (this repo) | 100 | 3 | 591.56 | 591.56 | 0.00% | yes |
| R201 | 100 | OR-Tools PCI+GLS | 100 | 4 | 1283.08 | 1283.08 | 2.45% | yes |
| R201 | 100 | ALNS (this repo) | 100 | 4 | 1256.08 | 1256.08 | 0.30% | yes |
| RC201 | 100 | OR-Tools PCI+GLS | 100 | 4 | 1482.45 | 1482.45 | 5.37% | yes |
| RC201 | 100 | ALNS (this repo) | 100 | 4 | 1430.26 | 1430.26 | 1.66% | yes |
| LC101 | 53 | OR-Tools PCI+GLS | 53 | 10 | 828.94 | 828.94 | 0.00% | yes |
| LC101 | 53 | ALNS (this repo) | 53 | 10 | 828.94 | 828.94 | 0.00% | yes |
| bar-n100-1 | 50 | OR-Tools PCI+GLS | 50 | 6 | 774.00 | 774.00 | 5.74% | yes |
| bar-n100-1 | 50 | ALNS (this repo) | 50 | 6 | 739.00 | 739.00 | 0.96% | yes |
| ber-n100-1 | 50 | OR-Tools PCI+GLS | 50 | 14 | 1880.00 | 1880.00 | — | yes |
| ber-n100-1 | 50 | ALNS (this repo) | 50 | 13 | 1932.00 | 1932.00 | 4.21% | yes |
| nyc-n100-1 | 50 | OR-Tools PCI+GLS | 50 | 7 | 641.00 | 641.00 | — | yes |
| nyc-n100-1 | 50 | ALNS (this repo) | 50 | 6 | 638.00 | 638.00 | 0.63% | yes |
| poa-n100-1 | 50 | OR-Tools PCI+GLS | 50 | 14 | 1721.00 | 1721.00 | — | yes |
| poa-n100-1 | 50 | ALNS (this repo) | 50 | 12 | 1620.00 | 1620.00 | 2.40% | yes |
| a2-16 | 16 | OR-Tools PCI+GLS | 16 | 2 | 294.25 | 294.25 | 0.00% | yes |
| a2-16 | 16 | ALNS (this repo) | 16 | 2 | 294.25 | 294.25 | 0.00% | yes |
| a4-24 | 24 | OR-Tools PCI+GLS | 24 | 4 | 375.02 | 375.02 | 0.00% | yes |
| a4-24 | 24 | ALNS (this repo) | 24 | 4 | 375.02 | 375.02 | 0.00% | yes |
| b4-32 | 32 | OR-Tools PCI+GLS | 32 | 4 | 494.82 | 494.82 | 0.00% | yes |
| b4-32 | 32 | ALNS (this repo) | 32 | 4 | 494.82 | 494.82 | 0.00% | yes |
| a6-48 | 48 | OR-Tools PCI+GLS | 48 | 5 | 624.41 | 624.41 | 3.36% | yes |
| a6-48 | 48 | ALNS (this repo) | 48 | 6 | 606.27 | 606.27 | 0.36% | yes |
| cargo-day-7-60 | 60 | OR-Tools PCI+GLS | 60 | 11 | 1669.58 | 106864.42 | — | yes |
| cargo-day-7-60 | 60 | ALNS (this repo) | 60 | 10 | 1534.50 | 90950.08 | — | yes |
| cargo-day-11-120 | 120 | OR-Tools PCI+GLS | 120 | 18 | 2556.05 | 182353.38 | — | yes |
| cargo-day-11-120 | 120 | ALNS (this repo) | 120 | 17 | 2218.49 | 156722.77 | — | yes |
| plant-5-140 | 140 | OR-Tools PCI+GLS | 130 | 9 | 577.89 | 57159.13 | — | yes |
| plant-5-140 | 140 | ALNS (this repo) | 131 | 9 | 500.13 | 53343.66 | — | yes |

Gap to reference is shown only for verified plans that serve every order, at the
reference vehicle count where the reference ranks vehicles first. Cargo and plant
days are synthetic and have no published reference; compare their cost columns.
