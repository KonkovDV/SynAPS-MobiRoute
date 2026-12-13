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
| plant-11-140 | 15 min ahead, insertion + ALNS | 135 | 586.9 (-4.0%) | 206.1 (-1.9%) | 59533 | yes |
| plant-11-140 | 30 min ahead, insertion + ALNS | 133 | 548.8 (-10.2%) | 183.9 (-12.5%) | 56412 | yes |
| plant-11-140 | 60 min ahead, insertion + ALNS | 135 | 510.9 (-16.4%) | 148.6 (-29.2%) | 54330 | yes |
| plant-11-140 | 120 min ahead, insertion + ALNS | 129 | 489.6 (-19.9%) | 157.6 (-25.0%) | 51993 | yes |
| plant-11-140 | in the morning, shift plan (ALNS) | 138 | 444.6 (-27.3%) | 95.4 (-54.6%) | 50514 | yes |
| plant-5-140 | when ready, insertion (baseline) | 120 of 135 | 645.7 | 228.6 | 58974 | yes |
| plant-5-140 | when ready, insertion + ALNS | 120 | 639.7 (-0.9%) | 205.6 (-10.1%) | 58888 | yes |
| plant-5-140 | 15 min ahead, insertion + ALNS | 121 | 620.4 (-3.9%) | 198.6 (-13.1%) | 58341 | yes |
| plant-5-140 | 30 min ahead, insertion + ALNS | 125 | 601.4 (-6.9%) | 160.2 (-29.9%) | 58111 | yes |
| plant-5-140 | 60 min ahead, insertion + ALNS | 121 | 566.1 (-12.3%) | 152.2 (-33.4%) | 55183 | yes |
| plant-5-140 | 120 min ahead, insertion + ALNS | 116 | 520.9 (-19.3%) | 155.3 (-32.1%) | 52908 | yes |
| plant-5-140 | in the morning, shift plan (ALNS) | 131 | 486.8 (-24.6%) | 123.4 (-46.0%) | 52718 | yes |
| plant-9-140 | when ready, insertion (baseline) | 124 of 137 | 614.5 | 198.1 | 56646 | yes |
| plant-9-140 | when ready, insertion + ALNS | 124 | 588.3 (-4.3%) | 189.0 (-4.6%) | 55049 | yes |
| plant-9-140 | 15 min ahead, insertion + ALNS | 128 | 557.9 (-9.2%) | 147.4 (-25.6%) | 56586 | yes |
| plant-9-140 | 30 min ahead, insertion + ALNS | 124 | 517.9 (-15.7%) | 138.2 (-30.2%) | 52567 | yes |
| plant-9-140 | 60 min ahead, insertion + ALNS | 124 | 490.2 (-20.2%) | 134.1 (-32.3%) | 49803 | yes |
| plant-9-140 | 120 min ahead, insertion + ALNS | 120 | 457.4 (-25.6%) | 123.0 (-37.9%) | 48182 | yes |
| plant-9-140 | in the morning, shift plan (ALNS) | 136 | 471.4 (-23.3%) | 101.2 (-48.9%) | 50612 | yes |

## Fleet

The smallest fleet whose shift plan serves at least as many moves as the
baseline serves with all nine vehicles (fleets tried from the smallest up).

| Day | Baseline: vehicles, served, km | Smallest fleet | Served | Distance, km | Verified |
| --- | --- | --- | ---: | ---: | :---: |
| plant-11-140 | 9, 134, 611.3 | 6 (tow_tractor 2, flatbed_crane 2, covered_van 2) | 136 | 485.0 | yes |
| plant-5-140 | 9, 120, 645.7 | 6 (tow_tractor 3, flatbed_crane 2, covered_van 1) | 122 | 464.5 | yes |
| plant-9-140 | 9, 124, 614.5 | 6 (tow_tractor 3, flatbed_crane 2, covered_van 1) | 124 | 406.7 | yes |

## Reading the tables

* Moves known when the load is ready, with ALNS passes: distance -4.3% to +2.6%, empty km -10.1% to +4.6%, served +0 to +2 moves on the three days.
* Moves known 15 min ahead, with ALNS passes: distance -9.2% to -3.9%, empty km -25.6% to -1.9%, served +1 to +4 moves on the three days.
* Moves known 30 min ahead, with ALNS passes: distance -15.7% to -6.9%, empty km -30.2% to -12.5%, served -1 to +5 moves on the three days.
* Moves known 60 min ahead, with ALNS passes: distance -20.2% to -12.3%, empty km -33.4% to -29.2%, served +0 to +1 moves on the three days.
* Moves known 120 min ahead, with ALNS passes: distance -25.6% to -19.3%, empty km -37.9% to -25.0%, served -5 to -4 moves on the three days.
* Every move known in the morning: distance -27.3% to -23.3%, empty km -54.6% to -46.0%, served +4 to +12 moves.
* The shift plan serves as many moves as the baseline with fewer vehicles: 6 on plant-11-140, 6 on plant-5-140, 6 on plant-9-140, against nine.

Synthetic days: they show how much the moment of knowing is worth to the planner;
an operator's own share comes from its own requests, through a pilot.
