# Data-center heat or each building's own heat pump? (theme 5, first version)

[日本語](heat-alternatives.ja.md)

> **All numbers are model estimates** from public data and stated assumptions, not measured values or quotations. The heat demands, several sites, pipe and heat-pump costs, the borehole cost and the temperatures each user needs are assumptions (see [data-sources.md](data-sources.md) and [input-evidence.md](input-evidence.md)). The performance of the users' own heat pumps rests on two field measurements, each of one building. The results move with these inputs, as section 4 shows.

Theme 1 values the heat network against kerosene. A town, a heat user or an investor will ask what a user could do instead: put an air-source or ground-source heat pump in its own building, drill a well, take steam from a power plant, or bring hot water from a hot-spring field. Theme 5 compares these sources on one cost basis, with the same users, the same demand and the same economic rules as theme 1, and lets the optimization choose for each user. This first version covers the choice between the network and each user's own heat pump. Wells, steam, a trunk line from a distant field and snow storage come next (section 7).

**The answer in short.**

- **Theme 1 is reproduced.** With the users' own heat pumps switched off, theme 5's solver finds theme 1's published plan again: 93.8 M yen a year against kerosene, 13 users, 7.8 km of pipe, the same build link for link.
- **Against the users' own heat pumps, the network is worth 9 to 38 M yen a year, not 94.** That is what the network adds to the best the users could do without it, over three electricity tariffs and two heat-pump performances (section 4).
  - It is smallest, 9.4, under theme 1's own electricity price (25 yen/kWh, no basic charge) with theme 1's heat-pump rule applied to outdoor air. There an air-source heat pump in each building would save 176 M yen a year in total, more than the network's 94, because it can be put at all 50 candidate users and the network reaches 13.
  - It is largest, 37.5, under the high-voltage tariff with its basic charge and with air-source heat pumps performing as measured in a Hokkaido office. Then no user buys its own heat pump.
- **For theme 1's 13 users, the network's heat costs as little as or less than any other option**: 10.3 to 11.6 yen per kWh of heat, against 10.3 to 19.3 for their own air-source heat pumps, 15.6 to 22.1 for ground-source heat pumps and 16.5 for kerosene.
- **Ground-source heat pumps are not chosen in any case.** For the 13 users they would need 113 to 126 km of borehole and 2.6 to 2.8 billion yen, and the electricity they save against air source does not pay for the boreholes.
- **The network's lead rests on the users that take the 30 °C heat directly**: the fish farm and the road heating, both assumed sites. On today's facilities alone, the network adds 0.2 to 4.8 M yen a year to what the users' own heat pumps would save.
- **Two inputs decide most.** One is how air-source heat pumps perform in a Sapporo winter: one field series of twelve days was found. The other is whether a heat pump's winter demand sets its building's contract demand. Both can be measured.

## 1. The question

Every candidate user of theme 1 takes exactly one of four options:

| Option | What the user installs | Heat source | Electricity per kWh of heat (45 °C need) |
|---|---|---|---|
| Data-center network | a heat pump on the 30 °C loop (none for needs of 27 °C or less), and its share of the pipes | data-center waste heat at about 30 °C | 0.13 kWh |
| Own air-source heat pump | a heat pump sized like its network connection | outdoor air, month by month | 0.44 kWh in January (field case) |
| Own ground-source heat pump | the same heat pump and the boreholes | the ground at about 10 °C | 0.36 kWh (field case) |
| Kerosene | nothing new: the boiler it has | kerosene | none (the reference) |

The network can serve a user only if a pipe reaches it and the data centers have the heat. A user's own heat pump can serve it anywhere, but draws more electricity, since its source is colder in winter. Which option is better for a user depends on several things:

- how far it is from the network;
- how warm its heat must be;
- how much heat it needs, and how peaked that need is.

The model weighs these.

## 2. The model

The network part is theme 1's model as [docs/formulations/heat-model.md](formulations/heat-model.md) sets it out, built by the same code (`dcopt.heat.network.build_model`), unchanged. For each user $u$ and each kind $k$ of own heat pump (air source, ground source), theme 5 adds a binary $a_{uk}$ (user $u$ buys its own heat pump of kind $k$). It also adds one row per user:

