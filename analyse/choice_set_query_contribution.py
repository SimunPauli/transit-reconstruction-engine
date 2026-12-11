"""
What each choice-set query (search round) contributes, to see which can be cut. Per round and per query
family (e.g. all "targeted first" rounds), from a choice-set run's file:
- alternatives: those whose itinerary it found (search_round: of the rounds finding an alternative, the one
  with the least departure gap to the chosen plus waiting); trips_with_alternatives: trips with at least one.
- covered: trips whose coverage_round it is (public only; empty for runs before coverage_round).
  covered_routes: also counting other_stops/other_transfer trips (choice_set_coverage's coverage_routes),
  at the round of their best-scoring alternative with the chosen's routes.
- dep_gap / duration_diff / duration_ratio percentiles of its alternatives: departure minus the chosen's and
  duration minus the chosen's, minutes; duration over the chosen's.
Dropping a round loses its alternatives, or leaves them with another round's worse departure: the file
can't tell which.

Writes query_contribution_<choice set>_by_round.csv, _by_family.csv and .png to the choice-set run's folder.

Run from any directory:  .venv/bin/python analyse/choice_set_query_contribution.py [choice-set run dir] [--choice-set public|car|bike]
Without a run dir: the newest choice-set run, as choice_set_coverage.py.
"""
import argparse
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pt_network_simulation.choice_set.generate_alternatives import round_order

import choice_set_coverage as coverage  # first: sets the working directory and sys.path for src
from src.config_loader import load_config

CHOICE_SET_FILES = {"public": "public_choice_set_file", "car": "car_choice_set_file", "bike": "bike_choice_set_file"}
PERCENTILES = [10, 25, 50, 75, 90]
# Alternative vs chosen: column -> (plot title, no-difference value, log x-axis, decimals)
GAPS = {
	"dep_gap_min": ("Departure − chosen, min", 0, False, 1),
	"duration_diff_min": ("Duration − chosen, min", 0, False, 1),
	"duration_ratio": ("Duration / chosen", 1, True, 2),
}
INK, MUTED, GRID = "#0b0b0b", "#898781", "#e1e0d9"
LIGHT_BLUE, BLUE = "#9ec5f4", "#2a78d6"


def round_families(settings):
	"""Per search_round, (family, search_variation prefix), in trip_candidates' round order."""
	# An empty setting ([] or {}) is disabled, as in trip_candidates
	setting_families = defaultdict(list)  # (setting, pass) -> families
	for step in (settings["exclude_stops"] or {"steps": []})["steps"]:
		setting_families["exclude_stops", step.get("pass", 1)] += [(f"exclude {step['stops_per_round']} stop(s)", "stops:")] * step["rounds"]
	for step in (settings["exclude_routes"] or {"steps": []})["steps"]:
		setting_families["exclude_routes", step.get("pass", 1)] += [(f"exclude {step['routes_per_round']} route(s)", "routes:")] * step["rounds"]
	setting_families["fixed_costs", 1] = [(f"fixed costs {i}", "fixed costs:") for i, _ in enumerate(settings["fixed_costs"], start=1)]
	setting_families["random_costs", 1] = [("random costs", "costs:")] * (settings["random_costs"] or {"rounds": 0})["rounds"]
	setting_families["only_modes", 1] = [(f"only {'+'.join(modes)}", "only modes:") for modes in settings["only_modes"]]
	for chain, rounds in (settings["exclude_targeted"] or {}).items():
		setting_families["exclude_targeted", 1] += [(f"targeted {chain}", f"targeted {chain}:")] * rounds
	return [("base query", "base query")] + [family for setting_pass in round_order(settings) for family in setting_families[setting_pass]]


def round_labels(settings):
	"""DataFrame per search_round: family, label ("<round> <family> #<n in family>"), prefix."""
	rows, seen = [], {}
	for search_round, (family, prefix) in enumerate(round_families(settings)):
		seen[family] = seen.get(family, 0) + 1
		rows.append(dict(search_round=search_round, family=family, prefix=prefix,
			label=f"{search_round} {family} #{seen[family]}"))
	return pd.DataFrame(rows).set_index("search_round")


def alternatives(choice_sets):
	"""One row per alternative (chosen dropped): search_round, search_variation and the gaps of GAPS."""
	itineraries = choice_sets.drop_duplicates(["TurId", "alt_id"]).copy()
	itineraries["start"] = pd.to_datetime(itineraries["start_trip"], utc=True, format="ISO8601")
	itineraries["duration"] = pd.to_datetime(itineraries["end_trip"], utc=True, format="ISO8601") - itineraries["start"]
	chosen = itineraries[itineraries["alt_id"] == 0].set_index("TurId")
	alts = itineraries[itineraries["alt_id"] != 0].astype({"search_round": int})
	alts["dep_gap_min"] = (alts["start"] - alts["TurId"].map(chosen["start"])).dt.total_seconds() / 60
	chosen_duration = alts["TurId"].map(chosen["duration"])
	alts["duration_diff_min"] = (alts["duration"] - chosen_duration).dt.total_seconds() / 60
	alts["duration_ratio"] = alts["duration"] / chosen_duration.where(chosen_duration > pd.Timedelta(0))
	return alts[["TurId", "alt_id", "search_round", "search_variation", *GAPS]]


