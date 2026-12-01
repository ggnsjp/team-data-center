# Theme 1: waste-heat network design

The complete formulation, with every coefficient and worked numbers, is in [heat-model.md](heat-model.md).

The model decides which heat users to connect to which data center, along which streets and with which pipes. It maximizes the value of the heat delivered minus the annualized pipe cost.

## Prototype formulation (v1)

**Sets.** Node $0$ is the data center. $U$ is the set of users. The candidate street links $E$ are each node's 3 nearest neighbours by road distance plus direct links from the data center, all within 8 km. The arcs $A$ are both directions of each link. The months are $T = \lbrace 1,\dots,12\rbrace$.

**Data.**
- $\ell_e$: road length of link $e$
- $p$: pipe cost per metre
- $\mathrm{CRF}$: capital recovery factor (3 %, 30 years)
- $D_{ut}$: demand of user $u$ in month $t$
- $W_t$: recoverable waste heat in month $t$
- $\mathrm{COP}$: coefficient of performance of the heat pump
- $v$: value per MWh delivered, equal to the avoided kerosene cost minus the heat-pump electricity cost

**Variables.**
- $y_e \in \lbrace 0,1\rbrace$: build link $e$
- $x_u \in \lbrace 0,1\rbrace$: connect user $u$
- $g_{ua} \in [0,1]$: flow of user $u$'s commodity on arc $a$
- $s_{ut} \ge 0$: heat delivered to $u$ in month $t$

```math
\max \; \sum_{u \in U}\sum_{t \in T} v\, s_{ut} \;-\; \sum_{e \in E} \mathrm{CRF}\, p\, \ell_e\, y_e
```

subject to
- **flow balance** for each user's commodity: one unit leaves node 0 and reaches $u$ when $x_u = 1$;
- $g_{u,(i,j)} + g_{u,(j,i)} \le y_e$ for each user $u$ and link $e = \lbrace i,j\rbrace$ (strong linking);
- $s_{ut} \le D_{ut}\, x_u$ for each user and month;
- $\sum_{u} (1 - 1/\mathrm{COP})\, s_{ut} \le W_t$ for each month (waste heat available).

This is a prize-collecting Steiner tree with monthly capacities, written in multi-commodity form, and solved with HiGHS.

**Baseline.** Score each user alone, with its own pipe from the data center, and take the best five ("top-5 pairs"). On the prototype data, the network gave 2.1 to 3.4 times the annual net benefit of the top-5 pairs across the price and pipe-cost cases tried.

## Version 2 (`dcopt.heat.network`)

**Sets.**
- $D$: data centers — Ishikari RE DC No. 1, Sakura, KCCS ZED, and NTT-ME (planned).
- $U$: users.
- $E$: candidate links. Each user links to its nearest data center, data centers link to each other, and each node links to its nearest neighbours.
- $K$: pipe sizes DN50, 80, 100, 150, 200, 250.
- $T$: months.
- $\Omega$: scenarios, with probabilities $p_\omega$.

**First stage.**
- $y_{ek} \in \lbrace 0,1\rbrace$: build link $e$ with size $k$.
- $x_u \in \lbrace 0,1\rbrace$: connect user $u$.
- $z_{ud} \in \lbrace 0,1\rbrace$: user $u$ is served by data center $d$.
- $g_{ua} \in [0,1]$: share of $u$'s commodity on arc $a$.

**Second stage.** $s_{udt\omega} \ge 0$ is the heat delivered from $d$ to $u$ in month $t$ under scenario $\omega$.

**Net benefit per scenario.**
```math
\mathrm{net}_\omega = \sum v_{u\omega}\, s_{udt\omega} - \mathrm{CRF} \sum c_k \ell_e y_{ek} - \mathrm{CRF}_{hp} \sum h_u x_u
```

**Objectives.**
- Expected: $\max \sum_\omega p_\omega\, \mathrm{net}_\omega$.
- Worst case: $\max \eta$ subject to $\eta \le \mathrm{net}_\omega$ for every $\omega$.
- Minimum of the maximum regret: $\min \rho$ subject to $\rho \ge \mathrm{OPT}_\omega - \mathrm{net}_\omega$ for every $\omega$.

**Constraints.**
- Flow of $g_u$: out minus in equals $z_{ud}$ at data center $d$, $-x_u$ at the user, and $0$ elsewhere.
- One data center per user: $\sum_d z_{ud} = x_u$.
- Link by size: $g_{u,(i,j)} + g_{u,(j,i)} \le \sum_{k:\,\mathrm{cap}_k \ge q_u} y_{ek}$.
- At most one size per link: $\sum_k y_{ek} \le 1$.
- Pipe capacity: $\sum_u q_u (g_{u,(i,j)} + g_{u,(j,i)}) \le \sum_k \mathrm{cap}_k\, y_{ek}$.
- Delivery only to the assigned data center: $s_{udt\omega} \le \mathrm{cap}_{ut}\, z_{ud}$.
- Waste heat per data center: $\sum_u r_u\, s_{udt\omega} \le W_{dt\omega}$.

**Temperature modes.**
- *Ambient:* a loop at about 30 °C with ΔT 10 K and 2 % heat loss.
  - Each user has its own heat pump, with COP = 0.5 × Carnot from 25 °C, capped at 8.
  - Users that need 27 °C or less take the heat directly.
- *Central:* the network runs at 60 °C, with ΔT 30 K, COP 4.76 and 8 % heat loss.
- What the two modes mean for the quality of the heat (exergy), with the published plan worked through: [../exergy.md](../exergy.md).

**Robust version.**
- Uncertainty set: at most $\Gamma$ data centers run at the low end of their IT-load range.
- Solved by column-and-constraint generation:
  - the master problem is the worst-case model over the corners found so far;
  - the subproblem evaluates every corner, one LP each.
- The kerosene price stays outside the budget; its effect is shown through regret.

**Solving.**
- HiGHS is the default; Gurobi is optional (`DCOPT_SOLVER=gurobi`).
- Pipe sizing weakens the LP bound, so the full MILP does not close in 60 s.
- The default method is an LP-guided kernel search: solve the LP relaxation, then solve the MILP restricted to the links the LP uses plus each data center's own plan.
- Every plan is then re-evaluated with exact recourse.
- The gaps against HiGHS bounds are 13–21 %, so **the plans are not certified optimal**. Gurobi reaches 4.7–9 % in 60 s.

**Check against v1.** Restricted to one data center, one large pipe size at 100,000 yen/m, COP 4 and no loss, version 2 reproduces version 1 exactly: 15 sites, 16.1 km, 137.5 M yen/year.

### Results so far (50 candidate sites, heat-pump investment included)

Four scenarios with equal weights: IT load low or high, crossed with kerosene at 115 or 156.8 yen/L. ZED's low IT load is 0.9 MW, from the city's plan. Heat pumps cost 150 M yen/MW at the users (an assumption) and 100 M yen/MW centrally (Odense data). Values are annual net benefits in million yen. The run logs are in `results/` (commit 2d3b342).

| Mode | Plan | Sites | Pipe km | Expected | Worst case | Max regret | Payback |
|---|---|---|---|---|---|---|---|
| ambient | stochastic | 13 | 7.8 | 93.8 | 55.4 | 18.4 | 10.6 y |
| ambient | worst case | 5 | 3.2 | 79.1 | 59.7 | 52.2 | 6.1 y |
| ambient | min-max regret | 13 | 7.9 | 91.5 | 51.5 | 17.9 | 10.6 y |
| central | stochastic | 15 | 8.0 | 81.5 | 34.6 | 6.7 | 10.5 y |
| central | worst case | 12 | 5.5 | 70.3 | 36.7 | 31.2 | 9.1 y |
| central | min-max regret | 17 | 8.4 | 81.1 | 32.2 | 5.1 | 10.8 y |

