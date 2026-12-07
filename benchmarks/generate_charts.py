#!/usr/bin/env python3
"""Genera i grafici comparativi Baseline (Fase 0) vs Finale (Fase 5) dai CSV dei benchmark.

Legge direttamente i file già prodotti da ``benchmarks/run_baseline.py`` (non riesegue
alcun benchmark) e salva i grafici in PNG (300 dpi) e SVG pronti per le slide e la tesina.

Uso tipico:
    .venv/bin/python benchmarks/generate_charts.py
    .venv/bin/python benchmarks/generate_charts.py --theme dark --transparent
"""

from __future__ import annotations

import argparse
import csv
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = REPO_ROOT / "benchmarks" / "results" / "baseline_20261116_1218"
DEFAULT_FINAL = REPO_ROOT / "benchmarks" / "results" / "fase_5_finale"
DEFAULT_OUT = REPO_ROOT / "benchmarks" / "charts"


# Palette sobria e leggibile (accessibile daltonismo)
PALETTE_LIGHT = {
    "bg": "#FFFFFF",
    "fg": "#1F2937",
    "muted": "#4B5563",
    "grid": "#E5E7EB",
    "f0": "#94A3B8",        # grigio-blu per Baseline Fase 0
    "f5": "#2563EB",        # blu intenso per Fase 5
    "f5_kdf": "#F59E0B",    # ambra per KDF scrypt (costo voluto)
    "bzip2": "#10B981",     # verde smeraldo per bzip2 -9
    "accent": "#DC2626",    # rosso per annotazioni di rilievo
}

PALETTE_DARK = {
    "bg": "#0F172A",
    "fg": "#F8FAFC",
    "muted": "#CBD5E1",
    "grid": "#334155",
    "f0": "#64748B",
    "f5": "#3B82F6",
    "f5_kdf": "#FBBF24",
    "bzip2": "#34D399",
    "accent": "#F87171",
}