```math
\max\; \sum_{\omega} p_\omega \Big[\, N_\omega(y,x,z,s) \;-\; B \sum_u e_u\, x_u \;+\; \sum_{u,k} S_{uk\omega}\, a_{uk} \Big]
```

```math
\text{s.t. theme 1's constraints (C1)–(C7)}, \qquad x_u + \sum_k a_{uk} \le 1 \;\; \forall u, \qquad a_{uk} \in \{0,1\}.
```

- $N_\omega$ is theme 1's net benefit of the network in scenario $\omega$:
  - plus the heat delivered times the kerosene saved;
  - minus the heat-pump electricity, at the tariff's energy price;
  - minus the annuities of the pipes and the users' heat pumps.
- $x_u$ is theme 1's connection binary. The new row says a user takes the network, one own heat pump, or neither; with neither it stays on kerosene, saving 0.
- $B$ is the tariff's basic charge in yen per kW and year; theme 1 has none ($B = 0$).
- $e_u = 1000\,\alpha P_u / \mathrm{COP}^{\text{loop}}_u$ is the kW that user $u$'s heat pump on the network draws at its design load. It is 0 for users that take the loop's heat directly.
- $S_{uk\omega}$ is the saving of user $u$'s own heat pump of kind $k$ in scenario $\omega$, in yen per year:

```math
S_{uk\omega} \;=\; \sum_t H_{ut\omega}\Big(f_\omega - \frac{1000\,c}{\mathrm{COP}_{ukt\omega}}\Big) \;-\; \big(\mathrm{CRF}_{hp}\, I^{hp}_{u} + \mathrm{CRF}_{pipe}\, I^{bore}_{uk}\big) \;-\; B\, e_{uk}.
```

