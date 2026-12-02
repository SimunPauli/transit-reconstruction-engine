"""
TU side of pt_network_simulation.plot.plot_trip (every alternative of a trip's choice set on one map, over a
timeline): loading a TU choice-set run, and the TurId and reconstruction outcome in the title.

Used from plot_choice_set_overlap.ipynb (load_choice_sets once, then plot_trip per TurId) and
../choice_set_check/debug_choice_set.ipynb (config.json vs OVERRIDES).
"""
from pathlib import Path

import pandas as pd
from pt_network_simulation import plot

import choice_set_coverage as coverage  # first: sets the working directory and sys.path for src
from src.config_loader import load_config


def load_choice_sets(run_dir=None):
	"""The choice-set run's public_choice_set_file; without run_dir the newest run, as choice_set_coverage.py."""
	run_dir = Path(run_dir).expanduser() if run_dir else coverage.newest_choice_set_run(load_config())
	run_config = load_config(run_dir / "config.json")
	print(f"Choice-set run: {run_dir}")
	return pd.read_csv(run_dir / run_config["choice_set"]["paths"]["public_choice_set_file"])


def plot_trip(trips, tur_id, key_columns=None):
	"""plot.plot_trip, titled with tur_id and whether reconstruction found the trip (or one near its route)."""
	fig = plot.plot_trip(trips, tur_id, key_columns)
	first = next(iter(trips.values())).iloc[0]
	outcome = next((name for name in ["trip_found", "trip_near_route"] if first.get(name) == 1), None)
	fig.suptitle(f"TurId {tur_id}" + (f" · {outcome}" if outcome else ""), fontsize=14)
	return fig