def load_summary(dir_path: Path, coder: str) -> dict[tuple[str, str], dict[str, str]]:
    """Carica summary.csv filtrato per codificatore e stato ok."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    with (dir_path / "summary.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["coder"] == coder and row["status"] == "ok":
                out[(row["corpus"], row["file"])] = row
    return out


def load_all_files(dir_path: Path, coder: str) -> list[dict[str, str]]:
    """Carica tutte le righe di summary.csv per un codificatore (inclusi unsupported)."""
    with (dir_path / "summary.csv").open(newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["coder"] == coder]


def load_phase_medians(
    dir_path: Path, files: set[tuple[str, str]]
) -> dict[tuple[str, str], float]:
    """Calcola la somma sui file delle mediane (run non-warmup) per ogni (step, phase)."""
    by_key: dict[tuple[tuple[str, str], str, str], list[float]] = defaultdict(list)
    with (dir_path / "phases.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["coder"] != "sbwt-huffman" or row["warmup"] != "0":
                continue
            fkey = (row["corpus"], row["file"])
            if fkey in files:
                by_key[(fkey, row["step"], row["phase"])].append(float(row["seconds"]))

    totals: dict[tuple[str, str], float] = defaultdict(float)
    for (_, step, phase), values in by_key.items():
        totals[(step, phase)] += statistics.median(values)
    return dict(totals)


def load_max_rss_mb(
    dir_path: Path, files: set[tuple[str, str]], col: str
) -> float:
    """Picco massimo RSS (in MB decimali da KB) tra le run non-warmup sui file indicati."""
    by_file: dict[tuple[str, str], list[int]] = defaultdict(list)
    with (dir_path / "results.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if (
                row["coder"] == "sbwt-huffman"
                and row["warmup"] == "0"
                and row["status"] == "ok"
            ):
                fkey = (row["corpus"], row["file"])
                if fkey in files:
                    by_file[fkey].append(int(row[col]))
    max_kb = max(max(vals) for vals in by_file.values())
    return max_kb / 1000.0


def configure_style(palette: dict[str, str]) -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10.5,
            "axes.titlesize": 12.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 10.5,
            "axes.edgecolor": palette["grid"],
            "axes.facecolor": palette["bg"],
            "figure.facecolor": palette["bg"],
            "text.color": palette["fg"],
            "axes.labelcolor": palette["fg"],
            "xtick.color": palette["fg"],
            "ytick.color": palette["fg"],
            "grid.color": palette["grid"],
            "grid.linestyle": "--",
            "grid.alpha": 0.8,
            "legend.frameon": False,
        }
    )


def style_axes(ax: plt.Axes, grid_axis: str = "y") -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis=grid_axis, zorder=0)
    ax.set_axisbelow(True)


def save_figure(
    fig: plt.Figure,
    out_dir: Path,
    stem: str,
    formats: list[str],
    transparent: bool,
) -> list[Path]:
    saved: list[Path] = []
    for fmt in formats:
        path = out_dir / f"{stem}.{fmt}"
        fig.savefig(
            path,
            dpi=300,
            bbox_inches="tight",
            transparent=transparent,
            facecolor="none" if transparent else fig.get_facecolor(),
        )
        saved.append(path)
    plt.close(fig)
    return saved


def chart_compressed_size(
    b_huff: dict,
    f5_huff: dict,
    bz: dict,
    files_17: list[tuple[str, str]],
    files_20: list[tuple[str, str]],
    palette: dict[str, str],
) -> plt.Figure:
    """Grafico 1: Dimensione compressa totale (17 testi e 20 file) + bpb su file campione."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.0), gridspec_kw={"width_ratios": [1.0, 1.25]})

    # --- Pannello sinistro: Dimensione compressa totale (MB) ---
    groups = ["17 file di testo\n(3,46 MB orig.)", "20 file supportati\n(14,62 MB orig.)"]
    sets = [files_17, files_20]

    f0_mb = [sum(int(b_huff[k]["compressed_bytes"]) for k in s) / 1e6 for s in sets]
    f5_mb = [sum(int(f5_huff[k]["compressed_bytes"]) for k in s) / 1e6 for s in sets]
    bz_mb = [sum(int(bz[k]["compressed_bytes"]) for k in s) / 1e6 for s in sets]

    x = np.arange(len(groups))
    w = 0.25

    bars_f0 = ax1.bar(x - w, f0_mb, w, label="Fase 0 (Baseline)", color=palette["f0"], zorder=3)
    bars_f5 = ax1.bar(x, f5_mb, w, label="Fase 5 (Finale)", color=palette["f5"], zorder=3)
    bars_bz = ax1.bar(x + w, bz_mb, w, label="bzip2 -9", color=palette["bzip2"], zorder=3)

    for bars in (bars_f0, bars_f5, bars_bz):
        for bar in bars:
            h = bar.get_height()
            ax1.text(
                bar.get_x() + bar.get_width() / 2,
                h + 0.14,
                f"{h:.2f}",
                ha="center",
                va="bottom",
                fontsize=9.2,
                fontweight="bold",
            )

    # Annotazione variazione Fase 0 -> Fase 5 e gap da bzip2
    for i in range(len(groups)):
        delta_pct = (f5_mb[i] - f0_mb[i]) / f0_mb[i] * 100
        gap_bz = (f5_mb[i] - bz_mb[i]) / bz_mb[i] * 100
        ax1.annotate(
            f"{delta_pct:.0f}% vs Fase 0\n(+{gap_bz:.1f}% vs bzip2)",
            xy=(x[i], f5_mb[i] + 0.50),
            xytext=(x[i] + 0.05, max(f0_mb[i], f5_mb[i]) + 1.05),
            ha="center",
            fontsize=8.8,
            fontweight="bold",
            color=palette["f5"],
            arrowprops=dict(arrowstyle="->", color=palette["f5"], lw=1.1, shrinkA=2, shrinkB=2),
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels(groups)
    ax1.set_ylabel("Dimensione compressa (MB)")
    ax1.set_title("Dimensione totale compressa (meno è meglio)")
    ax1.set_ylim(0, max(f0_mb) * 1.32)
    ax1.legend(loc="upper left")
    style_axes(ax1)

    # --- Pannello destro: bits per byte su 5 file rappresentativi ---
    sample_keys = [
        ("canterbury", "alice29.txt"),
        ("calgary", "book1"),
        ("canterbury", "lcet10.txt"),
        ("large", "bible.txt"),
        ("large", "E.coli"),
    ]
    labels = [k[1] for k in sample_keys]
    bpb_f0 = [float(b_huff[k]["bits_per_byte"]) for k in sample_keys]
    bpb_f5 = [float(f5_huff[k]["bits_per_byte"]) for k in sample_keys]
    bpb_bz = [float(bz[k]["bits_per_byte"]) for k in sample_keys]

    x2 = np.arange(len(labels))
    w2 = 0.26
    ax2.bar(x2 - w2, bpb_f0, w2, label="Fase 0 (Baseline)", color=palette["f0"], zorder=3)
    ax2.bar(x2, bpb_f5, w2, label="Fase 5 (Finale)", color=palette["f5"], zorder=3)
    ax2.bar(x2 + w2, bpb_bz, w2, label="bzip2 -9", color=palette["bzip2"], zorder=3)

    for i in range(len(labels)):
        ax2.text(x2[i] - w2, bpb_f0[i] + 0.07, f"{bpb_f0[i]:.2f}", ha="center", va="bottom", fontsize=8.2)
        ax2.text(x2[i], bpb_f5[i] + 0.07, f"{bpb_f5[i]:.2f}", ha="center", va="bottom", fontsize=8.2, fontweight="bold", color=palette["f5"])
        ax2.text(x2[i] + w2, bpb_bz[i] + 0.07, f"{bpb_bz[i]:.2f}", ha="center", va="bottom", fontsize=8.2)

    ax2.set_xticks(x2)
    ax2.set_xticklabels(labels)
    ax2.set_ylabel("Bit per byte (bpb)")
    ax2.set_title("Efficienza di compressione su file rappresentativi")
    ax2.set_ylim(0, max(bpb_f0) * 1.28)
    ax2.legend(loc="upper center", ncol=3, fontsize=9.0)
    style_axes(ax2)

    fig.suptitle(
        "Confronto Compressione: Baseline (Fase 0) vs Pipeline Finale (Fase 5) vs bzip2 -9",
        fontsize=13.5,
        fontweight="bold",
        y=1.02,
    )
    fig.tight_layout()
    return fig


def chart_times_with_kdf(
    b_huff: dict,
    f5_huff: dict,
    phases_f5_17: dict[tuple[str, str], float],
    phases_f5_20: dict[tuple[str, str], float],
    files_17: list[tuple[str, str]],
    files_20: list[tuple[str, str]],
    palette: dict[str, str],
) -> plt.Figure:
    """Grafico 2: Tempi wall compressione e decompressione con separazione KDF scrypt."""
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 5.0))
    configs = [
        ("17 file di testo (Canterbury + Calgary)", files_17, phases_f5_17),
        ("20 file supportati in Fase 0 (+ large)", files_20, phases_f5_20),
    ]

    for ax, (title, flist, ph_f5) in zip(axes, configs):
        f0_comp = sum(float(b_huff[k]["comp_wall_s"]) for k in flist)
        f0_dec = sum(float(b_huff[k]["decomp_wall_s"]) for k in flist)

        f5_comp_tot = sum(float(f5_huff[k]["comp_wall_s"]) for k in flist)
        f5_dec_tot = sum(float(f5_huff[k]["decomp_wall_s"]) for k in flist)

        kdf_comp = ph_f5.get(("compress", "KDF"), 0.0)
        kdf_dec = ph_f5.get(("decompress", "I-KDF"), 0.0)

        f5_comp_base = max(0.0, f5_comp_tot - kdf_comp)
        f5_dec_base = max(0.0, f5_dec_tot - kdf_dec)

        x = np.arange(2)
        w = 0.32

        # Baseline (Fase 0)
        b0 = ax.bar(x - w / 2, [f0_comp, f0_dec], w, label="Fase 0 (Baseline)", color=palette["f0"], zorder=3)
        # Fase 5 senza KDF
        b5_base = ax.bar(
            x + w / 2,
            [f5_comp_base, f5_dec_base],
            w,
            label="Fase 5 (pipeline + avvio)",
            color=palette["f5"],
            zorder=3,
        )
        # Fase 5 quota KDF scrypt
        ax.bar(
            x + w / 2,
            [kdf_comp, kdf_dec],
            w,
            bottom=[f5_comp_base, f5_dec_base],
            label="Fase 5 — KDF scrypt (costo voluto)",
            color=palette["f5_kdf"],
            hatch="///",
            edgecolor=palette["bg"],
            linewidth=0.6,
            zorder=3,
        )

        # Valori sopra le barre
        for bar in b0:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + f0_comp * 0.02, f"{h:.2f} s", ha="center", va="bottom", fontsize=9.2)

        for idx, (tot, base, kdf) in enumerate([(f5_comp_tot, f5_comp_base, kdf_comp), (f5_dec_tot, f5_dec_base, kdf_dec)]):
            ax.text(
                x[idx] + w / 2,
                tot + f0_comp * 0.02,
                f"{tot:.2f} s\n({base:.2f} s senza KDF)",
                ha="center",
                va="bottom",
                fontsize=8.6,
                fontweight="bold",
                color=palette["f5"],
            )

        # Callout speedup / riduzione senza KDF
        speedup = f0_comp / f5_comp_tot
        dec_delta = (f5_dec_base - f0_dec) / f0_dec * 100
        ax.text(
            0,
            max(f0_comp, f5_comp_tot) * 1.15,
            f"Compressione: {speedup:.1f}× più veloce",
            ha="center",
            fontsize=9.3,
            fontweight="bold",
            color=palette["f5"],
            bbox=dict(boxstyle="round,pad=0.3", facecolor=palette["bg"], edgecolor=palette["f5"], alpha=0.9),
        )
        ax.text(
            1,
            max(f0_dec, f5_dec_tot) + f0_comp * 0.24,
            f"Decomp. senza KDF: {dec_delta:.0f}%",
            ha="center",
            fontsize=9.0,
            fontweight="bold",
            color=palette["muted"],
        )

        ax.set_xticks(x)
        ax.set_xticklabels(["Compressione", "Decompressione"])
        ax.set_ylabel("Tempo wall totale (s) — somma delle mediane")
        ax.set_title(title)
        ax.set_ylim(0, max(f0_comp, f5_comp_tot) * 1.28)
        ax.legend(loc="upper right", fontsize=8.8)
        style_axes(ax)

    fig.suptitle(
        "Tempi di Compressione e Decompressione: Baseline (Fase 0) vs Fase 5 (con quota KDF scrypt)",
        fontsize=13.2,
        fontweight="bold",
        y=1.02,
    )
    fig.tight_layout()
    return fig