- **Without heat-pump investment,** the stochastic plans reach 149.5 (ambient, 19 sites) and 152.1 (central, 25 sites).
- **Value of the stochastic solution:** ambient 4.4 with the seeded candidate links and 28.7 without them (an earlier run reported 14.8, a different search draw; see the replication note under the weather years); central 0.0. **Expected value of perfect information:** ambient 8.3 with the committed recipe (10.0 reported earlier); central 3.9.
- **At today's kerosene price** (156.8 yen/L), the ambient plan connects 16 sites with 10.7 km and earns 140.3.
- **Check against v1:** v2 restricted to v1 gives 159.3, against 159.8 for v1, within the solver's 5.6 % gap (24 sites, 18.6 km).

**Each data center on its own: optimized network vs the top-5 pairs** (expected net)

| Data center | Ambient, optimized | Ambient, pairs | Central, optimized | Central, pairs |
|---|---|---|---|---|
| No. 1 | 91.3 | 65.3 | 80.6 | 40.4 |
| Sakura | 85.7 | 58.4 | 75.4 | 37.2 |
| ZED | 58.2 | 50.0 | 39.9 | 30.8 |
| NTT-ME (planned) | 3.8 | 0.8 | 0.0 | 0.0 |

**Robust sweep over Γ** (kerosene at 115 yen/L; column-and-constraint generation):
- *Ambient.* The Γ = 0 plan earns 66.0: five sites on ZED and road heating on the planned NTT-ME. Its worst case is 32.3 at Γ = 1 (ZED low) and −0.7 at Γ = 2 (ZED low and NTT-ME not built). The plan for every Γ ≥ 1 serves the same five sites from No. 1 and keeps 59.7 in every case. Its price of robustness is 9.7 %.
- *Central.* The Γ = 0 plan earns 38.0 with twelve sites on ZED, and its worst case is −1.4. The robust plan, eleven sites on No. 1, keeps 37.3 at a price of 1.8 %.

**Solver comparison** (`experiments/solver_compare`; the full expected-value MILP; cold start; 16 threads; values and bounds in million yen):

| Candidate links | Mode | Solver | Time limit | Value | Bound | Gap | Status |
|---|---|---|---|---|---|---|---|
| standard | ambient | HiGHS 1.16 | 300 s | 79.7 | 96.8 | 17.7 % | time limit |
| standard | ambient | Gurobi 14.0 | 300 s | 88.24 | 88.24 | 0 % | optimal in 70.8 s |
| standard | central | HiGHS 1.16 | 300 s | 68.3 | 92.6 | 26.3 % | time limit |
| standard | central | Gurobi 14.0 | 300 s | 82.00 | 82.00 | 0 % | optimal in 255 s |
| direct links to every data center | ambient | HiGHS 1.16 | 600 s | 66.1 | 106.7 | 38.1 % | time limit |
| direct links to every data center | ambient | Gurobi 14.0 | 600 s | 92.36 | 93.74 | 1.5 % | time limit |
| direct links to every data center | central | HiGHS 1.16 | 600 s | 60.1 | 93.9 | 36.1 % | time limit |
| direct links to every data center | central | Gurobi 14.0 | 600 s | 82.16 | 85.52 | 3.9 % | time limit |

The HiGHS kernel-search plans reach 88.08 and 81.31 on the standard links. That is within 0.18 % and 0.83 % of the proven optimum.

### Weather years: 50 years of daily JMA observations (`experiments/weather_years`)

The four published scenarios differ only on the supply side (IT load, kerosene price); demand is the same in all of them. This study adds demand-side uncertainty: 50 years (1976–2025) of daily JMA observations for Sapporo, station 47412 [12], fetched by `dcopt.heat.weather` into `data/jma/` (the CSVs ship with the repo) and turned into monthly demands with per-kind daily weights. The 30-year normals reproduced the sourced constants within 0.05 °C and 7.5 cm of annual snowfall. Weather spread: heating-degree-day index 0.913 (2023) to 1.142 (1984) and snowfall index 0.504 (1989) to 1.456 (2000) against the normals. Run: `uv run python experiments/weather_years/run.py ambient both --bound`; results in `results/weather_years/20261124-155559` (commit 5325afe). Values are annual net benefits in million yen; unmet demand is the share of the 50 candidate sites' total demand the plan does not serve (dominated by unconnected sites — the year-to-year movement is the weather signal).

**Stage A — 50 weather years, IT high, 156.8 yen/L:**

| Plan | Sites | Pipe km | Expected | Worst year | Unmet, expected → worst year |
|---|---|---|---|---|---|
| stochastic on the 50 years | 15 | 6.2 | 116.6 | 105.9 | 73.2 → 74.7 % |
| plan for the mean weather year, evaluated on the 50 years | 18 | 11.7 | 149.7 | 118.2 | 56.0 → 57.4 % |
| published 4-scenario plan, evaluated on the 50 years | 13 | 7.8 | 133.5 | 108.2 | 70.7 → 72.4 % |

**Stage B — 10 stratified years × the 4 published levels (40 scenarios):**

| Plan | Sites | Pipe km | Expected | Worst year |
|---|---|---|---|---|
| stochastic on the 40 scenarios | 10 | 5.2 | 84.8 | 49.6 |
| mean-scenario plan evaluated on the 40 | 13 | 7.8 | 83.7 | 30.1 |
| published 4-scenario plan evaluated on the 40 | 13 | 7.8 | 93.3 | 44.0 |

The published mean-scenario plan scores within 0.5 of the published stochastic plan on both sets (134.0 / 108.7 and 89.2 / 37.9).

