# Experiments

Each experiment gets its own folder with a config file and a script: `experiments/<name>/config.toml` and `experiments/<name>/run.py`.
The script writes to `results/<name>/<timestamp>/`, which is not committed. Save the outputs there together with the config used, the git commit, the solver name and version, and the run times.
Copy the tables and figures the team wants to keep into `docs/`.

- `grid_global/run.py`: the global-solver (Gurobi) cross-check table of `docs/formulations/grid.md`. Gurobi is optional; without it the script prints a note and exits. Run: `uv run --extra gurobi python experiments/grid_global/run.py --download`
- `heat_loss_model/run.py`: model v3, step A: the heat loss charged per built pipe (`Params.loss_model="pipe"`) instead of a flat share. The published plan counted again, the plan made again, and both with other published pipe data; the tables of `docs/formulations/heat.md` (version 3). Run: `uv run python experiments/heat_loss_model/run.py`
- `heat_alternatives/run.py`: theme 5, first version: the data-center network against each user's own air-source or ground-source heat pump, E0 (theme 1 reproduced) and E1 (three tariffs x two heat-pump performances), the tables of `docs/heat-alternatives.md`. About 30 minutes on 32 threads. Run: `uv run python experiments/heat_alternatives/run.py`