def chart_stage_breakdown(
    phases_f0_17: dict[tuple[str, str], float],
    phases_f5_17: dict[tuple[str, str], float],
    palette: dict[str, str],
) -> plt.Figure:
    """Grafico 3: Breakdown per singolo stadio interno sui 17 file di testo."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 4.8))

    stage_colors = {
        "sBWT": "#2563EB",
        "bMTF": "#7C3AED",
        "RLE": "#0D9488",
        "PC": "#EC4899",
        "KDF + MAC": "#F59E0B",
    }

    # --- Compressione ---
    comp_stages = [
        ("sBWT", phases_f0_17.get(("compress", "sBWT"), 0.0), phases_f5_17.get(("compress", "sBWT"), 0.0)),
        ("bMTF", phases_f0_17.get(("compress", "bMTF"), 0.0), phases_f5_17.get(("compress", "bMTF"), 0.0)),
        ("RLE", phases_f0_17.get(("compress", "RLE"), 0.0), phases_f5_17.get(("compress", "RLE"), 0.0)),
        ("PC", phases_f0_17.get(("compress", "PC"), 0.0), phases_f5_17.get(("compress", "PC"), 0.0)),
        (
            "KDF + MAC",
            0.0,
            phases_f5_17.get(("compress", "KDF"), 0.0) + phases_f5_17.get(("compress", "MAC"), 0.0),
        ),
    ]

    y = np.arange(2)
    left_f0 = 0.0
    left_f5 = 0.0
    for name, v0, v5 in comp_stages:
        hatch = "///" if name == "KDF + MAC" else None
        ax1.barh(0, v0, left=left_f0, height=0.45, color=stage_colors[name], label=name, zorder=3)
        ax1.barh(
            1,
            v5,
            left=left_f5,
            height=0.45,
            color=stage_colors[name],
            hatch=hatch,
            edgecolor=palette["bg"] if hatch else None,
            zorder=3,
        )
        left_f0 += v0
        left_f5 += v5

    ax1.text(left_f0 + 0.25, 0, f"{left_f0:.2f} s\n(sBWT: {comp_stages[0][1]:.2f} s)", va="center", fontsize=9.0, fontweight="bold")
    f5_no_kdf = left_f5 - comp_stages[-1][2]
    ax1.text(
        left_f5 + 0.25,
        1,
        f"{left_f5:.2f} s tot.\n({f5_no_kdf:.2f} s senza KDF;\nsBWT: {comp_stages[0][2]:.2f} s, 41×)",
        va="center",
        fontsize=8.8,
        fontweight="bold",
        color=palette["f5"],
    )

    ax1.set_yticks(y)
    ax1.set_yticklabels(["Fase 0\n(Baseline)", "Fase 5\n(Finale)"])
    ax1.invert_yaxis()
    ax1.set_xlabel("Tempo interno (s) — 17 file di testo")
    ax1.set_title("Compressione: crollo del collo di bottiglia sBWT")
    ax1.set_xlim(0, left_f0 * 1.28)
    ax1.legend(loc="lower right", ncol=2, fontsize=8.8)
    style_axes(ax1, grid_axis="x")

    # --- Decompressione ---
    dec_stages = [
        ("sBWT", "I-BWT", phases_f0_17.get(("decompress", "I-BWT"), 0.0), phases_f5_17.get(("decompress", "I-BWT"), 0.0)),
        ("bMTF", "I-BMTF", phases_f0_17.get(("decompress", "I-BMTF"), 0.0), phases_f5_17.get(("decompress", "I-BMTF"), 0.0)),
        ("RLE", "I-RLE", phases_f0_17.get(("decompress", "I-RLE"), 0.0), phases_f5_17.get(("decompress", "I-RLE"), 0.0)),
        ("PC", "I-PC (Huffman)", phases_f0_17.get(("decompress", "I-PC"), 0.0), phases_f5_17.get(("decompress", "I-PC"), 0.0)),
        (
            "KDF + MAC",
            "I-KDF + I-MAC",
            0.0,
            phases_f5_17.get(("decompress", "I-KDF"), 0.0) + phases_f5_17.get(("decompress", "I-MAC"), 0.0),
        ),
    ]

    left_f0 = 0.0
    left_f5 = 0.0
    for ckey, label, v0, v5 in dec_stages:
        hatch = "///" if ckey == "KDF + MAC" else None
        ax2.barh(0, v0, left=left_f0, height=0.45, color=stage_colors[ckey], label=label, zorder=3)
        ax2.barh(
            1,
            v5,
            left=left_f5,
            height=0.45,
            color=stage_colors[ckey],
            hatch=hatch,
            edgecolor=palette["bg"] if hatch else None,
            zorder=3,
        )
        left_f0 += v0
        left_f5 += v5

    ax2.text(left_f0 + 0.1, 0, f"{left_f0:.2f} s", va="center", fontsize=9.0, fontweight="bold")
    dec_no_kdf = left_f5 - dec_stages[-1][3]
    ax2.text(
        left_f5 + 0.1,
        1,
        f"{left_f5:.2f} s tot.\n({dec_no_kdf:.2f} s senza KDF,\n−57% interno)",
        va="center",
        fontsize=8.8,
        fontweight="bold",
        color=palette["f5"],
    )

    ax2.set_yticks(y)
    ax2.set_yticklabels(["Fase 0\n(Baseline)", "Fase 5\n(Finale)"])
    ax2.invert_yaxis()
    ax2.set_xlabel("Tempo interno (s) — 17 file di testo")
    ax2.set_title("Decompressione: lavoro interno dimezzato al netto della KDF")
    ax2.set_xlim(0, max(left_f0, left_f5) * 1.42)
    ax2.legend(loc="upper right", ncol=2, fontsize=8.6)
    style_axes(ax2, grid_axis="x")

    fig.suptitle(
        "Distribuzione del Tempo Interno per Stadio (17 file di testo)",
        fontsize=13.5,
        fontweight="bold",
        y=1.02,
    )
    fig.tight_layout()
    return fig


def chart_coverage_and_memory(
    baseline_dir: Path,
    final_dir: Path,
    files_17: set[tuple[str, str]],
    files_20: set[tuple[str, str]],
    palette: dict[str, str],
) -> plt.Figure:
    """Grafico 4: Copertura corpus (20/36 -> 36/36) e picco massimo di memoria RSS."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.8, 4.8))

    # --- Copertura corpus ---
    b_rows = load_all_files(baseline_dir, "sbwt-huffman")
    f5_rows = load_all_files(final_dir, "sbwt-huffman")

    def count_ok(rows: list[dict[str, str]], corpora: tuple[str, ...]) -> tuple[int, int]:
        sub = [r for r in rows if r["corpus"] in corpora]
        return sum(1 for r in sub if r["status"] == "ok"), len(sub)

    buckets = [
        ("Canterbury +\nCalgary", ("canterbury", "calgary")),
        ("large", ("large",)),
        ("Silesia\n(8 file)", ("silesia",)),
        ("TOTALE\n(81,2 MB)", ("canterbury", "calgary", "large", "silesia")),
    ]

    labels = [b[0] for b in buckets]
    ok_f0 = [count_ok(b_rows, b[1])[0] for b in buckets]
    ok_f5 = [count_ok(f5_rows, b[1])[0] for b in buckets]
    totals = [count_ok(f5_rows, b[1])[1] for b in buckets]

    x = np.arange(len(labels))
    w = 0.34
    bars0 = ax1.bar(x - w / 2, ok_f0, w, label="Fase 0 (Baseline)", color=palette["f0"], zorder=3)
    bars5 = ax1.bar(x + w / 2, ok_f5, w, label="Fase 5 (Finale)", color=palette["f5"], zorder=3)

    for i in range(len(labels)):
        ax1.text(x[i] - w / 2, ok_f0[i] + 0.6, f"{ok_f0[i]}/{totals[i]}", ha="center", va="bottom", fontsize=9.0)
        ax1.text(
            x[i] + w / 2,
            ok_f5[i] + 0.6,
            f"{ok_f5[i]}/{totals[i]}",
            ha="center",
            va="bottom",
            fontsize=9.2,
            fontweight="bold",
            color=palette["f5"],
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels)
    ax1.set_ylabel("File supportati (round-trip bit-a-bit ok)")
    ax1.set_title("Copertura dei corpus (binari e Silesia inclusi)")
    ax1.set_ylim(0, max(totals) * 1.18)
    ax1.legend(loc="upper left")
    style_axes(ax1)

    # --- Picco massimo di memoria RSS ---
    mem_labels = ["Compressione\n(17 testi)", "Decompressione\n(17 testi)", "Compressione\n(20 file)", "Decompressione\n(20 file)"]
    mem_f0 = [
        load_max_rss_mb(baseline_dir, files_17, "comp_maxrss_kb"),
        load_max_rss_mb(baseline_dir, files_17, "decomp_maxrss_kb"),
        load_max_rss_mb(baseline_dir, files_20, "comp_maxrss_kb"),
        load_max_rss_mb(baseline_dir, files_20, "decomp_maxrss_kb"),
    ]
    mem_f5 = [
        load_max_rss_mb(final_dir, files_17, "comp_maxrss_kb"),
        load_max_rss_mb(final_dir, files_17, "decomp_maxrss_kb"),
        load_max_rss_mb(final_dir, files_20, "comp_maxrss_kb"),
        load_max_rss_mb(final_dir, files_20, "decomp_maxrss_kb"),
    ]

    x2 = np.arange(len(mem_labels))
    ax2.bar(x2 - w / 2, mem_f0, w, label="Fase 0 (Baseline)", color=palette["f0"], zorder=3)
    ax2.bar(x2 + w / 2, mem_f5, w, label="Fase 5 (Finale)", color=palette["f5"], zorder=3)

    for i in range(len(mem_labels)):
        delta = (mem_f5[i] - mem_f0[i]) / mem_f0[i] * 100
        ax2.text(x2[i] - w / 2, mem_f0[i] + 3, f"{mem_f0[i]:.0f}", ha="center", va="bottom", fontsize=9.0)
        ax2.text(
            x2[i] + w / 2,
            mem_f5[i] + 3,
            f"{mem_f5[i]:.0f}\n({delta:+.0f}%)",
            ha="center",
            va="bottom",
            fontsize=8.6,
            fontweight="bold",
            color=palette["f5"],
        )

    ax2.set_xticks(x2)
    ax2.set_xticklabels(mem_labels)
    ax2.set_ylabel("Picco massimo RSS (MB)")
    ax2.set_title("Memoria massima di picco (include 32 MiB di scrypt)")
    ax2.set_ylim(0, max(mem_f0) * 1.32)
    ax2.legend(loc="upper right")
    style_axes(ax2)

    fig.suptitle(
        "Copertura Universale e Consumo di Memoria: Fase 0 vs Fase 5",
        fontsize=13.5,
        fontweight="bold",
        y=1.02,
    )
    fig.tight_layout()
    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera i grafici comparativi Baseline vs Fase 5.")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE, help="Cartella risultati Fase 0")
    parser.add_argument("--final", type=Path, default=DEFAULT_FINAL, help="Cartella risultati Fase 5")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Cartella di output per i grafici")
    parser.add_argument("--theme", choices=("light", "dark"), default="light", help="Tema colori dei grafici")
    parser.add_argument("--transparent", action="store_true", help="Salva con sfondo trasparente")
    parser.add_argument(
        "--formats",
        nargs="+",
        default=["png", "svg"],
        help="Formati di salvataggio (default: png svg)",
    )
    args = parser.parse_args()

    palette = PALETTE_DARK if args.theme == "dark" else PALETTE_LIGHT
    configure_style(palette)
    args.out.mkdir(parents=True, exist_ok=True)

    b_huff = load_summary(args.baseline, "sbwt-huffman")
    f5_huff = load_summary(args.final, "sbwt-huffman")
    bz = load_summary(args.final, "bzip2-9")

    files_17 = sorted(k for k in b_huff if k[0] in ("canterbury", "calgary"))
    files_20 = sorted(b_huff.keys())

    phases_f0_17 = load_phase_medians(args.baseline, set(files_17))
    phases_f5_17 = load_phase_medians(args.final, set(files_17))
    phases_f5_20 = load_phase_medians(args.final, set(files_20))

    charts = [
        ("01_dimensione_compressa", chart_compressed_size(b_huff, f5_huff, bz, files_17, files_20, palette)),
        ("02_tempi_compressione_decompressione", chart_times_with_kdf(b_huff, f5_huff, phases_f5_17, phases_f5_20, files_17, files_20, palette)),
        ("03_breakdown_stadi_17_testi", chart_stage_breakdown(phases_f0_17, phases_f5_17, palette)),
        ("04_copertura_e_memoria", chart_coverage_and_memory(args.baseline, args.final, set(files_17), set(files_20), palette)),
    ]

    for stem, fig in charts:
        saved = save_figure(fig, args.out, stem, args.formats, args.transparent)
        print(f"Generato {stem}: " + ", ".join(str(p.relative_to(REPO_ROOT)) for p in saved))


if __name__ == "__main__":
    main()