def contribution(alts, covered, n_trips, group):
	"""Per group (Series search_round -> group) as the module docstring describes; covered: column -> per-trip round."""
	alts = alts.assign(group=alts["search_round"].map(group))
	result = pd.DataFrame(index=pd.Index(list(dict.fromkeys(group)), name="group"))
	result["trips_with_alternatives"] = alts.groupby("group")["TurId"].nunique()
	result["alternatives"] = alts.groupby("group").size()
	total = {"trips_with_alternatives": alts["TurId"].nunique(), "alternatives": len(alts)}
	for column, rounds in covered.items():
		result[column] = rounds.dropna().astype(int).map(group).value_counts()
		total[column] = rounds.notna().sum()
	counts = list(result.columns)
	result[counts] = result[counts].fillna(0)
	by_group = alts.groupby("group")
	for column, (_, _, _, decimals) in GAPS.items():
		for p in PERCENTILES:
			result[f"{column}_p{p}"] = by_group[column].quantile(p / 100).round(decimals)
	total = pd.DataFrame([total], index=pd.Index([f"all ({n_trips} trips)"], name="group"))
	return pd.concat([total.reindex(columns=result.columns), result]).astype(dict.fromkeys(counts, "Int64")).reset_index()


def plot(alts, labels, by_round, path):
	"""Per round: covered trips (if known) and alternatives, then box plots (p10-p90 whiskers) of their gaps."""
	rounds = by_round.iloc[1:].reset_index(drop=True)
	bar_columns = [(column, title) for column, title in [("covered", "Trips covered"),
		("covered_routes", "Trips covered incl. same routes"), ("alternatives", "Alternatives")] if column in rounds]
	y = list(range(len(rounds)))[::-1]
	n_panels = len(bar_columns) + len(GAPS)
	fig, axes = plt.subplots(1, n_panels, figsize=(4.5 * n_panels, 0.28 * len(rounds) + 1.5), sharey=True)
	for ax, (column, title) in zip(axes, bar_columns):
		ax.barh(y, rounds[column], height=0.7, color=BLUE)
		ax.set_title(title, color=INK, loc="left")
	for ax, (column, (title, reference, log, _)) in zip(axes[len(bar_columns):], GAPS.items()):
		data = [alts.loc[alts["search_round"] == search_round, column].dropna().to_numpy() for search_round in labels.index]
		ax.boxplot(data, positions=y, orientation="horizontal", whis=(10, 90), showfliers=False, widths=0.6,
			patch_artist=True, boxprops=dict(facecolor=LIGHT_BLUE, edgecolor=BLUE),
			medianprops=dict(color=INK), whiskerprops=dict(color=MUTED), capprops=dict(color=MUTED))
		if log:
			ax.set_xscale("log", base=2)
			ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda x, _: f"{x:g}×"))
			ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
		ax.axvline(reference, color=MUTED, lw=0.8)
		ax.set_title(title, color=INK, loc="left")
	for ax in axes:
		ax.grid(axis="x", color=GRID, lw=0.6)
		ax.set_axisbelow(True)
		ax.spines[["top", "right"]].set_visible(False)
		ax.tick_params(colors=MUTED, labelcolor=INK)
	axes[0].set_yticks(y, labels["label"])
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
	labels = round_labels(config["choice_set"])

	alts = alternatives(choice_sets)
	if not all(map(str.startswith, alts["search_variation"], alts["search_round"].map(labels["prefix"]))):
		raise ValueError("search_variation doesn't match round_families: trip_candidates' round order changed?")
	covered = {}
	if "coverage_round" in choice_sets:
		covered["covered"] = choice_sets.drop_duplicates("TurId").set_index("TurId")["coverage_round"]
		# Uncovered trips: the lowest alt_id (best score) with the chosen's routes
		same_routes = choice_sets[choice_sets["route_group"].eq(0) & choice_sets["alt_id"].ne(0)].sort_values("alt_id")
		covered["covered_routes"] = covered["covered"].fillna(
			same_routes.drop_duplicates("TurId").set_index("TurId")["search_round"])
	elif args.choice_set == "public":
		print("No coverage_round column (run before it was added): no covered counts")
	n_trips = choice_sets["TurId"].nunique()

	prefix = f"query_contribution_{args.choice_set}"
	by_round = contribution(alts, covered, n_trips, labels["label"])
	by_family = contribution(alts, covered, n_trips, labels["family"])
	by_round.to_csv(run_dir / f"{prefix}_by_round.csv", index=False)
	by_family.to_csv(run_dir / f"{prefix}_by_family.csv", index=False)
	plot(alts, labels, by_round, run_dir / f"{prefix}.png")
	with pd.option_context("display.width", 250, "display.max_columns", None):
		print(by_family.to_string(index=False))
	print(f"Wrote {prefix}_by_round.csv, {prefix}_by_family.csv and {prefix}.png to {run_dir}")


if __name__ == "__main__":
	main()
