"""기준표 기술통계 시각화. 인과 추론·모델 평가용이 아님."""
from pathlib import Path
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

from .benchmark import METRICS, STAGE_IDS, STAGES, LABELS, UNITS, interval_maxima


def configure_plotting():
    """Windows/Colab에서 사용 가능한 한글 글꼴을 선택; 없으면 영문 키 사용."""
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    selected = next((f for f in ["Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP"] if f in fonts), None)
    if selected:
        plt.rcParams["font.family"] = selected
    plt.rcParams.update({"axes.unicode_minus": False, "figure.dpi": 110,
                         "savefig.dpi": 150, "axes.spines.top": False, "axes.spines.right": False})
    return selected


def label(key):
    family = plt.rcParams["font.family"]
    return LABELS[key] if any(x in str(family) for x in ["Malgun", "Nanum", "Noto Sans CJK"]) else key


def plot_eda(frame):
    """수정 없이 Figure 사전을 반환. 전체 기준 행 통계와 구간별 최대 후보를 구분."""
    figures = {}
    names = STAGES if label("yield") != "yield" else STAGE_IDS
    counts = frame.groupby("stage_id").size().reindex(STAGE_IDS, fill_value=0)
    fig, ax = plt.subplots(figsize=(10, 4))
    bars = ax.bar(names, counts, color="#24836d")
    ax.bar_label(bars); ax.set(ylabel="Reference rows", title="Benchmark rows by stage (not farm samples)")
    ax.tick_params(axis="x", rotation=20); fig.tight_layout(); figures["01_stage_counts"] = fig

    missing = frame.groupby("stage_id")[METRICS].apply(lambda x: x.isna().sum()).reindex(STAGE_IDS)
    fig, ax = plt.subplots(figsize=(12, 4))
    img = ax.imshow(missing.to_numpy(), cmap="YlOrRd", vmin=0, aspect="auto")
    for i in range(len(STAGE_IDS)):
        for j in range(len(METRICS)):
            ax.text(j, i, str(missing.iloc[i, j]), ha="center", va="center", fontsize=8)
    ax.set_xticks(range(len(METRICS)), [label(k) for k in METRICS], rotation=60, ha="right")
    ax.set_yticks(range(6), names); ax.set_title("Missing cells by stage and variable")
    fig.colorbar(img, ax=ax, label="Missing cells"); fig.tight_layout(); figures["02_missing"] = fig

    keys = ["daily_temperature", "day_temperature", "night_temperature", "day_humidity", "co2", "growth_length"]
    fig, axes = plt.subplots(2, 3, figsize=(13, 8))
    for ax, key in zip(axes.flat, keys):
        stats = frame.groupby("stage_id")[key].agg(["median", "min", "max"]).reindex(STAGE_IDS)
        x = np.arange(6)
        ax.plot(x, stats["median"], "o-", color="#24836d", label="Median of all reference rows")
        ax.fill_between(x, stats["min"].to_numpy(dtype=float), stats["max"].to_numpy(dtype=float), alpha=.15, color="#24836d", label="Reference min-max (not optimum)")
        ax.set_title(label(key)); ax.set_ylabel(UNITS[key]); ax.set_xticks(x, names, rotation=45, ha="right")
    axes.flat[0].legend(fontsize=7)
    fig.suptitle("Stage summaries: linked categories, not a farm time series")
    fig.tight_layout(); figures["03_stage_environment"] = fig

    fig, ax = plt.subplots(figsize=(10, 5))
    groups = [frame.loc[frame.stage_id.eq(s), "yield"].dropna().to_numpy() for s in STAGE_IDS]
    ax.boxplot(groups, showfliers=False)
    ax.set_xticks(range(1, 7), names)
    for i, values in enumerate(groups, 1):
        # 결정적 수평 분산은 표시 위치에만 사용; 값이나 행을 생성하지 않는다.
        ax.scatter(i+np.linspace(-.13, .13, len(values)), values, s=12, alpha=.55)
    ax.tick_params(axis="x", rotation=20)
    ax.set(ylabel="kg / 3.3 m² (aggregation period unconfirmed)", title="Yield reference distribution by stage")
    fig.tight_layout(); figures["04_stage_yield"] = fig

    fig, axes = plt.subplots(2, 3, figsize=(13, 8))
    for ax, sid, name in zip(axes.flat, STAGE_IDS, names):
        p = frame[frame.stage_id.eq(sid)]
        bins = p.groupby(["solar_radiation_lower", "solar_radiation_upper", "outside_temperature_lower", "outside_temperature_upper"]).size()
        for (xl, xu, yl, yu), count in bins.items():
            ax.add_patch(Rectangle((xl, yl), xu-xl, yu-yl, edgecolor="#185b70", facecolor="#b9dcd3", alpha=.65))
            ax.text((xl+xu)/2, (yl+yu)/2, str(count), ha="center", va="center", fontsize=8)
        ax.set_xlim(p.solar_radiation_lower.min()-40, p.solar_radiation_upper.max()+40)
        ax.set_ylim(p.outside_temperature_lower.min()-1, p.outside_temperature_upper.max()+1)
        ax.set(title=name, xlabel="Solar radiation (J/cm²/day)", ylabel="Outside temperature (°C)")
    fig.suptitle("Available condition rectangles; numbers = reference rows (gaps remain blank)")
    fig.tight_layout(); figures["05_interval_coverage"] = fig

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5))
    for ax, key in zip(axes, ["night_temperature", "growth_length", "irrigation_daily"]):
        for sid, name in zip(STAGE_IDS, names):
            p = frame[frame.stage_id.eq(sid)]
            ax.scatter(p[key], p["yield"], s=16, alpha=.7, label=name)
        ax.set(xlabel=f"{label(key)} ({UNITS[key]})", ylabel="Yield reference (kg/3.3m²)")
    axes[-1].legend(fontsize=7)
    fig.suptitle("Exploratory reference-table relationships; no causal or predictive inference")
    fig.tight_layout(); figures["06_relationships"] = fig

    corr = frame[METRICS].corr(method="spearman", min_periods=3)
    fig, ax = plt.subplots(figsize=(10, 9))
    img = ax.imshow(corr, vmin=-1, vmax=1, cmap="RdBu_r")
    for i in range(len(METRICS)):
        for j in range(len(METRICS)):
            value = corr.iloc[i, j]
            if pd.notna(value):
                ax.text(j, i, f"{value:.1f}", ha="center", va="center", fontsize=6)
    ax.set_xticks(range(len(METRICS)), [label(k) for k in METRICS], rotation=60, ha="right")
    ax.set_yticks(range(len(METRICS)), [label(k) for k in METRICS])
    ax.set_title("Spearman: all reference rows; stage/selection confounding; no significance test")
    fig.colorbar(img, ax=ax); fig.tight_layout(); figures["07_spearman"] = fig

    maxima = interval_maxima(frame)
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for i, sid in enumerate(STAGE_IDS):
        p = maxima[maxima.stage_id.eq(sid)]
        ax.scatter(np.full(len(p), i), p["yield"], alpha=.6, s=22)
    ax.set_xticks(range(6), names, rotation=20)
    ax.set(ylabel="kg/3.3m² (period unconfirmed)", title="Per-rectangle maximum yield candidates; all ties retained")
    fig.tight_layout(); figures["08_interval_maxima"] = fig
    return figures


