"""
How much slower the chosen itinerary is than the fastest alternative, to set a duration limit for alternatives
(keep those within factor × fastest + minutes). Per trip of a choice-set run with alternatives:
- chosen_min, fastest_min: durations (start to end of trip); fastest is the shortest alternative (chosen excluded).
  The choice set keeps one itinerary per alternative_key (closest departure), so the true fastest can be shorter.
- diff_min = chosen - fastest, ratio = chosen / fastest; percentiles overall and by fastest_min bin.
- Per limit (factor, minutes): share of chosen itineraries and of alternatives within it.

Writes chosen_vs_fastest_<choice set>_trips.csv, _limits.csv and .png to the choice-set run's folder.

Run from any directory:  .venv/bin/python analyse/chosen_vs_fastest.py [choice-set run dir] [--choice-set public|car|bike]
Without a run dir: the newest choice-set run, as choice_set_coverage.py.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import choice_set_coverage as coverage  # first: sets the working directory and sys.path for src
from src.config_loader import load_config

CHOICE_SET_FILES = {"public": "public_choice_set_file", "car": "car_choice_set_file", "bike": "bike_choice_set_file"}
PERCENTILES = [50, 75, 90, 95, 99, 100]
FASTEST_BINS = [0, 15, 30, 60, 120, float("inf")]  # fastest_min
FACTORS = [1.5, 2, 2.5, 3]
MINUTES = [0, 15, 30, 45, 60]
PLOT_LIMIT = (2, 30)  # (factor, minutes) drawn in the plot
MINUTE_TICKS = [5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480]
INK, MUTED, GRID = "#0b0b0b", "#898781", "#e1e0d9"
LIGHT_GRAY, BLUE = "#c9c8c2", "#2a78d6"


def durations(choice_sets):
	"""One row per itinerary: TurId, alt_id, duration_min."""
	itineraries = choice_sets.drop_duplicates(["TurId", "alt_id"])
	start, end = (pd.to_datetime(itineraries[column], utc=True, format="ISO8601") for column in ["start_trip", "end_trip"])
	return itineraries[["TurId", "alt_id"]].assign(duration_min=(end - start).dt.total_seconds() / 60)


def percentiles(trips, by=None):
	"""Percentiles of diff_min and ratio, per by (column) if given."""
	groups = [("all", trips)] if by is None else trips.groupby(by, observed=True)
	rows = []
	for group, part in groups:
		row = {"group": str(group), "trips": len(part)}
		for column, decimals in [("diff_min", 0), ("ratio", 2)]:
			for p in PERCENTILES:
				row[f"{column}_p{p}"] = round(part[column].quantile(p / 100), decimals)
		rows.append(row)
	return pd.DataFrame(rows)


def limits(trips, alts):
	"""Per (factor, minutes): share of chosen and of alternatives within factor × fastest + minutes."""
	rows = []
	for factor in FACTORS:
		for minutes in MINUTES:
			rows.append(dict(factor=factor, minutes=minutes,
				chosen_kept=(trips["chosen_min"] <= factor * trips["fastest_min"] + minutes).mean(),
				alternatives_kept=(alts["duration_min"] <= factor * alts["fastest_min"] + minutes).mean()))
	return pd.DataFrame(rows)


def plot(trips, alts, path):
	"""Chosen and alternatives' durations against the trip's fastest, with PLOT_LIMIT and equal duration."""
	factor, minutes = PLOT_LIMIT
	fig, ax = plt.subplots(figsize=(7, 6))
	ax.scatter(alts["fastest_min"], alts["duration_min"], s=6, color=LIGHT_GRAY, lw=0, label="Alternatives")
	ax.scatter(trips["fastest_min"], trips["chosen_min"], s=10, color=BLUE, lw=0, label="Chosen")
	x = np.geomspace(max(1, trips["fastest_min"].min()), trips["fastest_min"].max(), 100)
	ax.plot(x, x, color=MUTED, lw=1, ls="--", label="As fast as fastest")
	ax.plot(x, factor * x + minutes, color=INK, lw=1.5)
	ax.annotate(f"{factor:g}× fastest + {minutes} min", (x[-1], factor * x[-1] + minutes), color=INK,
		ha="right", va="bottom", xytext=(0, 4), textcoords="offset points")
	ax.set_xscale("log")
	ax.set_yscale("log")
	for axis in [ax.xaxis, ax.yaxis]:
		axis.set_major_locator(matplotlib.ticker.FixedLocator(MINUTE_TICKS))
		axis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
		axis.set_minor_formatter(matplotlib.ticker.NullFormatter())
	ax.set_xlabel("Fastest alternative, min", color=INK)
	ax.set_ylabel("Duration, min", color=INK)
	ax.legend(frameon=False, loc="upper left")
	ax.grid(color=GRID, lw=0.6)
	ax.set_axisbelow(True)
	ax.spines[["top", "right"]].set_visible(False)
	ax.tick_params(colors=MUTED, labelcolor=INK)
	fig.tight_layout()
	fig.savefig(path, dpi=130)
	plt.close(fig)


def main():
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("run_dir", nargs="?", type=Path, help="choice-set run folder (default: the newest)")
	parser.add_argument("--choice-set", choices=list(CHOICE_SET_FILES), default="public")
	args = parser.parse_args()
	run_dir = args.run_dir or coverage.newest_choice_set_run(load_config())
	config = load_config(run_dir / "config.json")
	choice_sets = pd.read_csv(run_dir / config["choice_set"]["paths"][CHOICE_SET_FILES[args.choice_set]])

	itineraries = durations(choice_sets)
	alts = itineraries[itineraries["alt_id"] != 0].copy()
	fastest = alts.groupby("TurId")["duration_min"].min()
	alts["fastest_min"] = alts["TurId"].map(fastest)
	trips = itineraries[itineraries["alt_id"] == 0].set_index("TurId")[["duration_min"]].rename(
		columns={"duration_min": "chosen_min"}).join(fastest.rename("fastest_min"), how="inner")
	trips["diff_min"] = trips["chosen_min"] - trips["fastest_min"]
	trips["ratio"] = trips["chosen_min"] / trips["fastest_min"]
	trips["fastest_bin"] = pd.cut(trips["fastest_min"], FASTEST_BINS, right=False)
	n_without = choice_sets["TurId"].nunique() - len(trips)

	prefix = f"chosen_vs_fastest_{args.choice_set}"
	trips.reset_index().to_csv(run_dir / f"{prefix}_trips.csv", index=False)
	limit_table = limits(trips, alts)
	limit_table.to_csv(run_dir / f"{prefix}_limits.csv", index=False)
	plot(trips, alts, run_dir / f"{prefix}.png")

	print(f"{len(trips)} trips ({n_without} without alternatives left out); chosen faster than every alternative: "
		f"{(trips['diff_min'] < 0).mean():.1%}")
	with pd.option_context("display.width", 250, "display.max_columns", None):
		print(pd.concat([percentiles(trips), percentiles(trips, "fastest_bin")]).to_string(index=False))
		for column in ["chosen_kept", "alternatives_kept"]:
			print(f"\n{column} (rows: factor, columns: + minutes)")
			print(limit_table.pivot(index="factor", columns="minutes", values=column).map("{:.1%}".format).to_string())
	print(f"Wrote {prefix}_trips.csv, {prefix}_limits.csv and {prefix}.png to {run_dir}")


if __name__ == "__main__":
	main()
