# Operating rules: driver rests and multi-trip vehicles

ALNS, 3000 iterations, seed 1, Rust kernel; every plan re-checked by the verifier. Synthetic days.

## Rests: 4.5 h of driving, then 45 minutes

City freight days, 120 orders, eight vehicle classes, 10-hour shifts. *Plain*: the plan made without the rule, then checked under it. *With rule*: the plan made with it.

| Day | Plain cost | Routes > 4.5 h driving | Routes with no room for a rest | Minutes short | With rule: cost | Rests taken | Cost of compliance | Verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| cargo-day-1-120 | 173056 | 8 | 4 | 111.5 | 175992 | 12 | +1.70% | yes |
| cargo-day-2-120 | 164398 | 8 | 2 | 55.9 | 170835 | 12 | +3.92% | yes |
| cargo-day-3-120 | 165544 | 13 | 9 | 250.5 | 177187 | 15 | +7.03% | yes |
| cargo-day-4-120 | 190965 | 11 | 6 | 151.0 | 195910 | 11 | +2.59% | yes |
| cargo-day-5-120 | 180381 | 12 | 7 | 175.1 | 188617 | 12 | +4.57% | yes |

A route that drives more than 4.5 hours is not wrong by itself: the driver can rest while waiting for a window. The verifier looks for such a place in every gap between two services; *no room* means none exists, and the certificate names the conflict.

## Trips: reload at the DC between waves

60 stores, half with a 07:00-10:00 slot and half with 13:00-16:00, 1-4 pallets each; own fleet 6 vans and 3 trucks, up to 8 hired vans and 4 hired trucks; reload 30 min; rest rule on.

| Day | Trips allowed | Served | Vehicles | Hired | Reloads | Cost | Verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| dc-day-1 | 1 | 55/60 | 21 | 12 | 0 | 86282 | yes |
| dc-day-1 | 2 | 60/60 | 13 | 4 | 9 | 69649 | yes |
| dc-day-1 | 3 | 60/60 | 11 | 2 | 15 | 62448 | yes |
| dc-day-2 | 1 | 55/60 | 21 | 12 | 0 | 87748 | yes |
| dc-day-2 | 2 | 60/60 | 13 | 4 | 9 | 69937 | yes |
| dc-day-2 | 3 | 60/60 | 11 | 2 | 15 | 64199 | yes |
| dc-day-3 | 1 | 53/60 | 21 | 12 | 0 | 85018 | yes |
| dc-day-3 | 2 | 60/60 | 14 | 5 | 9 | 72818 | yes |
| dc-day-3 | 3 | 60/60 | 11 | 2 | 16 | 64416 | yes |
| dc-day-4 | 1 | 55/60 | 20 | 11 | 0 | 84828 | yes |
| dc-day-4 | 2 | 60/60 | 13 | 4 | 9 | 68689 | yes |
| dc-day-4 | 3 | 60/60 | 11 | 2 | 16 | 63434 | yes |
| dc-day-5 | 1 | 52/60 | 21 | 12 | 0 | 86795 | yes |
| dc-day-5 | 2 | 60/60 | 15 | 6 | 9 | 82847 | yes |
| dc-day-5 | 3 | 60/60 | 12 | 3 | 15 | 73869 | yes |

With one trip per vehicle the day cannot be covered even with every hired vehicle; a second trip per own vehicle covers it. Cost is money only (fees and running cost), so a plan that leaves stores out looks cheaper than it is.

## Rush hours: speeds by time of day

The freight days with 55% of free-flow speed 07:30-10:00 and 60% 17:00-19:30 (Ichoua-Gendreau-Potvin model, FIFO). *Free-flow plan*: made on static times, then driven in traffic as early as possible. *Aware*: made with the speed profile.

| Day | Free-flow cost | Routes failing in traffic | Stops late | Minutes late | Aware: cost | Vehicles (free-flow / aware) | Cost of traffic | Verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| cargo-day-1-120 | 173056 | 9 | 8 | 130.7 | 179040 | 19 / 19 | +3.46% | yes |
| cargo-day-2-120 | 164398 | 11 | 9 | 108.4 | 172068 | 18 / 18 | +4.67% | yes |
| cargo-day-3-120 | 165544 | 12 | 14 | 254.9 | 187615 | 16 / 19 | +13.33% | yes |
| cargo-day-4-120 | 190965 | 9 | 10 | 186.4 | 197714 | 18 / 19 | +3.53% | yes |
| cargo-day-5-120 | 180381 | 13 | 15 | 342.0 | 203522 | 18 / 21 | +12.83% | yes |

Time costs are charged on free-flow minutes in both plans, so the cost column shows what the routing change costs, not the extra hours spent in traffic. The time-aware search runs on the Rust kernel and returns the same plan as the Python reference.