**What the weather years say.**
- The published plan is robust to real weather. Built without any daily data, it earns 133.5 expected (108.2 in its worst year) on the 50 real years at the high kerosene price, and its unserved share grows only from 70.7 to 72.4 % from the average to the worst year.
- **A cross-set VSS is not identifiable in the current formulation.** The deliverable-capacity cap is derived from the scenario set's design peak ($\alpha$ times the worst month of the worst scenario) and is the same for every candidate build, while pipe sizes gate connectivity all-or-nothing. With demand-side spread this excludes builds the narrower set would allow: on the 50-year set the design peak is 21.5 % above the mean-year peak, 5 users climb a pipe size and 2 exceed the largest pipe (DN250) and are dropped rather than partially served. The decisive check: the LP bound of the 50-year first-stage model is 134.4, below the mean-built plan's evaluated 149.7 — that plan is provably outside the model's feasible set, so the apparent "VSS −33.1" is a formulation artifact, not a planning result. The published numbers are unaffected: their four scenarios have identical demand, so the convention never bound there.
- Within one set the comparison is legitimate: on the 40-scenario stage the LP bound (94.4) admits the mean-built plan, and the stochastic plan's edge is 1.1 with kernel gaps 11.2 / 18.7 % — directionally positive but not certified.
- **Replication inside the run:** the published RP reproduces exactly (93.8, 13 sites, 7.8 km). The published EEV 79.0 does not: the committed recipe gives **89.4** (VSS 4.4) — on this tree and on the publication commit `f83f7a3` alike (`uv run python experiments/heat_v2_compare/run.py --modes ambient --skip-rank` prints `EEV 89.4M` there; the same run's EVPI reads 8.3 against the published 10.0), and a 30 s limit returns the same 89.4. What moves the number is the candidate-link set: without the seeded per-data-center links the same EV solve evaluates to **65.1** (VSS 28.7). Both draws are recorded in `results.json` (`published_replication.eev_recipe`). The EV plan is one draw of a time-limited kernel search, and the published 79.0 sits between the no-seeds and seeded draws — a different search draw or solver environment upstream, not a different formula. The RP is robust to all of this; the EEV/VSS/EVPI triplet is not.

**Caveats.** Kernel gaps on the wide sets are 11–19 %: no plan here is certified optimal. Demands remain HDD-scaled annual estimates — daily resolution sharpens the winter shape of demand, not the underlying user data. The design-day peak (the daily data's sharpest signal) is computed (`daily_peak_mw`) but deliberately unused: using it consistently requires tying deliverable capacity to the built pipe size.

**Design direction adopted (DN as a decision, robust sizing; in progress).** Pipe sizes are already a per-edge decision in the model; what keeps plans from comparing across scenario sets is that a user's deliverable capacity comes from the sizing convention ($\alpha$ times the design peak) rather than from the pipe that was built. The redesign, two levers:

1. *Physical evaluation.* `evaluate()` derives each user's deliverable capacity from the **built pipes** — the bottleneck DN along the user's path, through the DN capacity table — instead of the plan's own $\alpha\times$design peak. A plan that under-builds then throttles in cold years (unmet demand appears in the numbers), and every plan is judged by the same physical rule no matter which scenario set built it. The published four-scenario set is unchanged: with one demand shape the bottleneck capacity equals the design cap, so every published number stays as printed.
2. *Robust sizing as an option.* A `sizing` parameter: `"published"` (default, the current convention) or `"robust"` — size for the worst *day* in the scenario set (`daily_peak_mw`), so "cover the worst year in the set you optimized for" becomes an explicit, inspectable choice. Out-of-sample years beyond the set throttle honestly under lever 1 instead of being silently served or silently excluded.

**What the results say.**
- Small or planned data centers are where uncertainty bites. A robust plan moves users to the large, operating center at a small price.
- Planning for the average scenario costs 4.4 to 28.7 a year against the stochastic plan in ambient mode, depending on the candidate links of the search; the earlier 14.8 was a single search draw.
- With heat pumps paid for, the ambient loop beats the central heat pump (93.8 against 81.5).

**Caveats.**
- Optimality: certified by Gurobi on the standard candidate links. With direct links to every data center the remaining gaps are 1.5–3.9 % (Gurobi, 600 s).
- Data-center positions are approximate or placeholders. Several users are assumed sites, and demand per building type is an assumption.
- The model has monthly energy balances only, with a flat heat-loss share.
- The largest pipe (DN250) carries 4.6 MW in ambient mode.

### CO2 and policy scenarios (`experiments/heat_policy`)

The formulas are in [heat-model.md](heat-model.md#12-co2-and-policy-scenarios). A carbon price $\pi$ adds $\pi$ times the CO₂ avoided to the value of the heat; a subsidy $\phi$ leaves the project $(1-\phi)$ of every annuity. Both are scenarios. The carbon prices 1,700 and 4,300 yen/t are the lower and upper reference prices of Japan's emissions trading scheme for FY2026; the subsidy rates 1/3, 1/2 and 2/3 are those of programmes that name such equipment (sources in [data-sources.md](../data-sources.md)).

**How the comparison is kept fair.** The plans come from a heuristic search, and a search can land on different plans for reasons that have nothing to do with the policy. A first version of this experiment showed it: with more candidate links, the no-policy plan came out worse (83.9 instead of 93.8), a difference as large as the policy effects. The experiment therefore gives every policy the same chances:
1. *Candidate links.* The links of the published plan, plus the links of each data center's own plan under the strongest carbon price and the strongest subsidy. The same 160 links for every policy.
2. *Pool.* Kernel search for every policy, once on the published links and once on all of them.
3. *Cross-evaluation.* Every build in the pool is evaluated under every policy (pipes fixed, deliveries re-optimized), and each policy takes the best build for its own objective.
4. *Polish.* The full MILP on all candidate links, started from that build, with a time limit; the polished builds join the pool and step 3 is repeated.

After step 4 no policy would prefer another policy's plan. The no-policy plan then has the largest plain net benefit, and the cost of the extra tonnes cannot be negative.

**Best plans found** (ambient loop; Gurobi 14.0, 300 s of polish per policy; money in M yen per year unless noted):

| Carbon price (yen/t) | Subsidy | Sites | Pipe (km) | CO₂ avoided, t/yr: Hokkaido Electric / FY2030 level / renewable | Investment (100 M yen) | Subsidy (100 M yen) | Carbon value | Net to the project | Plain net | Cost of the extra tonnes (yen/t) | Subsidy per extra tonne (yen/t) | Gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 13 | 7.8 | 3,927 / 4,277 / 4,594 | 23.0 | 0 | 0 | 93.8 | 93.8 | — | — | 5.5 % |
| 1,700 | 0 | 13 | 7.8 | 3,927 / 4,277 / 4,594 | 23.0 | 0 | 6.7 | 100.5 | 93.8 | — | — | 8.0 % |
| 4,300 | 0 | 14 | 9.8 | 4,874 / 5,362 / 5,804 | 32.8 | 0 | 21.0 | 111.3 | 90.4 | 3,618 | — | 11.4 % |
| 10,000 | 0 | 16 | 10.7 | 5,198 / 5,774 / 6,297 | 36.6 | 0 | 52.0 | 139.6 | 87.6 | 4,841 | — | 9.9 % |
| 20,000 | 0 | 19 | 11.9 | 5,725 / 6,383 / 6,979 | 43.0 | 0 | 114.5 | 195.6 | 81.1 | 7,071 | — | 9.0 % |
| 0 | 1/3 | 19 | 11.9 | 5,725 / 6,383 / 6,979 | 43.0 | 14.3 | 0 | 160.6 | 81.1 | 7,071 | 44,247 | 7.7 % |
| 0 | 1/2 | 30 | 24.2 | 7,922 / 9,020 / 10,014 | 79.0 | 39.5 | 0 | 227.4 | 9.8 | 21,012 | 54,450 | 4.3 % |
| 0 | 2/3 | 33 | 27.8 | 8,107 / 9,231 / 10,248 | 84.2 | 56.1 | 0 | 301.0 | −7.6 | 24,246 | 73,825 | 4.9 % |
| 4,300 | 1/2 | 30 | 24.2 | 7,922 / 9,020 / 10,014 | 79.0 | 39.5 | 34.1 | 261.5 | 9.8 | 21,012 | 54,450 | 3.5 % |

- *Net to the project* is what the plan's owners see under the policy; *plain net* is the same plan with no policy money.
- *Cost of the extra tonnes* is (plain net of the no-policy plan − plain net of this plan) / (extra CO₂ avoided, with heat pumps on Hokkaido Electric's standard power).
- *Subsidy per extra tonne* is the subsidy as an annuity (the same factors as the costs) divided by the extra CO₂ avoided. It is high because part of a subsidy pays for pipes that would be built anyway.
- *Gap* is the distance of the plan to the best bound of the full MILP on the candidate links. The plans are the best found, not proven optima.

**The same experiment with HiGHS alone** (120 s of polish per policy):

| Carbon price (yen/t) | Subsidy | Sites | Pipe (km) | CO₂ avoided, t/yr (Hokkaido Electric) | Net to the project | Plain net | Gap | Net against the table above |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 13 | 7.8 | 3,927 | 93.8 | 93.8 | 12.0 % | the same plan |
| 1,700 | 0 | 13 | 7.8 | 3,927 | 100.5 | 93.8 | 13.3 % | the same plan |
| 4,300 | 0 | 13 | 7.8 | 3,927 | 110.7 | 93.8 | 14.5 % | −0.6 % |
| 10,000 | 0 | 20 | 12.9 | 5,818 | 134.9 | 76.7 | 16.2 % | −3.4 % |
| 20,000 | 0 | 20 | 12.9 | 5,818 | 193.1 | 76.7 | 11.6 % | −1.3 % |
| 0 | 1/3 | 20 | 12.9 | 5,818 | 159.5 | 76.7 | 9.7 % | −0.7 % |
| 0 | 1/2 | 31 | 25.5 | 7,983 | 224.9 | 1.4 | 6.1 % | −1.1 % |
| 0 | 2/3 | 31 | 25.5 | 7,983 | 299.4 | 1.4 | 6.1 % | −0.5 % |
| 4,300 | 1/2 | 31 | 25.5 | 7,983 | 259.2 | 1.4 | 5.3 % | −0.9 % |

What the tables say:
- **The no-policy plan pays for itself.** It avoids 3,927 t a year with a net benefit of 93.8; a tonne avoided costs −23,883 yen. Both solvers return this plan, and it is the published one.
- **A carbon price moves the plan slowly.** The lower reference price changes nothing. The upper one adds one site in the best plan found; HiGHS keeps the 13-site plan there, which is 0.6 % worse under that price. Even 20,000 yen/t reaches only 19 or 20 sites.
- **A subsidy moves it much more.** With half of the investment subsidized the plan has 30 or 31 sites and avoids twice the CO₂. With two thirds the best plan no longer covers its full cost without the subsidy (plain net −7.6).
- **The extra tonnes cost real resources:** 3,600 to 7,100 yen per tonne under a carbon price, 21,000 to 24,000 yen under the larger subsidies.
- **The solvers agree on the picture and differ at the margin.** HiGHS's plans are within 3.4 % of the best found. Which site joins first, and at which price, is therefore not settled by HiGHS alone.

Run: `uv run python experiments/heat_policy/run.py` (HiGHS, about 12 minutes on 8 processes); `DCOPT_SOLVER=gurobi DCOPT_THREADS=4 uv run python experiments/heat_policy/run.py --workers 3 --polish 300` for the first table. The runs behind the tables were made on 2026-11-25.

## Version 3 (in progress)

Version 3 works through the limitations listed in [heat-model.md](heat-model.md#13-limitations), one step at a time. Each step is an option of `Params` and is off by default, so every number above stays as published.

### Step A: heat loss per built pipe (`loss_model="pipe"`)

Version 2 takes the network's loss as a flat share of the heat delivered (2 % for the ambient loop, 8 % for the central network). A buried pipe loses heat according to its length, its insulation and the temperatures, whatever it carries. Step A charges every built pipe its own loss, month by month.

**Loss of a built link.** For link $e$ of length $\ell_e$ built with size $k$, in month $t$ of $h_t$ hours:
```math
L_{ekt} = U_k\,(\bar\theta - \theta_t)\,\ell_e\,h_t\,/\,10^6 \quad \text{MWh}
```
- $U_k$: heat transfer coefficient of both pipes of size $k$, W/(m K), from the Planungshandbuch Thermische Netze (EnergieSchweiz, 2025, tables 10.1 and 10.2). The default is two single pipes in insulation series 2, the middle of the published tables.
- $\bar\theta$: the mean water temperature, 25 °C for the 30/20 °C ambient loop and 45 °C for the 60/30 °C central network.
- $\theta_t$: the ground temperature at 1.2 m in the middle of month $t$, from the yearly wave measured at the Sapporo observatory (Yakuwa, 1940).
- The coefficients and the ground temperature are those of `dcopt.heat.loss` (`experiments/heat_loss_check` used them to check the flat shares).

**Who makes up the loss.** The running data centers whose networks hold the link. $R_\omega$ is the set of data centers with waste heat in scenario $\omega$; a network with no heat is not kept warm.
- $u_{ed} \in \lbrace 0,1 \rbrace$: link $e$ is part of data center $d$'s network.
  - The network holds every link that one of $d$'s users uses: $\sum_k (g_{u,e,k}^{\rightarrow} + g_{u,e,k}^{\leftarrow}) - u_{ed} + z_{ud} \le 1$ for every user $u$, link $e$ and data center $d$.
  - It is made of built links: $u_{ed} \le \sum_k y_{ek}$.
  - It hangs together from its data center. $r_{di} \in [0,1]$ says that node $i$ is reached by $d$'s network, with $r_{dd} = 1$. Both ends of a link of the network are reached: $u_{ed} \le r_{di}$ and $u_{ed} \le r_{dj}$ for $e = (i,j)$. A flow $\varphi_d \ge 0$ leaves $d$, runs only on links of the network, and feeds one unit to every reached node: $\sum_{a\,\text{into}\,i} \varphi_{da} - \sum_{a\,\text{out of}\,i} \varphi_{da} = r_{di}$ for every node $i \ne d$, and $\varphi_{d,(i,j)} + \varphi_{d,(j,i)} \le (n-1)\,u_{ed}$, where $n$ is the number of nodes. A flow that only turns in a circle feeds no node, so a link that no built pipe joins to $d$ cannot be in its network.
  - A data center that serves no user has no network: $\sum_e u_{ed} \le |E| \sum_u z_{ud}$.
- $l_{edt\omega} \ge 0$: MWh of the loss of $e$ in month $t$ of scenario $\omega$ made up by $d \in R_\omega$ (fixed at 0 for the others).
- Kept warm: $\sum_k L_{ekt}\,y_{ek} + M_{et}\,u_{ed} - \sum_{d' \in R_\omega} l_{ed't\omega} \le M_{et}$ for every $d \in R_\omega$, where $M_{et} = \max_k L_{ekt}$. If $e$ is in the network of a running data center, the running data centers together make up its loss once, split as the model chooses. A trunk that two data centers share is counted once.
- Only on its own network: $l_{edt\omega} \le M_{et}\,u_{ed}$.
- Data centers that built pipes join can share losses: one may take the other's links into its network and make their losses up. Data centers that no pipe joins cannot.
- Waste heat: $\sum_u r_u\,s_{udt\omega} + \omega_L \sum_e l_{edt\omega} \le W_{dt\omega}$.
  - $\omega_L = 1$ for the ambient loop, whose heat is waste heat.
  - $\omega_L = 1 - 1/\mathrm{COP}$ for the central network, whose heat pump makes up the loss.
- Objective: for the central network, each MWh made up costs the central heat pump's electricity, $1/\mathrm{COP}$ MWh at the electricity price (plus the carbon price times the grid factor when one is set).
- $r_u$ and the electricity per MWh delivered no longer carry the flat share. The flat share stays only as the sizing margin of $q_u$; step B, which sizes the pipes from hourly loads, keeps this margin.
- Not modelled: in the ambient loop a loss also lowers the water temperature that reaches the users' heat pumps, and so their COP; step A counts only the energy.
- Not modelled either: the capacity that making up the losses takes at the central heat pump, which is sized for its users' peaks.

**Corrected on 2026-12-01.** As first merged, step A bounded $u_{ed}$ only from below. Any running data center could then make up the loss of any link that was kept warm, also in a network that no pipe joins to it, and a data center with no user could do so too. The rows above that keep a network to built links joined to its data center, and the row for a data center with no user, close this. No published value moved. The plans published before the correction were counted again under the corrected rows, and each is worth the same: step A's four plans with each of the three kinds of pipe, and every plan of step B's results file. The tables below come from the searches made again under the corrected rows.

**Checks** (`tests/test_heat_pipe_loss.py`).
- With every $L$ set to zero, the model gives the same plan and value as version 2 with no loss.
- One link by hand: the loss and its cost match the formula above.
- A data center with no IT load in a scenario makes up no loss there, and the model stays feasible.
- A trunk that two data centers' users share is counted once.
- Two networks that no pipe joins: each data center makes up the loss of its own pipe. This holds when the other data center has heat to spare, and when a user of the other one is small enough to fit on the pipe.
- A data center that serves no user makes up no loss, whether or not a built link joins it to the network.
- With a built link between them, one data center makes up the loss of the other's pipe, and the other delivers that much more heat.
- A plan gives a start for the full model that meets every row, with its networks and its split of the losses.

**Size.** On the Ishikari instance (50 users, 4 data centers, 152 candidate links, 4 scenarios) the rows grow from 20,446 to 104,570 and the nonzeros from 137,524 to 617,652, and 608 more variables are binary (the $u_{ed}$). The LP relaxation takes 11 to 17 s instead of 1 to 2 s (HiGHS 1.16, on a laptop). The rows that keep each network joined to its data center are 2,652 of these rows.

**Results** (`experiments/heat_loss_model`, the published scenarios and search, `network.seeded_plan`; Gurobi 14.0 with 120 s per MILP on a 16-thread machine, 413 s in all; run 2026-12-01, commit 13cc3cd; `results/heat_loss_model/20261201-122555`). Every build is counted both ways, flat share and per pipe, so that a difference between two searches is not read as a difference between the models. Money in M yen a year; the pipe data is two single pipes in insulation series 2 unless noted.

| Mode | Build | Loss counted | Sites | Pipe (km) | Net benefit | Loss (MWh/yr) | Share of the heat delivered | Cost of the loss |
|---|---|---|---|---|---|---|---|---|
| Ambient loop | published plan (v2) | flat 2 % | 13 | 7.8 | 93.8 | 303 | 2.0 % | 0 |
| Ambient loop | published plan (v2) | per pipe | 13 | 7.8 | 93.8 | 557 | 3.7 % | 0 |
| Ambient loop | made again (v3) | per pipe | 13 | 7.8 | 93.8 | 557 | 3.7 % | 0 |
| Central 60 °C | v2 plan | flat 8 % | 15 | 8.0 | 81.5 | 1,480 | 8.0 % | 7.8 (inside the flat share) |
| Central 60 °C | v2 plan | per pipe | 15 | 8.0 | 83.0 | 1,197 | 6.5 % | 6.3 |
| Central 60 °C | made again (v3) | per pipe | 16 | 7.2 | 83.2 | 1,152 | 6.1 % | 6.1 |

With the other published pipe data (per pipe; the v2 and v3 builds):
- Ambient loop: insulation series 1 loses 686 MWh (4.5 %), twin pipes 405 MWh (2.7 %); the net benefit stays 93.8.
- Central network: series 1 loses 7.8 % (v2 build) and 7.5 % (v3 build), worth 81.7 and 81.9; twin pipes lose 3.8 % and 3.5 %, worth 85.6 and 85.7.

What the table says:
- **The two calculations agree.** The loss the model charges for the published plan's pipes, 557, 686 and 405 MWh a year with the three kinds of pipe, is the loss the separate check computed for the same pipes (`experiments/heat_loss_check`).
- **The published ambient plan stands.** Its pipes lose 3.7 % of the heat delivered (2.7–4.5 % by pipe), more than the flat 2 %. The loop only draws more of a waste heat that is in surplus: the deliveries (15,150 MWh a year) do not change, and the search made again returns the same pipes with the same 93.8. (Two public buildings of the same demand stand at one address, and the two searches serve one each.)
- **The central network loses less than the flat 8 %:** 6.5 % (3.8–7.8 %), so the same plan is worth 83.0 instead of 81.5. Made again, the plan is worth 83.2. It serves the same 15 sites and one more public building, all from data center No. 1, over 7.2 km of pipe instead of 8.0, and its pipes lose 6.1 % of the heat delivered. Counted with the flat share this plan is worth 81.3, less than the v2 plan's 81.5: a loss charged by the metre favours the shorter network. The ambient loop still leads (93.8 against 83.2).
- **Search.** The model has five times as many rows and 608 more binary variables. With 60 s per MILP HiGHS returns much worse plans (60.4 for the ambient loop, 62.8 for the central network; `results/heat_loss_model/20261201-124046`), while Gurobi finds the plans in the table. Because every build is counted both ways, this is a difference of search, not of model, and HiGHS's run still names the v2 build as the best one counted per pipe (93.8 and 83.0). Runs of step A should use Gurobi, or longer limits, until the kernel search is tuned for the larger model. Before the correction HiGHS stopped at 85.9 and 75.1.
- The kernel search's distance to its LP bound is 17–24 % in these runs, as for version 2; the plans are the best found, not proven optima.

### Step B: pipes and the central heat pump sized on design hours (`sizing="hourly"`)

Version 2 takes each user's peak as an assumed factor times the mean load of its worst month (2.5 for greenhouses, 3.0 for road heating, 2.0 for schools and public buildings), and sizes every pipe for the sum of its users' peaks. Users do not all peak in the same hour: greenhouses heat at night, schools by day, road heating while it snows. Step B gives each kind of user an hourly load on ten winters of Sapporo weather. A user's peak is read from that load, and a pipe is sized for the largest load its users draw together in any hour. In the central mode the heat pump at each data center is sized the same way.

**Hourly loads.** The weather is JMA's hourly record at Sapporo for January to March and November to December of 2016 to 2025 (36,312 hours; `data/jma`, fetched by `dcopt.heat.hourly`). Each kind of user belongs to a profile class (`dcopt.heat.design`):

| Class | Users | The load follows | Hours it runs | Taken from |
|---|---|---|---|---|
| greenhouse | greenhouses, new greenhouse sites | 15 °C minus the outdoor temperature | 17:00–07:00, every day | heating in the 14 night hours (Ohyama and Kozai, 2008) |
| snow | road heating | its design output, 250 W/m², while it snows and the air is at 2 °C or below | any hour | Sapporo City's design output and control flow |
| hospital | hospitals | 18 °C minus the outdoor temperature | all day, every day | hospital wards |
| office | public buildings | 18 °C minus the outdoor temperature | 07:00–21:00, Monday to Friday | offices |
| school | schools | 18 °C minus the outdoor temperature | 08:00–16:00, Monday to Friday | classrooms |
| pool | pools and sports centres | half constant, half 18 °C minus the outdoor temperature | 08:00–21:00, every day | gymnasiums, which include swimming pools |
| bath | hot springs and baths | half constant, half 18 °C minus the outdoor temperature | 08:00–23:00, every day | bathing rooms |
| hotel | hotels | half constant, half 18 °C minus the outdoor temperature | all day, every day | lobby and front desk all day, guest rooms 19:00–10:00 |
| flat | fish farm, factory | no hourly data: version 2's peak, drawn in every hour | | |

- The buildings' hours are the air-conditioning hours that the energy standard for non-residential buildings assumes for each kind of room (the standard room-use conditions behind its calculation program, WEBPRO). Every source is listed in [data-sources.md](../data-sources.md#design-hours-model-v3-step-b).
- **The energy stays the monthly model's.** The base temperatures (15 and 18 °C) and the half-and-half split are those of the monthly profiles, and each part is scaled so that its mean over the ten winters equals the share of the annual demand the monthly model puts in these five months. Step B changes when the heat is drawn, and so the peak. It does not change how much heat a user takes.
- **Road heating** is built for an output per square metre and runs at it while it snows. Its peak is 250 W/m² times the heated area (the area behind the monthly model's 0.12 MWh/m² a year). The rule used here, some precipitation or snowfall in the hour at 2 °C or below, is on for 1,174 hours a year on the record. Published figures assume 600 to 1,000 hours of operation a year. The hours only decide which other loads the road heating can coincide with.
- **Design temperature.** In the loads the outdoor temperature is not taken below the value that 99.6 % of the hours of a year exceed: −9.3 °C on this record, whose coldest hour was −14.0 °C. About 35 hours a year are colder. The pipes are not sized for them, and the heat the users miss in those hours is not counted.

**Each kind of user's peak.**

| Kind of user | Peak factor in version 2 | The same ratio in step B | Version 2 (MW per GWh/yr) | Step B (MW per GWh/yr) | Full-load hours, step B |
|---|---|---|---|---|---|
| greenhouses (existing and new sites) | 2.5 | 2.2 | 0.713 | 0.637 | 1,571 |
| road heating | 3.0 | 5.4 | 1.158 | 2.083 | 480 |
| hospitals | 1.8 | 1.3 | 0.465 | 0.340 | 2,939 |
| public buildings | 2.0 | 3.3 | 0.517 | 0.855 | 1,169 |
| schools | 2.0 | 6.0 | 0.517 | 1.551 | 645 |
| pools and sports centres | 1.4 | 2.3 | 0.261 | 0.436 | 2,293 |
| hot springs and baths | 1.4 | 2.0 | 0.261 | 0.375 | 2,670 |
| hotels | 1.4 | 1.2 | 0.261 | 0.227 | 4,404 |
| fish farm, factory | 1.2 | 1.2 | 0.137 | 0.137 | 7,300 |

- The peak factor is the peak over the mean load of the worst month. Step B's peaks give 6.0 for schools and 3.3 for public buildings, where version 2 assumes 2.0: all of a school's heat is drawn in eight hours of five days a week.
- Road heating at its design output draws 1.8 times version 2's peak: 5.0 MW for the 20,000 m² assumed at the port, against 2.8 MW.
- Greenhouses, hospitals and hotels, which heat through the night or all day, peak lower than version 2 assumes.

**Design hours.** Let $\psi_{hc} \in [0,1]$ be the load of class $c$ in hour $h$ as a share of the class's peak. A pipe whose users of class $c$ have peaks that add up to $F_c$ carries $\sum_c \psi_{hc} F_c$ in hour $h$, and it must carry the largest of these over all the hours of the record. Whatever the $F_c \ge 0$, the largest is reached in an hour on the upper convex hull of the points $\psi_h$. One row for each of these hours is therefore exact (`design.upper_hull`).

Because the design temperature caps the cold hours, every class that runs in a capped hour is at its peak in it, and the hull of the ten winters has two hours:

| Design hour | Greenhouses | Schools | Every other class |
|---|---|---|---|
| Wednesday 11 January 2017, 17:00–18:00 | at their peak | off | at its peak |
| Thursday 12 January 2017, 08:00–09:00 | off | at their peak | at its peak |

- In the evening everything peaks together except the schools; in the morning everything except the greenhouses. On this record, the only loads that step B does not add up are those of the greenhouses and the schools.
- Road heating is at its design output in both hours. The same two rows come out if road heating is taken to run only with 0.5 mm or more of precipitation in the hour (426 hours a year) or only with 1 cm or more of snowfall (251 hours).
- Without the design temperature the hull has five hours and the peaks are 9 to 19 % higher. With the 99 % value (−7.9 °C) they are 4 to 6 % lower, and the two rows are the same.

**Model** (`Params(sizing="hourly")`). The rows below take the place of version 2's pipe capacity row. $q_u$ is made from the user's hourly peak, and still carries the flat loss share as the margin for the pipes' own loss at the peak.
- $F_{ec} \ge 0$: the peak load of class $c$ on link $e$ (MW), with $\sum_{u \in c} q_u\,(g_{u,(i,j)} + g_{u,(j,i)}) \le F_{ec}$.
- Capacity in every design hour $r$: $\sum_c \psi_{rc}\,F_{ec} \le \sum_k \mathrm{cap}_k\, y_{ek}$.
- Central mode, one heat pump per data center instead of a share for each user:
  - $Z_{dc} \ge 0$: the peak heat of the users of class $c$ that data center $d$ serves, with $\sum_{u \in c} c_u\, z_{ud} \le Z_{dc}$, where $c_u$ is the user's peak (MW);
  - $H_d \ge 0$: the heat pump of $d$ (MW), with $\sum_c \psi_{rc}\, Z_{dc} \le H_d$ for every design hour $r$;
  - the objective charges $\mathrm{CRF}_{hp} \times 100$ M yen per MW $\times H_d$ in place of the users' heat-pump terms.
- Ambient mode: each user's own heat pump is sized for the user's own hourly peak.
- `coincidence=False` keeps a single row in which every class is at its peak: the sum of the users' hourly peaks. It separates what the new peaks change from what counting the hours together changes.
- The option needs the aggregated formulation with sized connections (the defaults). If the hull had more than 64 hours, neighbouring hours would be merged into rows at least as large as each of them (`design.merge_hours`); the record needs no merging.

**Not modelled.**
- A connection smaller than the user's peak, with the user's own boiler for the rest. The snow-melting guideline of the Civil Engineering Research Institute for Cold Region studies this for road heating: renewable heat for a base load of 74 or 105 W/m² out of 250, and a boiler for the peak.
- Heating outside the hours of the table (frost protection at night, warming up before opening), and school and public holidays.
- Storage at the users or in the network, which would flatten the peaks.
- **The waste heat in a design hour.** Step B still balances waste heat by the month. In its worst design hour the published ambient plan, with every user at its peak, draws 5.1 MW of waste heat from data center No. 1, which gives off 3.6 MW at its low IT load and 6.0 MW at its high one. Step B's plans draw 4.6 MW (ambient loop) and 6.2 MW (central network). Step C, below, holds the waste heat hour by hour.

**Checks** (`tests/test_heat_design_hours.py`).
- A made-up JMA page with its columns in another order is parsed by its header; `--`, traces, missing cells and quality marks are read as documented.
- Every committed hourly day agrees with the committed daily file: the mean of the 24 temperatures to 0.05 °C, and the sum of the hourly snowfall exactly (`tests/test_data_register.py`).
- Each class's hourly load adds up to the monthly model's energy for the five months.
- The hull is exact on random points, and merged rows are never smaller than the hours they stand for.
- A greenhouse and a school on one pipe: the pipe is built for the larger of the two loads, a size too small for their sum; with the sum of the peaks the school is not worth connecting.
- The central heat pump is sized on the coincident load, and its cost in the plan equals the model's.
- A user without hourly data keeps version 2's peak; 20,000 m² of road heating draws 5 MW; a kind of user can be left on version 2's peak (`Params.profile_class`, used for the road heating below).
- A plan gives a start for the full model that meets every row, the class loads and the central heat pump included; kernel search and the evaluation of a fixed build run.

**Size.** On the Ishikari instance (50 users, 4 data centers, 152 candidate links, 4 scenarios) the rows grow from 20,446 to 21,966 (22,010 in the central mode, with the rows of the heat pump) and the nonzeros from 137,524 to 142,236 (142,544): two design hours add little. The LP relaxation takes 1 to 3 s, as for version 2 (HiGHS 1.16).

**Results** (`experiments/heat_design_hours`, the published scenarios and search, `network.seeded_plan`; Gurobi 14.0 with 120 s per MILP on a 16-thread machine, 465 s in all; run 2026-12-01, commit 13cc3cd; `results/heat_design_hours/20261201-123251`)

Every build of step B is also counted under the other rules of step B, with its pipes and connections kept, so that a difference between two searches is not read as a difference between two rules. The table gives the best build found for each rule. Money in M yen a year, investments in M yen.

| Mode | Sizing | Sites | Pipe (km) | Net benefit | Pipes | Heat pumps | Central heat pump (MW) | Sum of the users' peaks (MW) |
|---|---|---|---|---|---|---|---|---|
| Ambient loop | version 2 (the published plan) | 13 | 7.8 | 93.8 | 1,882 | 420 | | 6.26 |
| Ambient loop | B, the hourly peaks added up (`coincidence=False`) | 9 | 6.8 | 89.7 | 1,527 | 759 | | 5.75 |
| Ambient loop | B | 9 | 6.8 | 89.7 | 1,527 | 759 | | 5.75 |
| Ambient loop | A + B (losses per pipe) | 9 | 6.8 | 89.7 | 1,527 | 759 | | 5.75 |
| Central 60 °C | version 2 | 15 | 8.0 | 81.5 | 1,379 | 716 | | 7.16 |
| Central 60 °C | B, the hourly peaks added up (`coincidence=False`) | 13 | 8.9 | 81.9 | 1,629 | 788 | 7.88 | 7.88 |
| Central 60 °C | B | 16 | 9.6 | 84.8 | 1,730 | 788 | 7.88 | 9.04 |
| Central 60 °C | A + B (losses per pipe) | 16 | 9.6 | 85.9 | 1,730 | 788 | 7.88 | 9.04 |

Two more plans test how far the ambient result rests on the road heating: with the road heating left on version 2's peak and every other user on its hourly peak, 93.0 (9 sites, 8.7 km); with a DN300 pipe added to the list, 89.7, in a plan that uses no such pipe.

What the table says:
- **Ambient loop: 93.8 becomes 89.7, because the road heating leaves.** At its design output the 20,000 m² of road heating draws 5.0 MW, 5.1 MW on the pipe. The largest pipe of the list carries 4.6 MW at the loop's 10 K. A larger pipe would not bring it back: a DN300 (7.2 MW, priced on the cost line extended beyond its quotes) would cost 42.3 M yen a year over the 2.1 km to the site, and the heat is worth 39.6. At version 2's peak of 2.8 MW a DN250 did it for 35.6.
- **In the ambient loop, users with sharp peaks leave and steadier ones join.** A school, a pool and four public buildings leave: each would need a heat pump 1.7 to 3.0 times larger for the same heat. A hospital, a new greenhouse site and one public building join. The users' heat pumps cost 759 M yen for 9 sites, against 420 M yen for 13.
- **Counting the hours together adds nothing in the ambient loop.** Every user has its own heat pump, and no pipe of the plan carries both greenhouses and schools. One build is the best under all three rules.
- **Central network: 81.5 becomes 84.8, and 85.9 with step A's losses.** With the hourly peaks added up the plan is worth 81.9. With the hours counted together three schools join, and the heat pump stays at 7.9 MW: what the greenhouses and the other users need in the evening also covers the morning, when the greenhouses are off and the schools are on. The users' peaks add up to 9.0 MW, and the pipes carry 89 % of the sum of their users' peaks (weighted by length).
- **The ambient loop's lead shrinks from 12.3 to 3.8 M yen a year** (89.7 against 85.9, both steps counted). The searches stop 12 to 24 % from their bounds, so step B leaves open which mode is better.
- **The published plans' pipes are too small for the hourly loads.** Of the published ambient plan's 14 links, 9 (5.7 of 7.8 km) cannot carry their design-hour load: eight need one size more, and the 2.1 km to the road heating need more than the list has. Of the central plan's 15 links, 5 (2.2 km) are too small.
- **Search.** In the ambient loop the best build was found by the search with the DN300 pipe on the list. It has no such pipe, and it is worth 89.7 under every rule of step B, where each rule's own search stopped at 89.0. In the central network the best build counted with step A's losses is B's (85.9; the search under A + B stopped at 84.8). The plans are the best found, not proven optima.
- **With HiGHS**, the default, and 60 s per MILP, the searches without step A's losses return the same plans (89.0 for the ambient loop, 84.8 for the central network; the DN300 plan was not run). With the losses its search of the central network stops at 62.2, on the larger model, as in step A; counted with the losses, B's build again gives 85.9.
- Every plan of the table was counted again from its saved pipes and connections, and gives the value in the results file (`experiments/heat_design_hours/check.py`).

### Step C: the waste heat hour by hour (`waste_balance="hourly"`)

Steps A and B balance each data center's waste heat by the month, as version 2 does. A data center gives off its heat at a steady rate, and its users draw most of theirs in a few cold hours. Step B showed the gap: in their worst design hour its plans draw 4.6 MW (ambient loop) and 6.2 MW (central network) from data center No. 1, which gives off 3.6 MW at its low IT load and 6.0 MW at its high one. Step C holds the waste heat hour by hour, with no storage. It needs the hourly loads of step B (`sizing="hourly"`).

**Shares of the peak.** In each scenario every connected user gets a share of its peak from the network. The user draws its load up to that share, and its own boiler covers the rest. The model already counts on the users' boilers: heat that the network does not deliver is heat still made with kerosene.
- $a_{ud\omega} \ge 0$: MW of heat at user $u$ that data center $d$ supplies at the user's peak in scenario $\omega$, with $a_{ud\omega} \le c_u\,z_{ud}$, where $c_u$ is the user's sized peak. It is 0 where $d$ does not run in $\omega$.
- **Waste heat in an hour of full draw:** $\sum_{u \in p} \rho_u\,a_{ud\omega} \le S_{d\omega}$ for every data center $d$, scenario $\omega$ and set $p$.
  - $S_{d\omega}$: the waste heat $d$ gives off, its IT load times the recoverable share (MW).
  - $\rho_u$: MW of waste heat per MW of heat at the user. It is what the user puts on the pipes at its peak, with the flat loss share as the margin for the pipes' loss, less the central heat pump's electricity in the central network.
  - $p$: a set of profile classes that draw heat in the same hour, the largest such sets on the record (`design.DesignHours.on`). In such an hour every user of these classes may be drawing its whole share.
  - A user never draws more than its share, so these rows hold the balance in every hour of the record, not only in the design hours.
- `firm_peak=True` gives every connected user its whole peak in every scenario in which its data center runs: $a_{ud\omega} = c_u\,z_{ud}$. No boiler helps at the peak.
- Pipes, the users' heat pumps and the central heat pump stay sized for the whole peaks, as in step B. The waste heat is still balanced by the month as well.

**Heat with a share.** A user whose share is $\pi$ times its peak gets from the network, in month $t$, what its hourly load capped at the share adds up to: the month's demand times
```math
\phi_{ct}(\pi) = \frac{\sum_{h \in t} \min(\psi_{hc},\, \pi)}{\sum_{h \in t} \psi_{hc}}
```
- The sums run over the hours $h$ of month $t$ in the ten winters; $\psi_{hc}$ is the load of class $c$ in hour $h$ as a share of its peak (`design.capped_energy`).
- $\phi$ is 0 at $\pi = 0$ and 1 at $\pi = 1$, and it bends down: the first part of the peak carries most of the heat.
- The model follows the curve from below, by the straight lines through its values at 13 shares (0, 5, 10, 15, 20, 30, …, 100 %): $\sum_d s_{udt\omega} \le \sigma_{ut\omega k} \sum_d a_{ud\omega} + \iota_{ut\omega k}\,x_u$ for every line $k$ (`network.share_lines`). It never counts more heat than the curve gives.
- From April to October there are no hourly data, and the fish farm and the factories have no hourly profile. There the curve is the monthly model's own (`duration_energy`).

**How much heat a share gives.** The part of January's heat that a user still gets from the network at a share of its peak ($\phi$ on the ten winters):

| Kind of user | 30 % of the peak | 50 % | 70 % | 90 % |
|---|---|---|---|---|
| greenhouses | 39 % | 65 % | 88 % | 99 % |
| road heating | 30 % | 50 % | 70 % | 90 % |
| hospitals | 39 % | 65 % | 89 % | 99 % |
| public buildings | 41 % | 68 % | 91 % | 99 % |
| schools | 42 % | 69 % | 92 % | 100 % |
| pools and sports centres | 37 % | 62 % | 87 % | 99 % |
| hot springs and baths | 37 % | 62 % | 86 % | 99 % |
| hotels | 36 % | 60 % | 84 % | 99 % |

- In January, the coldest month, half of its peak gives a building 60 to 69 % of its heat, and 70 % of its peak gives 84 to 92 %. In the milder months a share gives more.
- Road heating runs at its design output or not at all, so half the output is counted as half the heat.
- The classes that draw in the same hour form two sets on the record: all but the schools, and all but the greenhouses. They are the classes at their peak in step B's two design hours.
- The straight lines stay within 0.7 % of the month's heat under the curve.
- The monthly model's demand and the hourly loads agree over the winter, not month by month. The heat counted with a share is therefore also kept to the share drawn in every hour of the month.

**Not modelled.**
- Storage at the data centers, at the users or in the network.
- Passing one user's unused share on to another within the hour. A share is fixed for a scenario.
- A smaller connection or heat pump for a user that never gets its whole peak.

**Checks** (`tests/test_heat_waste_hours.py`).
- The curve of the heat a capped load gets runs from 0 to 1 and bends down, for every class and month; for road heating it is the straight line; one value is computed by hand.
- Greenhouses and schools never draw in the same hour, and a hospital draws with either.
- One hospital on a data center that gives off half of what it draws at its peak, and 0.8 of it at the high IT load: its shares are 0.5 and 0.8 of its peak, the draw in the design hour equals the waste heat, and each winter month's deliveries match the curve by hand.
- The straight lines lie on or under the exact curve, within 3 % of it.
- A greenhouse and a school each get their whole peak from a data center that covers only the larger of the two. Two hospitals have to share.
- With `firm_peak` a user whose whole peak is not covered is not connected. With the peak covered, the plan is the plan with shares.
- With heat to spare the hourly balance changes nothing.
- A plan gives a start for the full model that meets every row; kernel search and the evaluation of a fixed build run, also with step A's losses.

**Size.** On the Ishikari instance the rows grow from 21,966 to 35,034 (35,078 in the central mode) and the nonzeros from 142,236 to 255,096 (255,404): 800 shares, 32 rows for the waste heat in an hour of full draw, and 12,236 lines, 5.1 for each user, month and scenario.

**Results** (`experiments/heat_waste_hours`, the published scenarios and search, `network.seeded_plan`; Gurobi 14.0 with 120 s per MILP on a 16-thread machine, 670 s in all; run 2026-12-01, commit 55de4fe; `results/heat_waste_hours/20261201-132222`)

Every build is counted under every rule, with its pipes and connections kept. The table gives the best build found for each rule, and step B's best build counted with the waste heat hour by hour. Money in M yen a year.

| Mode | Waste heat | Sites | Pipe (km) | Net benefit | Heat delivered (MWh/yr) | Part of the users' peaks covered at the low / high IT load |
|---|---|---|---|---|---|---|
| Ambient loop | by the month (step B) | 9 | 6.8 | 89.7 | 16,000 | |
| Ambient loop | hour by hour, step B's build | 9 | 6.8 | 87.6 | 15,841 | 80 % / 100 % |
| Ambient loop | hour by hour, made again (C) | 8 | 6.6 | 88.1 | 15,546 | 86 % / 100 % |
| Ambient loop | hour by hour, whole peaks (`firm_peak`) | 8 | 7.3 | 81.8 | 15,600 | 100 % / 100 % |
| Ambient loop | A + B + C (losses per pipe) | 8 | 6.6 | 88.1 | 15,546 | 86 % / 100 % |
| Central 60 °C | by the month (step B) | 16 | 9.6 | 84.8 | 20,916 | |
| Central 60 °C | hour by hour, step B's build | 16 | 9.6 | 73.3 | 19,848 | 66 % / 97 % |
| Central 60 °C | hour by hour, made again (C) | 16 | 11.4 | 77.2 | 21,051 | 96 % / 100 % |
| Central 60 °C | hour by hour, whole peaks (`firm_peak`) | 16 | 11.0 | 76.4 | 20,516 | 100 % / 100 % |
| Central 60 °C | A + B + C (losses per pipe) | 16 | 10.9 | 77.2 | 20,660 | 97 % / 100 % |

What the table says:
- **Ambient loop: the same pipes are worth 87.6 instead of 89.7.** Data center No. 1 gives off 3.6 MW at its low IT load, and its users' whole peaks draw 4.6 MW. At the low IT load they get 78 % of their peaks and still 98 % of their heat (15,682 of 16,000 MWh).
- **Central network: the same pipes are worth 73.3 instead of 84.8.** The central heat pump at data center No. 1 draws 6.2 MW at its users' whole peaks. The data center gives off 3.6 MW at its low IT load and 6.0 MW at its high one. At the low IT load the users get 64 % of their peaks and 90 % of their heat (18,793 of 20,916 MWh).
- **Made again, the central network takes heat from the Sakura data center: 77.2.** Sakura serves 10 of the 16 sites, data center No. 1 four and ZED two, over 11.4 km of pipe instead of 9.6. One school leaves and one public building joins. Every user then gets its whole peak, except Sakura's at the low IT load (92 % of their peaks: 3.0 MW given off for 3.3 MW).
- **Made again, the ambient loop loses one public building: 88.1.** Seven of its eight users get 81 to 90 % of their peak at the low IT load.
- **The boiler at the peak is worth 6.3 M yen a year to the ambient loop and 0.8 to the central network.** With the whole peak for every user the plans are worth 81.8 and 76.4. The ambient loop then also has to take heat from the Sakura data center, over 7.3 km.
- **The ambient loop's lead grows to 10.9 M yen a year** (88.1 against 77.2, all three steps counted), after 3.8 in step B. The hourly balance costs the central network 7.6 M yen a year and the ambient loop 1.6: step B's central plan hangs 14 of its 16 sites on data center No. 1 and draws 6.2 MW there at the peak, where its ambient plan draws 4.6 MW.
- **Search.** The searches of C stop 11 % (ambient loop) and 24 % (central network) from their bounds, and 30 % in the central network with all three steps. In the central network the best build counted hour by hour comes from the search with a DN300 pipe on the list, and fits the list without that pipe; C's own search and C's build counted with losses give 77.2 as well. With all three steps the search itself stops at 77.2 with 12 sites.
- **With HiGHS**, the default, and 60 s per MILP (without step A's losses), the ambient loop's plans are the same. In the central network its search of C stops at 73.4, and the best build it finds counted hour by hour is the plan with whole peaks (76.4, against 77.2 with Gurobi); `results/heat_waste_hours/20261201-134343`.

## Open questions

- What are the temperature and the recoverable share of waste heat for each cooling type in the Ishikari data centers?
- What are the heat losses and the installed cost of buried pipes in Hokkaido? What do heat pumps cost?
- Can a stronger pipe-sizing formulation (cut-set inequalities, Benders cuts) let HiGHS certify the plans?
- How should deliverable capacity be tied to the built pipes (a per-user path bottleneck) so that plans built on different scenario sets compare cleanly? That would also make design-day sizing usable with the daily weather data.
- How much storage, at the data centers, at the users or in the network, would give back the heat that the hourly balance of step C takes away, and what would it cost?
- Which measured hourly loads (a school, a public building, a road-heating area in Ishikari or Sapporo) can replace the hours of use that step B takes from the building energy standard?
- Can topology, temperature mode and heat-pump placement be co-optimized at street scale? We did not find this in the literature.
- How should the cost of a shared trunk be split fairly? The Shapley value on the fixed tree can be compared with the least core when each coalition's network is re-optimized, with the prize-collecting Steiner tree as the separation problem.
- Two-stage robust design under budgeted IT-load uncertainty, including planned data centers: we did not find a published network design of this kind.
