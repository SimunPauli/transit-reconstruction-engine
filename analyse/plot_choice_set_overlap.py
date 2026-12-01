"""
Every alternative of a trip's choice set on one map, one page per trip, to spot counter-intuitive itineraries
and see how much the alternatives overlap. A line is as thick as the number of alternatives (chosen included)
passing there: counted per grid cell (CELL_M, or coarser on large maps), so alternatives that share only a
stretch, e.g. one train leg reached by different feeders, are thick there and thin apart. Lines are
coloured by mode, the chosen drawn thin on top. Below the map a timeline of all alternatives, in alt_id
order, labelled with duration (× the fastest), transfers and the search round that found it. Two choice sets
of a trip (e.g. other settings) side by side: same extent, time axis and line width scale, each marking the
alternatives the other lacks.

Used from plot_choice_set_overlap.ipynb (load_choice_sets once, then plot_trip per TurId) and
../choice_set_check/debug_choice_set.ipynb (config.json vs OVERRIDES).
"""
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D

import plot_choice_sets as plots  # first: sets the working directory and sys.path for src
import choice_set_coverage as coverage
from src.config_loader import load_config
from pt_network_simulation.otp.client import STREET_MODES
from pt_network_simulation.choice_set.generate_alternatives import _itinerary_keys

CELL_M = 20  # overlap grid cell, ground m
CELLS_ACROSS = 1500  # at most this many cells across the map: coarser cells on large maps
MIN_LW, MAX_LW = 0.8, 14  # line width of 1 and of all alternatives
CHOSEN_LINE = {"color": "magenta", "lw": 1.2, "zorder": 5}
MAP_SIZE_IN = 12
TIMELINE_ROW_IN = 0.3
ONLY_HERE_COLOR = "#c0392b"  # timeline label of an alternative the other choice set lacks


def _densify(x, y, step):
	"""Points along the polyline x, y at most step apart."""
	along = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
	at = np.append(np.arange(0, along[-1], step), along[-1])
	return np.interp(at, along, x), np.interp(at, along, y)