def plot_comparison(comparison, *, input_kind):
    """실제 농가/알고리즘 검증 입력 구분을 필수 제목으로 표시한다."""
    if input_kind not in {"실제 농가", "알고리즘 검증용 테스트 입력"}:
        raise ValueError("입력 출처 종류를 명시해야 합니다")
    ids = comparison.reference_id.unique() if not comparison.empty else []
    fig, axes = plt.subplots(max(1, len(ids)), 1, figsize=(10, max(3, len(ids)*4)), squeeze=False)
    if len(ids) == 0:
        axes[0, 0].text(.5, .5, f"No comparison: {comparison.attrs.get('selection_status', 'no candidates')}", ha="center", transform=axes[0, 0].transAxes)
        axes[0, 0].set_axis_off()
    for ax, rid in zip(axes.flat, ids):
        part = comparison[comparison.reference_id.eq(rid)].copy()
        valid = part[part.scaled_difference.notna()]
        ax.barh([label(k) for k in valid.variable], valid.scaled_difference, color="#24836d")
        for y, (_, row) in enumerate(valid.iterrows()):
            ax.annotate(f"  {row.current:g} vs {row.reference:g} {row.unit}; Δ={row.difference:+g}",
                        (row.scaled_difference, y), fontsize=8, va="center")
        ax.axvline(0, color="#555555", linewidth=.8)
        ax.set_title(f"{rid} | {part.selection_status.iloc[0]} | omitted/unscaled: {len(part)-len(valid)}")
        ax.set_xlabel("(Current - reference) / stage reference-table IQR; not a risk score")
        ax.margins(x=.8)
        if valid.empty:
            ax.text(.5, .5, "No confirmed, scalable values; see status table", ha="center", transform=ax.transAxes)
    fig.suptitle(f"{input_kind}" if label("yield") != "yield" else ("ALGORITHM TEST INPUT - NOT FARM DATA" if input_kind.startswith("알고리즘") else "ACTUAL FARM DATA"))
    fig.tight_layout()
    return fig


def save_figures(figures, directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    for name, fig in figures.items():
        fig.savefig(directory / f"{name}.png", bbox_inches="tight")
