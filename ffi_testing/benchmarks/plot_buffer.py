"""Line plot of a benchmark_buffer.py run: how long each method takes to push all N requests onto a queue
(top row) and pop them all off (bottom row), for every input size N and every way of calling the queue.

Completion time = median ns per request x N, i.e. the time for the whole push (or pop) of the list.

  python benchmarks/plot_buffer.py benchmarks/results/<run folder>
writes completion_time.png and completion_time.svg into the run folder. Needs matplotlib (only this script).
"""
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.ticker import FuncFormatter

# One color and marker per method, the same in every panel (validated categorical slots 1-4)
METHODS = {
    "deque": ("Python deque", "#257de0", "o"),
    "rust": ("Rust queue, tuples", "#f47230", "s"),
    "rust_buffer": ("Rust queue, buffers", "#00b894", "^"),
    "rust_unsafe_buffer": ("Rust queue, unsafe buffers", "#f2a600", "D"),
}
TEXT, SECONDARY, GRID = "#191919", "#666666", "#e6e6e6"
OPERATIONS = {"enqueue": "Push all N (enqueue)", "dequeue": "Pop all N (dequeue)"}


def read_summary(run: Path) -> list[dict[str, str]]:
    with (run / "summary.csv").open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def call_styles(summary: list[dict[str, str]]) -> list[tuple[str, int | None]]:
    """Panel columns: one call per request, then each batch size, then the whole list as one batch."""
    batch_sizes = sorted({int(row["batch_size"]) for row in summary if row["mode"].endswith("_batch")})
    sizes = {int(row["queue_size"]) for row in summary}
    fixed = [size for size in batch_sizes if size not in sizes]  # sizes equal to N are the "whole list" column
    return [("1 call per request", None), *((f"Batches of {size}", size) for size in fixed), ("1 batch (whole list)", 0)]


def points(summary: list[dict[str, str]], method: str, operation: str, batch: int | None) -> tuple[list[int], list[float]]:
    """(N values, completion time in microseconds) for one line."""
    mode = f"{method}_single" if batch is None else f"{method}_batch"
    xs, ys = [], []
    for size in sorted({int(row["queue_size"]) for row in summary}):
        wanted = 1 if batch is None else (size if batch == 0 else min(batch, size))  # batches are capped at N
        for row in summary:
            if (row["mode"], row["operation"], int(row["queue_size"]), int(row["batch_size"])) == (mode, operation, size, wanted):
                xs.append(size)
                ys.append(float(row["median_ns_per_request"]) * size / 1000)
    return xs, ys


def style(ax: Axes) -> None:
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.grid(True, axis="y", which="major", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(SECONDARY)
    ax.tick_params(colors=SECONDARY, labelsize=8)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}"))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,g}"))


def plot(run: Path) -> Path:
    summary = read_summary(run)
    columns = call_styles(summary)
    figure, axes = plt.subplots(len(OPERATIONS), len(columns), figsize=(2.6 * len(columns), 6.2),
                                sharex=True, sharey="row", squeeze=False)
    for row_index, (operation, operation_label) in enumerate(OPERATIONS.items()):
        for column_index, (title, batch) in enumerate(columns):
            ax = axes[row_index][column_index]
            style(ax)
            for method, (label, color, marker) in METHODS.items():
                xs, ys = points(summary, method, operation, batch)
                ax.plot(xs, ys, color=color, linewidth=1.6, marker=marker, markersize=5.5,
                        markeredgecolor="white", markeredgewidth=1.2, label=label)
            if row_index == 0:
                ax.set_title(title, fontsize=10, color=TEXT)
            if column_index == 0:
                ax.set_ylabel(f"{operation_label}\ncompletion time (µs)", fontsize=9, color=TEXT)
            if row_index == len(OPERATIONS) - 1:
                ax.set_xlabel("Requests (N)", fontsize=9, color=TEXT)
    handles, labels = axes[0][0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="upper center", ncol=len(METHODS), frameon=False, fontsize=10,
                  bbox_to_anchor=(0.5, 1.0))
    figure.suptitle("Time to push / pop a list of N requests (median; lower is faster; both axes log scale)",
                    fontsize=12, color=TEXT, y=1.06)
    figure.text(0.5, -0.03, "Batch sizes larger than N are capped at N. "
                "Buffers = numpy uint64 arrays read and written by Rust directly. Unsafe buffers skip the dtype check\n"
                "and PyO3's heap allocation; their one-request calls pass a row number instead of a one-row view.",
                ha="center", fontsize=8, color=SECONDARY)
    figure.tight_layout()
    output = run / "completion_time.png"
    figure.savefig(output, dpi=160, bbox_inches="tight", facecolor="white")
    figure.savefig(output.with_suffix(".svg"), bbox_inches="tight", facecolor="white")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path, help="A benchmark_buffer.py output folder (with summary.csv)")
    print(f"Saved {plot(parser.parse_args().run)}")


if __name__ == "__main__":
    main()