def overlap_runs(trip, extent):
	"""
	Each leg with geometry as (alt_id, mode, runs): its polyline cut where the overlap count changes, a run
	being (points, count). count: alternatives with a point in both ends' grid cells.
	"""
	x0, x1, y0, y1 = extent
	# Web Mercator stretches ground distance by 1 / cos(latitude)
	stretch = 1 / np.cos(2 * np.arctan(np.exp((y0 + y1) / 2 / plots.EARTH_RADIUS_M)) - np.pi / 2)
	cell = max(CELL_M * stretch, (x1 - x0) / CELLS_ACROSS)
	legs = []
	for leg in trip.sort_values(["alt_id", "leg_id"]).to_dict("records"):
		points = coverage.leg_points(leg["leg_geometry"])
		if len(points) < 2:
			continue
		x, y = _densify(*plots._mercator(points), cell / 4)
		cells = list(zip((x // cell).astype(int), (y // cell).astype(int)))
		legs.append((leg["alt_id"], leg["mode"], x, y, cells))
	alts_in = defaultdict(set)
	for alt_id, _, _, _, cells in legs:
		for c in cells:
			alts_in[c].add(alt_id)

	result = []
	for alt_id, mode, x, y, cells in legs:
		counts = np.array([len(alts_in[c]) for c in cells])
		counts = np.minimum(counts[:-1], counts[1:])  # per segment: no bump where lines only cross
		cuts = np.flatnonzero(np.diff(counts)) + 1
		runs = [(np.column_stack([x[start:end + 1], y[start:end + 1]]), counts[start])
			for start, end in zip([0, *cuts], [*cuts, len(counts)])]
		result.append((alt_id, mode, runs))
	return result


def _width(count, n):
	return MIN_LW + (MAX_LW - MIN_LW) * (count - 1) / max(n - 1, 1)


def plot_overlap_map(ax, trip, extent, n):
	"""
	All alternatives' legs, as thick as their overlap (n alternatives: the thickest), coloured by mode; the
	chosen thin on top; transit stops named.
	"""
	runs = [(points, count, plots.MODE_COLORS.get(mode, plots.OTHER_MODE_COLOR))
		for _, mode, leg_runs in overlap_runs(trip, extent) for points, count in leg_runs]
	runs.sort(key=lambda run: -run[1])  # thick underneath
	ax.add_collection(LineCollection([points for points, _, _ in runs], colors=[color for _, _, color in runs],
		linewidths=[_width(count, n) for _, count, _ in runs], capstyle="round", joinstyle="round", alpha=0.85, zorder=2))

	stops = {}
	for leg in trip.sort_values(["alt_id", "leg_id"]).to_dict("records"):
		points = coverage.leg_points(leg["leg_geometry"])
		if not points:
			continue
		x, y = plots._mercator(points)
		if leg["alt_id"] == 0:
			ax.plot(x, y, **CHOSEN_LINE)
		if leg["mode"] not in STREET_MODES:
			stops.setdefault(leg["from"], (x[0], y[0]))
			stops.setdefault(leg["to"], (x[-1], y[-1]))
	for name, (x, y) in stops.items():
		ax.plot(x, y, "o", ms=4, mfc="white", mec="black", zorder=6)
		ax.annotate(name, (x, y), xytext=(4, 4), textcoords="offset points", fontsize=6, zorder=7)

	ends = [coverage.leg_points(geometry) for geometry in trip.sort_values(["alt_id", "leg_id"])["leg_geometry"]]
	ends = [points for points in ends if points]
	if ends:
		x, y = plots._mercator([ends[0][0], ends[-1][-1]])  # the first alternative's origin and destination
		ax.plot(x[0], y[0], "^", ms=12, color="green", zorder=8)
		ax.plot(x[1], y[1], "s", ms=11, color="red", zorder=8)
	ax.set_aspect("equal")
	ax.set_xlim(extent[:2])
	ax.set_ylim(extent[2:])
	plots.add_osm_background(ax)
	ax.set_xticks([])
	ax.set_yticks([])
	ax.legend(handles=[
		Line2D([], [], color="black", lw=_width(1, n), label="1 alternative"),
		*([Line2D([], [], color="black", lw=_width((n + 1) // 2, n), label=f"{(n + 1) // 2} alternatives")] if n > 2 else []),
		*([Line2D([], [], color="black", lw=_width(n, n), label=f"{n} alternatives")] if n > 1 else []),
		Line2D([], [], **{k: v for k, v in CHOSEN_LINE.items() if k != "zorder"}, label="chosen"),
		Line2D([], [], marker="^", color="green", ls="", label="origin"),
		Line2D([], [], marker="s", color="red", ls="", label="destination"),
	], loc="upper left", fontsize=8, framealpha=0.9)


def timeline_labels(trip):
	"""alt_id -> timeline label: duration (× the fastest), transfers and the search round's kind."""
	alts = trip.groupby("alt_id")[["start_trip", "end_trip", "search_variation"]].first()
	duration = (pd.to_datetime(alts["end_trip"], utc=True) - pd.to_datetime(alts["start_trip"], utc=True)).dt.total_seconds() / 60
	transfers = ((~trip["mode"].isin(STREET_MODES)).groupby(trip["alt_id"]).sum() - 1).clip(lower=0)
	found_by = alts["search_variation"].fillna("").astype(str).str.split(":").str[0]
	return {alt_id: f"{'chosen' if alt_id == 0 else f'alt {alt_id}'}: {duration[alt_id]:.0f} min "
		f"(×{duration[alt_id] / duration.min():.1f}), {transfers[alt_id]} tr."
		+ (f" · {found_by[alt_id]}" if alt_id != 0 else "") for alt_id in alts.index}


def load_choice_sets(run_dir=None):
	"""The choice-set run's public_choice_set_file; without run_dir the newest run, as choice_set_coverage.py."""
	run_dir = Path(run_dir).expanduser() if run_dir else coverage.newest_choice_set_run(load_config())
	run_config = load_config(run_dir / "config.json")
	print(f"Choice-set run: {run_dir}")
	return pd.read_csv(run_dir / run_config["choice_set"]["paths"]["public_choice_set_file"])


def only_here(trips, key_columns):
	"""Per panel title, the alt_ids whose alternative key (key_columns) no other panel's alternatives have."""
	keys = {title: _itinerary_keys(trip.rename(columns={"alt_id": "iteration_id"}), key_columns) for title, trip in trips.items()}
	return {title: {alt_id for alt_id, key in own.items()
		if not any(key in set(other.values()) for other_title, other in keys.items() if other_title != title)}
		for title, own in keys.items()}


def plot_trip(trips, tur_id, key_columns=None):
	"""
	tur_id's page: per panel (title -> that trip's choice-set legs) its overlap map over its timeline, side by
	side at the same extent, time axis and line width scale. With several panels and key_columns, each
	timeline marks the alternatives no other panel has.
	"""
	if any(trip.empty for trip in trips.values()):
		raise KeyError(f"TurId {tur_id} not in every choice set")
	labels = {title: timeline_labels(trip) for title, trip in trips.items()}
	only = only_here(trips, key_columns) if key_columns and len(trips) > 1 else {}
	for title, alt_ids in only.items():
		labels[title] = {alt_id: label + (" · only here" if alt_id in alt_ids else "") for alt_id, label in labels[title].items()}
	every = pd.concat(trips.values())
	extent = plots.map_extent(every, every["alt_id"].unique())
	rows = max(len(shown) for shown in labels.values())
	timeline_in = max(3, TIMELINE_ROW_IN * rows) + 1
	fig = plt.figure(figsize=(MAP_SIZE_IN * len(trips), MAP_SIZE_IN + timeline_in), layout="constrained")
	grid = fig.add_gridspec(2, len(trips), height_ratios=[MAP_SIZE_IN, timeline_in])
	timeline = None
	for column, (title, trip) in enumerate(trips.items()):
		shown, first = labels[title], trip.iloc[0]
		heading = (f"{title} · {len(shown) - 1} alternatives besides the chosen"
			+ (f", {len(only[title])} only here" if title in only else "") + f" · coverage {first.get('coverage', '-')}")
		if extent:
			plot_overlap_map(map_ax := fig.add_subplot(grid[0, column]), trip, extent, rows)
			map_ax.set_title(heading, fontsize=12)
		timeline = fig.add_subplot(grid[1, column], sharex=timeline)
		plots.plot_timeline(timeline, trip, shown, None)
		timeline.set_ylim(rows - 0.5, -0.5)  # same row height in every panel
		for tick, alt_id in zip(timeline.get_yticklabels(), shown):
			if alt_id in only.get(title, ()):
				tick.set(color=ONLY_HERE_COLOR, fontweight="bold")
	first = next(iter(trips.values())).iloc[0]
	outcome = next((name for name in ["trip_found", "trip_near_route"] if first.get(name) == 1), None)
	fig.suptitle(f"TurId {tur_id}" + (f" · {outcome}" if outcome else ""), fontsize=14)
	return fig