| Symbol | Meaning | Value |
|---|---|---|
| $H_{ut\omega}$ | heat the user's own heat pump delivers in month $t$: theme 1's deliverable energy $\bar s_{ut\omega}$ for the design load $c_u = \alpha P_u$, the same sizing as a network connection; the boiler covers anything above | MWh |
| $f_\omega$ | kerosene saved per MWh of heat: price / (9.7 kWh/L × 0.85) | 13,948 or 19,018 yen/MWh at 115 or 156.8 yen/L |
| $c$ | the tariff's energy price | 25 or 28.33 yen/kWh (section 3) |
| $\mathrm{COP}_{ukt\omega}$ | theme 1's rule with share $\eta_k$ of Carnot; the source is the month's outdoor air (air source) or 10 °C (ground source), less the 5 K approach | section 3 |
| $I^{hp}_u$ | heat pump: $150$ M yen/MW × $c_u$, as theme 1's heat pumps at the users | yen |
| $I^{bore}_{uk}$ | ground source only, the boreholes: $15{,}000$ yen/m × $c_u (1 - 1/\mathrm{COP}^{\text{design}}_{uk}) / 40$ W/m | yen |
| $\mathrm{CRF}$ | capital recovery at 3 %: 20 years for heat pumps, 30 years for boreholes (as theme 1's pipes) | 0.0672 and 0.0510 |
| $e_{uk}$ | kW at the design day: $1000\, c_u / \mathrm{COP}^{\text{design}}_{uk}$; for air source, with the air at −8.8 °C (daily mean) | kW |

$S$ is a constant for each user, kind and scenario, so the model stays theme 1's two-stage stochastic MILP:

- First stage, decided once: the pipes, the connections and the users' own heat pumps.
- Second stage: the monthly deliveries, which adapt to each scenario.

The model adds $2U$ binaries and $U$ rows. It is solved by the same LP-guided kernel search as theme 1 (`dcopt.heat.alternatives.solve_choice_kernel`). With no own heat pumps and no basic charge, it is theme 1's model row for row and column for column. `tests/test_alternatives.py` checks this, and checks that it then finds theme 1's plans.

**One rule for every heat pump.** The heat pumps on the network, the air-source heat pumps and the ground-source heat pumps all follow theme 1's rule:

```math
\mathrm{COP}(\theta_h,\theta_s) = \min\Big\lbrace 8,\; \eta\,\frac{\theta_h+273.15}{\max\big(\theta_h-(\theta_s-5),\,1\big)}\Big\rbrace .
```

- $\theta_h$ is the temperature the user needs: theme 1's 22 to 60 °C.
- $\theta_s$ is the source: 30 °C for the loop, the month's mean outdoor temperature for air, 10 °C for the ground.

Only the share $\eta$ of Carnot differs between the cases of section 3.

## 3. The inputs and their basis

The table gives each input's kind, its source and the other values it is tested at. The kind is a published value, a value derived from data, or an assumption. Everything not listed comes from theme 1 ([data-sources.md](data-sources.md), [input-evidence.md](input-evidence.md)):

- demand and sizing;
- the kerosene prices and the boiler efficiency;
- the CO₂ factors;
- the four scenarios of IT load and kerosene price;
- the discount rate.

| Input | Value | Kind | Basis | Other values tested |
|---|---|---|---|---|
| Energy price of electricity, theme 1's convention | 25 yen/kWh | assumption (theme 1) | theme 1's value; below the published tariff ([input-evidence.md](input-evidence.md)) | 28.33 |
| Energy price, full tariff | 28.33 yen/kWh | published tariff | Hokkaido Electric Power, 業務用電力 (high voltage), tax included. Energy charge 23.47 yen/kWh after the revision of 1 November 2026 [4]; fuel-cost adjustment for December 2026, +0.68 [5]; renewable-energy levy for May 2026 to April 2027, 4.18 [4] | 25 |
| Basic charge | 35,641 yen/kW a year | published tariff | the same tariff: 2,970.10 yen per kW, the monthly basic charge [4]. Applied in full to each heat pump's demand at its design load | 0 |
| Share of Carnot, rule case | 0.5 for every heat pump | assumption (theme 1) | theme 1's rule for water-to-water heat pumps | field case |
| Share of Carnot, air source, field case | 0.380 | calibrated | With this share the rule gives a COP of 2.2 at −5 °C and a 45 °C supply. That is where the report's fitted line puts an air-source unit's COP, defrost included, in an office of Hokkaido's building research institute [1]. The unit ran intermittently by day; on its twelve measurement days (mean outdoor temperature −5.4 to +1.6 °C) the day's COP was 2.1 to 2.8, against a rated 4.57 [1]. It supplied warm air, not water at 45 °C, so calibrating at 45 °C gives it the higher share | 0.5 |
| Share of Carnot, ground source, field case | 0.352 | calibrated | With this share the rule gives 2.8 at a 45 °C supply from 10 °C ground: the COP with circulation pumps of a ground-source system in a new office in Sapporo over one heating season, November to March [2]. The heat pumps alone reached 5 to 8.6 by month, at about a third of their rated output [2]. 45 °C was the highest supply temperature tested there; calibrating at it gives the higher share (0.27 at 35 °C) | 0.5 |
| Ground temperature | 10 °C | published value | at about 10 m depth the ground is at about the yearly mean air temperature, "北海道で10℃" [6] | |
| Design day for air source | −8.8 °C, daily mean | derived from data | the mean of each year's lowest daily mean temperature at Sapporo, 1991-2020, from the JMA daily data in `data/jma` [7]. The coldest hour is colder still, so the basic charge of an air-source heat pump is if anything understated | |
| Heat extraction of a borehole | 40 W per metre | published value | "40w/m 程度", with a wide range by geology, groundwater, heat exchanger and grout [3] | |
| Borehole cost | 15,000 yen per metre | assumption | the cost a Hokkaido project assumed for a double-U borehole in a cost comparison [2]. Here a ground-source system of 1 MW at 45 °C (field case) costs 391 M yen: the heat pump 150 M yen and 16.1 km of borehole 241 M yen, so 39万円 per kW. The national guideline gave 25 to 60万円 per kW of output for closed loops [3] | |
| Heat pump, every kind | 150 M yen per MW of heat | assumption (theme 1) | theme 1's value for the users' heat pumps, to be checked with makers. No open Japanese source with an installed cost per kW of commercial air-source heat pumps was found. So every heat pump gets the same value, and the options differ only where their equipment differs: the boreholes | |
| Lives | heat pumps 20 years, boreholes 30 years | assumption | theme 1's heat-pump and pipe lives at 3 % | |
| Sizing | the design load $c_u = \alpha P_u$, $\alpha = 1$ | assumption (theme 1) | every heat pump and connection is sized alike; the boiler covers anything above | $\alpha = 0.6$ |

**The COPs these give** (theme 1's rule, section 2). The loop column is the network's heat pumps, the same in every case. "Jan." is Sapporo's January mean, −3.2 °C.

| Need (°C) | Users | Loop (30 °C) | Air, Jan., rule / field | Air, design day, rule / field | Ground (10 °C), rule / field |
|---|---|---|---|---|---|
| 22 | fish farm | direct use | 4.89 / 3.72 | 4.12 / 3.14 | 8.00 / 6.11 |
| 25 | snow melting | direct use | 4.49 / 3.42 | 3.84 / 2.92 | 7.45 / 5.25 |
| 40 | pools | 8.00 | 3.25 / 2.47 | 2.91 / 2.21 | 4.47 / 3.15 |
| 45 | greenhouses, schools, public buildings | 7.95 | 2.99 / 2.27 | 2.71 / 2.06 | 3.98 / 2.80 |
| 60 | baths, hospitals, hotels, factories | 4.76 | 2.44 / 1.86 | 2.26 / 1.72 | 3.03 / 2.13 |

**The cases.** There are three tariffs:

| Tariff | Energy price | Basic charge |
|---|---|---|
| theme1 | 25 yen/kWh | none |
| energy | 28.33 yen/kWh | none |
| full | 28.33 yen/kWh | 35,641 yen/kW a year |

and two heat-pump performances:

- **rule**: $\eta = 0.5$ for every heat pump.
- **field**: the users' own heat pumps calibrated as above; the network's heat pumps stay on the rule.

The main case is the full tariff with the field values. It is the tariff a high-voltage customer pays, with the only measured performance found.

## 4. Results

One run on a 32-thread machine with HiGHS 1.16.0, at commit e766501, about 6 minutes (`results/heat_alternatives/20261129-164236`). All values are expected net benefits against kerosene over theme 1's four scenarios, in M yen a year, unless stated. As in theme 1, the kernel search alone does not prove its plans optimal. Their gaps against the LP bound are 4 to 17 % in 4.2, about as in theme 1, and larger where the values are small (up to 52 % in 4.5, 21 % in 4.6); `results.json` holds each. Gurobi's full MILP closes them (below).

Two more runs on the same machine use Gurobi 14.0.0 (`DCOPT_SOLVER=gurobi`):

- **The kernel search alone**, at commit ca120b9: 45 s (`results/heat_alternatives/20261203-210533`). It finds HiGHS's plans in every case but two of 4.2, where its plans are slightly better.
- **The kernel search, then the full MILP on every candidate link**, started from the kernel's plan, at commit f32dbc0: 663 s (`--full-time 600 --full-gap 1e-4`; `results/heat_alternatives/20261203-213250`). Gurobi proves every plan optimal. All 18 MILPs, for the network alone and for Both in the 9 cases of 4.2, 4.5 and 4.6, end optimal with gaps below 10⁻⁶. The longest takes 150 s.

HiGHS's plans are optimal in 15 of the 18, and fall short in 3:

| Case | HiGHS | Optimum | Short by | The optimal plan |
|---|---|---|---|---|
| 4.2 energy-rule, Both | 139.9 | 140.1 | 0.1 % | N / A / G / K 7 / 42 / 0 / 1, 5.2 km; network's value 12.8 |
| 4.2 full-rule, Both | 83.8 | 84.1 | 0.4 % | 7 / 1 / 0 / 42 as in HiGHS's plan, with one network user swapped; 5.2 km; network's value 23.8 |
| 4.5 theme1-rule, Network alone | 11.4 | 12.0 | 5.4 % | 13 users as in HiGHS's plan, with one swapped; 6.1 km |

Gurobi's kernel search finds the first two; only the full MILP finds the third. The third is theme 1's own plan on today's facilities ([heat-business.md](heat-business.md)); its gap of 52 % to the LP bound came mostly from the bound. The tables keep the HiGHS run; no conclusion changes.

### 4.1 Theme 1 reproduced (E0)

| | Net benefit | Users | Pipe km |
|---|---|---|---|
| Theme 1's published plan (`network.seeded_plan`) | 93.8 | 13 | 7.8 |
| Theme 5's solver, own heat pumps switched off | 93.8 | 13 | 7.8 |

The two builds are the same, link for link.

### 4.2 The network against the users' own heat pumps (E1)

What the columns mean:

- **Network alone**: theme 1's model under the case's tariff.
- **Own heat pumps alone**: every user takes its best own heat pump or stays on kerosene, with no network.
- **Both**: the choice model.
- **Network's value**: Both minus Own heat pumps alone, that is, what the network adds to the best the users can do without it.
- **Theme 1's network kept**: theme 1's 13 connections and pipes stay, and the other 37 users choose.
- **N / A / G / K**: users on the network / on their own air-source heat pump / on their own ground-source heat pump / on kerosene.
- **Worst**: Both's net benefit in its worst scenario.

| Tariff | Heat pumps | Network alone | Own heat pumps alone | Both | Network's value | Theme 1's network kept | N / A / G / K | Pipe km | Worst |
|---|---|---|---|---|---|---|---|---|---|
| theme1 | rule | 93.8 | 176.0 | 185.4 | 9.4 | 174.9 | 4 / 45 / 0 / 1 | 4.3 | 56.6 |
| theme1 | field | 93.8 | 87.8 | 109.6 | 21.8 | 108.4 | 11 / 22 / 0 / 17 | 7.0 | 44.7 |
| energy | rule | 89.6 | 127.2 | 139.9 | 12.6 | 132.6 | 5 / 44 / 0 / 1 | 4.6 | 11.1 |
| energy | field | 89.6 | 65.8 | 93.3 | 27.5 | 93.3 | 13 / 2 / 0 / 35 | 7.8 | 47.3 |
| full | rule | 80.6 | 60.2 | 83.8 | 23.5 | 76.8 | 7 / 1 / 0 / 42 | 5.3 | 54.7 |
| full | field | 80.6 | 43.1 | 80.6 | 37.5 | 73.4 | 7 / 0 / 0 / 43 | 5.2 | 54.1 |

Notes on the table:

- Under the full tariff the network alone connects 7 users on 5.2 km. The basic charge on their heat pumps makes seven of theme 1's 13 users cost more than they save: the hospital, both hotels and four public buildings. One other public building joins.
- "Theme 1's network kept" is below Both in every case but one, energy-field, where Both keeps theme 1's 13 users. Under theme 1's rule and price it is even below Own heat pumps alone (174.9 against 176.0): theme 1's 13 users would together do slightly better with their own air-source heat pumps.

### 4.3 What a kWh of heat costs theme 1's 13 users

All yen per kWh of heat delivered, expected over the scenarios, for the 13 users of theme 1's plan:

- the network as theme 1 builds it;
- the same users each with their own heat pump;
- kerosene, the fuel alone at 85 %.

| Tariff | Heat pumps | Network | Own air source | Own ground source | Kerosene |
|---|---|---|---|---|---|
| theme1 | rule | 10.3 | 10.3 | 15.6 | 16.5 |
| theme1 | field | 10.3 | 12.1 | 17.0 | 16.5 |
| energy | rule | 10.6 | 11.1 | 16.3 | 16.5 |
| energy | field | 10.6 | 13.1 | 18.0 | 16.5 |
| full | rule | 11.6 | 15.8 | 19.2 | 16.5 |
| full | field | 11.6 | 19.3 | 22.1 | 16.5 |

The parts, at the two ends:

| | Capital (annuities) | Basic charge | Energy | Total |
|---|---|---|---|---|
| Network, theme1 / full | 8.2 / 8.2 | 0 / 1.1 | 2.1 / 2.4 | 10.3 / 11.6 |
| Own air source, theme1-rule / full-field | 4.2 / 4.2 | 0 / 6.2 | 6.1 / 8.9 | 10.3 / 19.3 |
| Own ground source, theme1-rule / full-field | 10.5 / 9.9 | 0 / 4.1 | 5.1 / 8.1 | 15.6 / 22.1 |

The network's heat is mostly capital (pipes and heat pumps); the air-source heat pumps' is mostly electricity. For the 13 users the ground-source heat pumps would need 113 to 126 km of borehole and 2.6 to 2.8 billion yen with their heat pumps, against 0.94 billion yen for air-source heat pumps and 2.3 billion yen for theme 1's network.

### 4.4 Who takes what

Per user, in M yen a year: the saving of each kind of user's own air-source heat pump against kerosene, and what the users of that kind take in Both. The two ends of the table in 4.2 are shown.

| Users | Need (°C) | Heat each (MWh/yr) | Own air source, theme1-rule | Takes N / A / G / K | Own air source, full-field | Takes N / A / G / K |
|---|---|---|---|---|---|---|
| fish farm (assumed) | 22 | 5,000 | +56.8 | 1 / 0 / 0 / 0 | +42.5 | 1 / 0 / 0 / 0 |
| road heating (assumed), 2 | 25 | 2,400 and 360 | −1.0 and −0.2 | 1 / 0 / 0 / 1 | −41.1 and −6.2 | 1 / 0 / 0 / 1 |
| pools, 3 | 40 | 800 | +6.0 | 2 / 1 / 0 / 0 | +0.2 | 3 / 0 / 0 / 0 |
| schools, 16 | 45 | 250 | +0.9 | 0 / 16 / 0 / 0 | −2.3 | 1 / 0 / 0 / 15 |
| public buildings, 7 | 45 | 400 | +1.5 | 0 / 7 / 0 / 0 | −3.6 | 1 / 0 / 0 / 6 |
| greenhouses (existing), 10 | 45 | 14 to 7,277 | +17.5 in all | 0 / 10 / 0 / 0 | −163.4 in all | 0 / 0 / 0 / 10 |
| new greenhouses (assumed), 3 | 45 | 4,000 | +6.2 | 0 / 3 / 0 / 0 | −58.3 | 0 / 0 / 0 / 3 |
| hospitals, 4 | 60 | 1,500 | +3.4 | 0 / 4 / 0 / 0 | −18.1 | 0 / 0 / 0 / 4 |
| hotels, 2 | 60 | 1,000 | +4.9 | 0 / 2 / 0 / 0 | −4.9 | 0 / 0 / 0 / 2 |
| bath, 1 | 60 | 2,000 | +9.8 | 0 / 1 / 0 / 0 | −9.7 | 0 / 0 / 0 / 1 |
| factory, 1 | 60 | 1,000 | +6.7 | 0 / 1 / 0 / 0 | −0.2 | 0 / 0 / 0 / 1 |

Seasonal COPs of the air-source heat pumps, rule / field:

- fish farm 6.67 / 5.62;
- road heating 4.78 / 3.64;
- pools 3.96 / 3.01;
- 45 °C users 3.23 to 3.29 / 2.46 to 2.50;
- 60 °C users 2.63 to 2.99 / 2.00 to 2.28.

The greenhouses and the road heating heat in peaks (theme 1's peak factors of 2.5 and 3.0). So their heat pumps are large for the heat they deliver, and the basic charge weighs heavily on them.

### 4.5 Today's facilities alone

The assumed sites (new greenhouses, the fish farm, road heating) are left without demand.

| Tariff | Heat pumps | Network alone | Own heat pumps alone | Both | Network's value | N / A / G / K | Pipe km |
|---|---|---|---|---|---|---|---|
| theme1 | rule | 11.4 | 100.6 | 100.8 | 0.2 | 1 / 43 / 0 / 6 | 0.4 |
| full | field | 5.0 | 0.6 | 5.4 | 4.8 | 1 / 2 / 0 / 47 | 0.4 |

### 4.6 Every heat pump sized for 60 % of the design load

In the main case, every heat pump, on the network or the user's own, and the pipes are sized for 60 % of the design load. The boiler covers the rest, and theme 1's duration curve gives the energy each size delivers. Then:

- the network alone serves 14 users for 83.6;
- the users' own heat pumps alone save 38.8;
- Both comes to 84.7 (14 / 2 / 0 / 34), so the network's value is 45.9.

Smaller heat pumps pay less basic charge, so more users join.

### 4.7 Electricity at the peak, CO₂ and investment

| Plan | Design-day electricity (MW) | Electricity (MWh/yr) | CO₂ avoided (t/yr) | Investment (M yen) |
|---|---|---|---|---|
| Theme 1's network (theme1 tariff) | 0.45 | 1,268 | 3,927 | 2,302 |
| Both, theme1-rule (4 on the network, 45 own air source) | 9.29 | 13,705 | 8,198 | 4,892 |
| Both, full-field (7 on the network) | 0.12 | 382 | 2,968 | 1,454 |

CO₂ is counted with Hokkaido Electric's standard-plan factor for all heat-pump electricity, as in theme 1. An air-source heat pump in nearly every building would avoid about twice the CO₂ of theme 1's network. It would also add about 9 MW of electricity demand on the coldest days, when the area's demand peaks, and need twice the investment.

## 5. What the results say

- **The reference matters.** Theme 1 measures the network against kerosene. A user who can buy its own heat pump has a better reference. Against it the network is worth 9 to 38 M yen a year in these cases, a tenth to two fifths of the 94 against kerosene.
- **Where the network is strong.** Its heat pumps lift from 25 °C instead of from winter air, so for the needs of 40 to 60 °C they draw about a third to a half of the electricity per kWh of heat: a COP of 4.8 to 8, against 1.9 to 3.3 for air in January. Users that need 27 °C or less take the heat with no heat pump at all. The fish farm is the clearest case: its own air-source heat pump would save 42.5 to 56.8 M yen a year, yet the network does better, in every case. These strengths count most where electricity is dear and where the coldest day sets the bill. Under the full tariff with the field values, no user buys its own heat pump.
- **Where the users' own heat pumps are strong.** They can go anywhere. The network's pipes reach 13 of the 50 candidates, at a capital cost of 8.2 yen per kWh of heat for pipes and heat pumps together. At 25 yen/kWh with no basic charge, and with theme 1's rule for outdoor air, an air-source heat pump saves money against kerosene at nearly every user. So 45 of the 50 users take one in that case.
- **The margins over kerosene are thin, so risk matters.** When kerosene is at 115 yen/L, an air-source heat pump at 28.33 yen/kWh barely earns back its heat pump. The plan in which 44 users buy their own (energy tariff, rule) has a worst scenario of 11.1 M yen a year, against 51.2 for the network alone.
- **Ground heat.** It is not chosen in any case. On the coldest day its heat pumps are more efficient than air source (2.8 against 2.06 at 45 °C in the field case), which lowers the basic charge. But the boreholes cost more than that saves: 241 M yen per MW of heat at 45 °C, about 12 M yen a year.
- **The assumed sites.** The network's lead comes from the fish farm and the road heating, which take its heat directly. Both are assumed sites. Without them the network adds little in either case tested: 0.2 to 4.8 M yen a year.
- **What would settle it.** The answer turns on two inputs that can be measured:
  - the seasonal performance of air-source heat pumps at the model's kinds of users in a Sapporo winter (only twelve days of one office unit were found);
  - how a heat pump's winter demand changes each building's contract demand.

  Quotes for a cold-climate air-to-water heat pump and for borehole drilling in Ishikari would replace the two cost assumptions.

## 6. Limits

- **Two field measurements.**
  - Air source: one unit in one office, a building multi air conditioner that is not a cold-climate model, measured on twelve days of one winter in intermittent daytime operation [1].
  - Ground source: one system in one office over one heating season, run at about a third of its rating [2].
  - No measured seasonal performance of a commercial air-source heat pump in Sapporo was found, and none for greenhouses, baths or hospitals in Hokkaido.
- **The network is not held to the same field standard.** Its heat pumps keep theme 1's rule, and theme 1 counts no pumping on the loop. The field case therefore leans toward the network; the rule case, with the same $\eta$ for every heat pump, is the even-handed one.
- **Each user takes one option.** A user cannot combine a network connection with its own heat pump. Every heat pump is sized for the same share of the design load as theme 1's connections. Hybrid designs, with a smaller heat pump and the boiler for the peaks, are tested only through that share (section 4.6).
- **The basic charge is applied in full** to the design-day demand of every heat pump, as if each one set its building's contract demand. A building whose contract is set by other loads in summer would pay less; the tariff without the basic charge is the other bound.
- **Boreholes are taken at one cost and one heat extraction.** Borehole fields need space, and their heat extraction varies with the ground: 40 W/m is a commonly quoted value with a wide range [3]. The unit cost of boreholes is the assumption of one Hokkaido project [2].
- **Theme 1's caveats carry over.** About half of theme 1's heat goes to assumed sites, and demand, sizing and supply temperatures are assumptions.
- **The tables are one run with HiGHS.** Like every kernel-search result of theme 1, its plans can move slightly with the machine and the number of threads. Gurobi proves the optimum of every case: HiGHS's plans reach it in 15 of the 18 MILPs and fall 0.1 to 5.4 % short in the other 3 (section 4). The proof covers the links the kernel search starts from (theme 1's standard candidate links, its seeded direct links and the published plan's links), not every possible link.

## 7. Next

- **E2**: each other source alone, with the users' own heat pumps:
  - wells drilled near the users (lukewarm brine of about 30 to 45 °C, as success or failure scenarios);
  - steam from the LNG power plant about 1.5 km from the port's data centers;
  - a trunk line from a hot-spring field 26 to 30 km away ([ground-heat.md](ground-heat.md)).
- **E3**: all sources together, with the value each adds.
- **E4**, risk: well success and yield, plant availability, IT load, and the 50 weather years (demand and the air-source COP).
- **E5**, break-even values: the air-source COP, the basic charge, the borehole and heat-pump costs, the kerosene price.
- **Snow storage** for summer cooling at a data center, as a separate model.

## 8. Reproduce

```
uv run python experiments/heat_alternatives/run.py     # about 6 minutes on 32 threads with HiGHS
DCOPT_SOLVER=gurobi uv run python experiments/heat_alternatives/run.py     # about 45 s with Gurobi
DCOPT_SOLVER=gurobi uv run python experiments/heat_alternatives/run.py --full-time 600     # with the proof: about 11 minutes
```

It writes `results/heat_alternatives/<timestamp>/results.json` and `tables.md`, which hold the tables of section 4 and every user's numbers. The model is `src/dcopt/heat/alternatives.py`; `tests/test_alternatives.py` checks it on small cases.

## References

[1] to [6] are public documents and pages that were opened and read on 2026-11-29; the values used were checked against the printed pages.

1. 阿部佑平 (2025). 熱源機器の効率的な運用に向けた部分負荷効率の測定法の開発 (Abe, Y., a method to measure the part-load efficiency of heat-source equipment for efficient operation). 調査研究報告 No.457, 北海道立総合研究機構 建築研究本部 北方建築総合研究所, March 2025: abstract, and printed pp. 8-10 (the unit, fig. 5, table 5). https://www.hro.or.jp/upload/54184/R6_report457.pdf
2. 北海道大学, エムズ・インダストリー, 北海道電力, イノアック住環境 (2023). 寒冷地のZEB・ZEHに導入する低コスト・高効率間接型地中熱ヒートポンプシステムの技術開発 (a low-cost, high-efficiency indirect ground-source heat-pump system for ZEB and ZEH in cold regions). NEDO 2022年度成果報告会, 2 February 2023, slides 7, 13, 15 and 19. https://www.nedo.go.jp/content/100957792.pdf
3. 環境省 水・大気環境局 (2012). 地中熱利用にあたってのガイドライン (Ministry of the Environment, guideline for the use of ground heat), March 2012, printed pp. 22 and 29. https://www.env.go.jp/press/files/jp/19632.pdf
4. 北海道電力 (2026). 電気料金の見直しについて (Hokkaido Electric Power, revision of the electricity prices), 25 September 2026, slides 4 and 5. https://www.hepco.co.jp/hokudengas/pdf/price_revise_261101.pdf
5. 北海道電力. 燃料費等調整のお知らせ（高圧・特別高圧）, 2026年12月分 (fuel-cost adjustment for high and extra-high voltage, December 2026). https://www.hepco.co.jp/business/price/system/pdf/b_adjustmentprice_2612.pdf
6. 環境省. 地中熱とは？ (Ministry of the Environment, "What is ground heat?"). https://www.env.go.jp/water/jiban/post_117.html
7. 気象庁. 過去の気象データ検索, 日ごとの値（札幌） (Japan Meteorological Agency, daily values, Sapporo), processed as described in [data/jma/README.md](../data/jma/README.md). https://www.data.jma.go.jp/obd/stats/etrn/
