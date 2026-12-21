# Knowing moves earlier: a synthetic plant shift

The same 140 pallet moves, windows and nine vehicles (five tow tractors, two
flatbeds with a crane, two covered vans); only the moment a move becomes known
changes. Baseline: every move is answered by insertion when its load is ready.
*Lead L*: a workshop announces the move L minutes earlier; the dispatcher answers
at once and an ALNS pass re-plans the undriven part every 30 minutes. *Shift plan*:
every move is known in the morning and ALNS plans the shift. Differences are
against the baseline of the same day.

| Day | How moves become known | Served | Distance, km | Empty, km | Cost | Verified |
| --- | --- | ---: | ---: | ---: | ---: | :---: |
| plant-11-140 | when ready, insertion (baseline) | 134 of 138 | 611.3 | 210.0 | 59232 | yes |
| plant-11-140 | when ready, insertion + ALNS | 136 | 627.4 (+2.6%) | 219.6 (+4.6%) | 60818 | yes |
| plant-11-140 | 15 min ahead, insertion + ALNS | 135 | 570.9 (-6.6%) | 194.7 (-7.3%) | 59000 | yes |
| plant-11-140 | 30 min ahead, insertion + ALNS | 134 | 554.8 (-9.2%) | 187.3 (-10.8%) | 56734 | yes |
| plant-11-140 | 60 min ahead, insertion + ALNS | 133 | 504.8 (-17.4%) | 143.2 (-31.8%) | 54454 | yes |
| plant-11-140 | 120 min ahead, insertion + ALNS | 137 | 520.4 (-14.9%) | 169.3 (-19.4%) | 54317 | yes |
| plant-11-140 | in the morning, shift plan (ALNS) | 138 | 425.2 (-30.5%) | 101.8 (-51.5%) | 49534 | yes |
| plant-5-140 | when ready, insertion (baseline) | 120 of 135 | 645.7 | 228.6 | 58974 | yes |
| plant-5-140 | when ready, insertion + ALNS | 119 | 636.3 (-1.5%) | 209.8 (-8.2%) | 59170 | yes |
| plant-5-140 | 15 min ahead, insertion + ALNS | 123 | 634.2 (-1.8%) | 205.8 (-10.0%) | 59206 | yes |
| plant-5-140 | 30 min ahead, insertion + ALNS | 125 | 620.3 (-3.9%) | 180.1 (-21.2%) | 58633 | yes |
| plant-5-140 | 60 min ahead, insertion + ALNS | 119 | 535.5 (-17.1%) | 159.0 (-30.4%) | 53597 | yes |
| plant-5-140 | 120 min ahead, insertion + ALNS | 118 | 503.1 (-22.1%) | 152.9 (-33.1%) | 51967 | yes |
| plant-5-140 | in the morning, shift plan (ALNS) | 131 | 487.6 (-24.5%) | 112.7 (-50.7%) | 52545 | yes |
| plant-9-140 | when ready, insertion (baseline) | 124 of 137 | 614.5 | 198.1 | 56646 | yes |
| plant-9-140 | when ready, insertion + ALNS | 125 | 580.1 (-5.6%) | 181.9 (-8.2%) | 54752 | yes |
| plant-9-140 | 15 min ahead, insertion + ALNS | 128 | 562.8 (-8.4%) | 147.8 (-25.4%) | 56757 | yes |
| plant-9-140 | 30 min ahead, insertion + ALNS | 124 | 533.0 (-13.3%) | 151.6 (-23.5%) | 53631 | yes |
| plant-9-140 | 60 min ahead, insertion + ALNS | 127 | 504.6 (-17.9%) | 134.4 (-32.2%) | 51419 | yes |
| plant-9-140 | 120 min ahead, insertion + ALNS | 125 | 450.3 (-26.7%) | 112.0 (-43.5%) | 48536 | yes |
| plant-9-140 | in the morning, shift plan (ALNS) | 136 | 472.9 (-23.0%) | 107.7 (-45.6%) | 51354 | yes |

## Fleet

The smallest fleet whose shift plan serves at least as many moves as the
baseline serves with all nine vehicles (fleets tried from the smallest up).

| Day | Baseline: vehicles, served, km | Smallest fleet | Served | Distance, km | Verified |
| --- | --- | --- | ---: | ---: | :---: |
| plant-11-140 | 9, 134, 611.3 | 6 (tow_tractor 2, flatbed_crane 2, covered_van 2) | 135 | 474.7 | yes |
| plant-5-140 | 9, 120, 645.7 | 6 (tow_tractor 3, flatbed_crane 2, covered_van 1) | 121 | 459.7 | yes |
| plant-9-140 | 9, 124, 614.5 | 6 (tow_tractor 3, flatbed_crane 2, covered_van 1) | 124 | 432.8 | yes |

## Reading the tables

* Moves known when the load is ready, with ALNS passes: distance -5.6% to +2.6%, empty km -8.2% to +4.6%, served -1 to +2 moves on the three days.
* Moves known 15 min ahead, with ALNS passes: distance -8.4% to -1.8%, empty km -25.4% to -7.3%, served +1 to +4 moves on the three days.
* Moves known 30 min ahead, with ALNS passes: distance -13.3% to -3.9%, empty km -23.5% to -10.8%, served +0 to +5 moves on the three days.
* Moves known 60 min ahead, with ALNS passes: distance -17.9% to -17.1%, empty km -32.2% to -30.4%, served -1 to +3 moves on the three days.
* Moves known 120 min ahead, with ALNS passes: distance -26.7% to -14.9%, empty km -43.5% to -19.4%, served -2 to +3 moves on the three days.
* Every move known in the morning: distance -30.5% to -23.0%, empty km -51.5% to -45.6%, served +4 to +12 moves.
* The shift plan serves as many moves as the baseline with fewer vehicles: 6 on plant-11-140, 6 on plant-5-140, 6 on plant-9-140, against nine.

Synthetic days: they show how much the moment of knowing is worth to the planner;
an operator's own share comes from its own requests, through a pilot.
