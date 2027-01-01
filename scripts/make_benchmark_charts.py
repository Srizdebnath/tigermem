#!/usr/bin/env python3
"""Generate the README benchmark charts (static SVG) from real benchmark JSON.

Feeds (both produced by ``scripts/benchmark_savanna.py --json``):
  1. a local SQLiteStore run (``--sqlite``)
  2. a live TigerGraph Savanna Cloud run

Outputs two dependency-free SVG files into ``docs/images/``:
  - ``benchmark-throughput.svg``  (nodes/sec, edges/sec, log scale)
  - ``benchmark-latency.svg``     (single/two-hop p50/p95, log scale)

Usage:
    .venv/bin/python scripts/benchmark_savanna.py --sqlite --json > /tmp/tigermem-sqlite.json
    set -a && source .env && set +a
    .venv/bin/python scripts/benchmark_savanna.py --json > /tmp/tigermem-savanna.json
    .venv/bin/python scripts/make_benchmark_charts.py \
        /tmp/tigermem-sqlite.json /tmp/tigermem-savanna.json docs/images/
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

# Validated 2-slot categorical palette (dataviz reference defaults, light mode):
# blue #257de0 + orange #f47230 pass all gates; orange sits below 3:1 contrast
# on white, so every bar carries a direct value label (relief rule).
SERIES_COLORS = ("#257de0", "#f47230")
SERIES_NAMES = ("SQLiteStore (local)", "TigerGraph (Savanna Cloud)")
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e5e5e5"
SURFACE = "#ffffff"


def _fmt_value(value: float) -> str:
    if value >= 1000:
        return f"{value:,.0f}"
    if value >= 10:
        return f"{value:,.1f}".rstrip("0").rstrip(".")
    if value >= 1:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _fmt_axis(value: float) -> str:
    if value >= 1000:
        return f"{value:,.0f}"
    if value >= 1:
        return f"{value:.0f}"
    return f"{value:g}"


def _bar_path(x: float, y_top: float, width: float, y_bottom: float, radius: float = 4.0) -> str:
    r = min(radius, (y_bottom - y_top) / 2, width / 2)
    return (
        f"M {x:.1f} {y_bottom:.1f} "
        f"L {x:.1f} {y_top + r:.1f} "
        f"Q {x:.1f} {y_top:.1f} {x + r:.1f} {y_top:.1f} "
        f"L {x + width - r:.1f} {y_top:.1f} "
        f"Q {x + width:.1f} {y_top:.1f} {x + width:.1f} {y_top + r:.1f} "
        f"L {x + width:.1f} {y_bottom:.1f} Z"
    )


class _LogAxis:
    """Vertical log-scale axis helper mapping values to pixel y positions."""

    def __init__(self, values: list[float], y_top: float, y_bottom: float) -> None:
        finite = [v for v in values if v > 0]
        if not finite:
            finite = [1.0]
        self.lo = 10.0 ** math.floor(math.log10(min(finite)))
        self.hi = 10.0 ** math.ceil(math.log10(max(finite)))
        if self.hi == self.lo:
            self.hi = self.lo * 10
        self.y_top = y_top
        self.y_bottom = y_bottom

    def y(self, value: float) -> float:
        span = math.log10(self.hi) - math.log10(self.lo)
        frac = (math.log10(max(value, self.lo)) - math.log10(self.lo)) / span
        return self.y_bottom - frac * (self.y_bottom - self.y_top)

    def ticks(self) -> list[float]:
        ticks: list[float] = []
        power = math.log10(self.lo)
        while power <= math.log10(self.hi) + 1e-9:
            ticks.append(10.0**power)
            power += 1
        return ticks


def _legend(svg_parts: list[str], x: float, y: float) -> None:
    for i, (color, name) in enumerate(zip(SERIES_COLORS, SERIES_NAMES)):
        lx = x + i * 220
        svg_parts.append(
            f'<rect x="{lx}" y="{y - 9}" width="12" height="12" rx="2" fill="{color}"/>'
            f'<text x="{lx + 18}" y="{y + 1}" font-size="13" fill="{TEXT_PRIMARY}">{name}</text>'
        )


def _grouped_bar_panel(
    svg_parts: list[str],
    *,
    x0: float,
    width: float,
    y_top: float,
    y_bottom: float,
    title: str,
    groups: list[tuple[str, float, float]],
    unit: str,
    axis_label: str,
) -> None:
    """Draw one panel: title, log grid, and 2 bars per group with direct labels."""
    values = [v for _, a, b in groups for v in (a, b)]
    axis = _LogAxis(values, y_top, y_bottom)

    svg_parts.append(
        f'<text x="{x0 + width / 2:.0f}" y="{y_top - 26:.0f}" font-size="15" font-weight="600" '
        f'fill="{TEXT_PRIMARY}" text-anchor="middle">{title}</text>'
    )

    # Grid + tick labels (recessive).
    for tick in axis.ticks():
        ty = axis.y(tick)
        svg_parts.append(
            f'<line x1="{x0:.0f}" y1="{ty:.1f}" x2="{x0 + width:.0f}" y2="{ty:.1f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
            f'<text x="{x0 - 8:.0f}" y="{ty + 4:.1f}" font-size="11" fill="{TEXT_SECONDARY}" '
            f'text-anchor="end">{_fmt_axis(tick)}</text>'
        )
    svg_parts.append(
        f'<text x="{x0 - 44:.0f}" y="{(y_top + y_bottom) / 2:.0f}" font-size="11" fill="{TEXT_SECONDARY}" '
        f'text-anchor="middle" transform="rotate(-90 {x0 - 44:.0f} {(y_top + y_bottom) / 2:.0f})">'
        f"{axis_label}</text>"
    )

    n_groups = len(groups)
    slot = width / n_groups
    bar_w = min(56.0, (slot - 24) / 2)  # 2px+ surface gap between adjacent bars
    for gi, (label, va, vb) in enumerate(groups):
        gx = x0 + gi * slot + (slot - 2 * bar_w - 2) / 2
        for bi, (value, color) in enumerate(((va, SERIES_COLORS[0]), (vb, SERIES_COLORS[1]))):
            bx = gx + bi * (bar_w + 2)
            yv = axis.y(value)
            svg_parts.append(
                f'<path d="{_bar_path(bx, yv, bar_w, y_bottom)}" fill="{color}"/>'
            )
            svg_parts.append(
                f'<text x="{bx + bar_w / 2:.0f}" y="{yv - 8:.0f}" font-size="12" font-weight="600" '
                f'fill="{TEXT_PRIMARY}" text-anchor="middle">{_fmt_value(value)}{unit}</text>'
            )
        svg_parts.append(
            f'<text x="{x0 + gi * slot + slot / 2:.0f}" y="{y_bottom + 20:.0f}" font-size="12" '
            f'fill="{TEXT_SECONDARY}" text-anchor="middle">{label}</text>'
        )


def chart_throughput(results: list[dict[str, Any]]) -> str:
    width, height = 760, 360
    y_top, y_bottom = 90, 280
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
        f'<text x="40" y="34" font-size="19" font-weight="700" fill="{TEXT_PRIMARY}">'
        f"Ingest throughput (log scale)</text>",
        f'<text x="40" y="56" font-size="13" fill="{TEXT_SECONDARY}">'
        f"Same workload: {_ingest_summary(results)}</text>",
    ]
    _legend(parts, 40, 74)
    node_groups = [
        ("SQLiteStore", results[0]["ingest"]["nodes_per_sec"], results[1]["ingest"]["nodes_per_sec"]),
    ]
    edge_groups = [
        ("SQLiteStore", results[0]["ingest"]["edges_per_sec"], results[1]["ingest"]["edges_per_sec"]),
    ]
    panel_w = 300
    _grouped_bar_panel(
        parts,
        x0=100,
        width=panel_w,
        y_top=y_top,
        y_bottom=y_bottom,
        title="Nodes per second",
        groups=[("upsert_nodes", a, b) for _, a, b in node_groups],
        unit="/s",
        axis_label="nodes / sec",
    )
    _grouped_bar_panel(
        parts,
        x0=100 + panel_w + 100,
        width=panel_w,
        y_top=y_top,
        y_bottom=y_bottom,
        title="Edges per second",
        groups=[("create_edges", a, b) for _, a, b in edge_groups],
        unit="/s",
        axis_label="edges / sec",
    )
    parts.append(
        f'<text x="40" y="{height - 16}" font-size="11" fill="{TEXT_SECONDARY}">'
        f"Bars: SQLiteStore (blue) vs TigerGraph Savanna Cloud (orange). Direct labels give exact values.</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)


def chart_latency(results: list[dict[str, Any]]) -> str:
    width, height = 760, 360
    y_top, y_bottom = 90, 280
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
        f'<text x="40" y="34" font-size="19" font-weight="700" fill="{TEXT_PRIMARY}">'
        f"Retrieval latency (ms, log scale)</text>",
        f'<text x="40" y="56" font-size="13" fill="{TEXT_SECONDARY}">'
        f"child_nodes traversal, {_queries_summary(results)}</text>",
    ]
    _legend(parts, 40, 74)
    s, t = results[0], results[1]
    groups = [
        ("1-hop p50", s["retrieval_single_hop_ms"]["p50"], t["retrieval_single_hop_ms"]["p50"]),
        ("1-hop p95", s["retrieval_single_hop_ms"]["p95"], t["retrieval_single_hop_ms"]["p95"]),
        ("2-hop p50", s["retrieval_two_hop_ms"]["p50"], t["retrieval_two_hop_ms"]["p50"]),
        ("2-hop p95", s["retrieval_two_hop_ms"]["p95"], t["retrieval_two_hop_ms"]["p95"]),
    ]
    _grouped_bar_panel(
        parts,
        x0=110,
        width=580,
        y_top=y_top,
        y_bottom=y_bottom,
        title="Single-hop vs two-hop, p50/p95",
        groups=groups,
        unit=" ms",
        axis_label="milliseconds",
    )
    parts.append(
        f'<text x="40" y="{height - 16}" font-size="11" fill="{TEXT_SECONDARY}">'
        f"Bars: SQLiteStore (blue) vs TigerGraph Savanna Cloud (orange). Direct labels give exact values.</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)


def _ingest_summary(results: list[dict[str, Any]]) -> str:
    ing = results[0]["ingest"]
    return f"{ing['nodes']} nodes / {ing['edges']} edges, batched upserts"


def _queries_summary(results: list[dict[str, Any]]) -> str:
    return f"{results[0]['retrieval_single_hop_ms']['queries']} queries per hop tier"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sqlite_json", type=Path, help="JSON output of benchmark_savanna.py --sqlite --json")
    parser.add_argument("savanna_json", type=Path, help="JSON output of benchmark_savanna.py --json (live)")
    parser.add_argument("out_dir", type=Path, help="Directory to write the SVG charts into")
    args = parser.parse_args(argv)

    results = [json.loads(p.read_text()) for p in (args.sqlite_json, args.savanna_json)]
    for r in results:
        if "ingest" not in r or "retrieval_single_hop_ms" not in r:
            raise SystemExit(f"Benchmark JSON {r!r} is missing expected keys.")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    throughput_path = args.out_dir / "benchmark-throughput.svg"
    latency_path = args.out_dir / "benchmark-latency.svg"
    throughput_path.write_text(chart_throughput(results))
    latency_path.write_text(chart_latency(results))
    print(f"wrote {throughput_path}")
    print(f"wrote {latency_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())