"""
3D Terrain chart renderer for densitometry reports.

Renders a matplotlib 3D surface plot representing lane intensity profiles
as an elongated mountain ridge with Gaussian cross-section, band-colored
regions, contour lines on the surface, and dramatic lighting.

Band colours mirror the live gel-viewer overlay (see
``BAND_PALETTE_HEX`` in ``constants.py`` and the corresponding
``.gv-band.*`` rules in ``gel_viewer_standalone.css``) so a POI band
on the gel image and the same band on the terrain plot have the
same hue. Lookups are done by enum code, with a defensive fallback
to the display string for older callers.
"""

from io import BytesIO

import numpy as np

from phoresis_core.logging_config import get_logger

from .constants import BAND_TYPE_DISPLAY, CHART_BAND_PALETTE_HEX, CHART_PROFILE_COLOR

logger = get_logger(__name__)

# Build a forgiving lookup that accepts either the enum code (preferred)
# or the display string ("Protein of Interest", "MW Reference", …).
_BAND_DISPLAY_TO_CODE = {v: k for k, v in BAND_TYPE_DISPLAY.items()}
_BAND_DISPLAY_TO_CODE["MW Ladder"] = "MW_REFERENCE"  # legacy display alias

BAND_COLORS = {**CHART_BAND_PALETTE_HEX}
BAND_COLORS.update({display: CHART_BAND_PALETTE_HEX[code] for display, code in _BAND_DISPLAY_TO_CODE.items()})

BASELINE_COLOR = CHART_PROFILE_COLOR  # matches Three.js DEFAULT vertex + ground plane


def _band_color(band_type) -> str:
    """Resolve a band-type token (enum code or display string) to a hex color."""
    if band_type is None:
        return CHART_BAND_PALETTE_HEX["OTHER"]
    return BAND_COLORS.get(band_type, CHART_BAND_PALETTE_HEX["OTHER"])


# The ridge: long along the lane, narrow across it (a ribbon, not a cube).
N_DEPTH = 20  # depth segments (cross-section)
DEPTH_HALF_WIDTH = 1.0  # narrow Gaussian half-extent
HEIGHT_SCALE = 8.0  # height amplification for visual drama
DEFAULT_SIGMA = 15.0  # px, for a band without a fitted peak

THEMES = {
    True: {
        "bg": "#0f172a",
        "text": "#94a3b8",
        "grid": "#475569",
        "pane": "#1e293b",
        "contour": "#ffffff",
        "ridge": "white",
        "ground": "#2196F3",
    },
    False: {
        "bg": "#f8fafc",
        "text": "#334155",
        "grid": "#cbd5e1",
        "pane": "#f1f5f9",
        "contour": "#64748b",
        "ridge": "#1e293b",
        "ground": "#93c5fd",
    },
}


def _band_info(bands) -> list[dict]:
    """Position, type and sigma of each placed band; sigma from the FWHM, else the fitted sigma, else ~15px."""
    band_info = []
    for band in bands:
        if band.position_y is None:
            continue
        sigma = DEFAULT_SIGMA
        if band.fwhm is not None and band.fwhm > 0:
            sigma = band.fwhm / 2.355  # FWHM → σ
        elif band.peak_sigma is not None and band.peak_sigma > 0:
            sigma = band.peak_sigma
        band_info.append({"pos": float(band.position_y), "type": band.band_type, "sigma": sigma})
    return band_info


def _nearest_band(pos, band_info):
    """The band whose ±3σ reach holds ``pos``, the closest one when several do: ``(band, distance)`` or
    ``(None, inf)``. Matches the Three.js ``_getVertexColor`` logic."""
    best, best_dist = None, float("inf")
    for bi in band_info:
        dist = abs(pos - bi["pos"])
        if dist <= bi["sigma"] * 3.0 and dist < best_dist:
            best, best_dist = bi, dist
    return best, best_dist


def _face_colors(shape, y_positions, intensities_norm, band_info, gaussian_envelope):
    """
    The RGBA of every vertex of the ridge: the baseline colour, the band colour fading with the distance to
    the band centre, brighter where the profile is higher, and more transparent towards the ridge's edges.
    """
    from matplotlib.colors import to_rgba

    n_depth, n = shape
    facecolors = np.empty(shape + (4,))
    base_rgba = np.array(to_rgba(BASELINE_COLOR, alpha=0.85))
    facecolors[:] = base_rgba

    for xi in range(n if band_info else 0):
        pos = y_positions[xi] if xi < len(y_positions) else xi
        band, dist = _nearest_band(pos, band_info)
        if band is None or not band["type"]:
            continue
        band_rgba = np.array(to_rgba(_band_color(band["type"]), alpha=0.9))
        # Fade by distance from band center for smooth transitions. The sigma is the one of the first band
        # of this type at this distance (two bands of one type can sit at the same distance of a position).
        sigma_val = next(
            (bi["sigma"] for bi in band_info if bi["type"] == band["type"] and abs(pos - bi["pos"]) == dist),
            DEFAULT_SIGMA,
        )
        fade = np.exp(-0.5 * (dist / max(sigma_val, 1.0)) ** 2)
        blended = fade * band_rgba + (1 - fade) * base_rgba
        blended[3] = 0.9  # keep alpha consistent
        facecolors[:, xi] = blended

    # Intensity-based brightness modulation: brighter where peaks are higher (subtle effect)
    for zi in range(n_depth):
        for xi in range(n):
            brightness = 0.5 + 0.5 * intensities_norm[xi]
            facecolors[zi, xi, :3] *= brightness
            facecolors[zi, xi, :3] = np.clip(facecolors[zi, xi, :3], 0, 1)

    # Edge fade: reduce alpha at the Z edges for a soft ridge boundary
    alpha_min = 0.15
    for zi in range(n_depth):
        facecolors[zi, :, 3] = alpha_min + (0.9 - alpha_min) * gaussian_envelope[zi]
    return facecolors


def _draw_contours(ax, X, Z, Y, color):
    """Contour lines of the surface, projected onto the base."""
    try:
        y_max = np.max(Y)
        if y_max > 0:
            levels = np.linspace(y_max * 0.05, y_max * 0.85, 10)
            ax.contour(X, Z, Y, levels=levels, zdir="z", offset=0, colors=color, alpha=0.12, linewidths=0.4)
    except Exception:
        pass


def _draw_ground(ax, n, color):
    """The semi-transparent ground plane under the ridge."""
    from matplotlib.colors import to_rgba

    gx = np.array([[0, n - 1], [0, n - 1]], dtype=float)
    gz = np.array([[-DEPTH_HALF_WIDTH, -DEPTH_HALF_WIDTH], [DEPTH_HALF_WIDTH, DEPTH_HALF_WIDTH]])
    gy = np.zeros_like(gx)
    ground_fc = np.full(gx.shape + (4,), to_rgba(color, alpha=0.04))
    ax.plot_surface(gx, gz, gy, facecolors=ground_fc, shade=False, zorder=1)


def _draw_peak_markers(ax, band_info, y_positions, intensities_norm):
    """A dashed vertical line and a dot at each band's position."""
    n = len(intensities_norm)
    for bi in band_info:
        idx = np.argmin(np.abs(y_positions - bi["pos"]))  # closest x index
        if idx >= n:
            continue
        peak_h = intensities_norm[idx] * HEIGHT_SCALE
        color_hex = BAND_COLORS.get(bi["type"], BASELINE_COLOR)
        ax.plot([idx, idx], [0, 0], [0, peak_h], color=color_hex, linewidth=1.0, linestyle="--", alpha=0.5, zorder=8)
        ax.scatter(
            [idx],
            [0],
            [peak_h + 0.15],
            color=color_hex,
            s=25,
            edgecolors="white",
            linewidths=0.8,
            zorder=12,
            depthshade=False,
        )


def _style_axes(ax, theme, y_positions, n, elevation, azimuth):
    """Camera, panes, grid, ticks and axis labels."""
    from matplotlib.colors import to_rgba

    text_color, grid_color = theme["text"], theme["grid"]
    ax.view_init(elev=elevation, azim=azimuth)

    # Set aspect ratio to emphasize elongation:
    # X = long (position along lane), Y = narrow (depth cross-section),
    # Z = moderate (intensity height)
    ax.set_box_aspect([1.0, 0.15, 0.35])

    axes = (ax.xaxis, ax.yaxis, ax.zaxis)
    pane_rgba = to_rgba(theme["pane"], alpha=0.3)
    for axis in axes:
        axis.pane.fill = True
    for axis in axes:
        axis.pane.set_facecolor(pane_rgba)
    for axis in axes:
        axis.pane.set_edgecolor(grid_color)
    for axis in axes:
        axis._axinfo["grid"]["color"] = grid_color
    for axis in axes:
        axis._axinfo["grid"]["linewidth"] = 0.3

    ax.tick_params(axis="x", colors=text_color, labelsize=6, pad=-2)
    ax.tick_params(axis="z", colors=text_color, labelsize=6, pad=-1)
    # Hide depth (Y) ticks — not meaningful to the user
    ax.set_yticks([])
    ax.set_ylabel("")

    ax.set_xlabel("Position", color=text_color, fontsize=7.5, labelpad=2, fontstyle="italic")
    ax.set_zlabel("Intensity", color=text_color, fontsize=7.5, labelpad=2, fontstyle="italic")

    # Simplify x-axis ticks (show ~5 ticks)
    n_xticks = min(5, n // 10)
    if n_xticks > 1:
        tick_indices = np.linspace(0, n - 1, n_xticks, dtype=int)
        ax.set_xticks(tick_indices)
        ax.set_xticklabels([f"{int(y_positions[i])}" for i in tick_indices], fontsize=6)

    # Simplify z-axis ticks (intensity), shown as % of max intensity
    z_ticks = np.linspace(0, HEIGHT_SCALE * 0.8, 4)
    ax.set_zticks(z_ticks)
    ax.set_zticklabels([f"{v / HEIGHT_SCALE * 100:.0f}%" for v in z_ticks], fontsize=6)


def _chart_title(lane_data) -> str:
    """A report lane carries the page's sample (page_rows): the lane number, then the sample or "no sample"."""
    if hasattr(lane_data, "readout_cells"):
        from .page_rows import sample_text

        sample_name = f"L{lane_data.lane_number} · {sample_text(lane_data)}"
    else:
        sample_name = lane_data.sample_name or f"Lane {lane_data.lane_number}"
    return f"{sample_name} — 3D Intensity Profile"


def _draw_legend(ax, band_info, theme):
    """One legend entry per band type on the chart; no legend without bands."""
    import matplotlib.patches as mpatches

    band_types = list(dict.fromkeys(bi["type"] for bi in band_info))
    if not band_types:
        return
    legend_handles = [
        mpatches.Patch(facecolor=BAND_COLORS.get(bt, BASELINE_COLOR), edgecolor="white", linewidth=0.5, label=bt)
        for bt in band_types
    ]
    leg = ax.legend(
        handles=legend_handles,
        loc="upper right",
        fontsize=6.5,
        framealpha=0.6,
        facecolor=theme["bg"],
        edgecolor=theme["grid"],
        labelcolor=theme["text"],
        borderpad=0.4,
        handlelength=1.2,
        handleheight=0.7,
    )
    leg.set_zorder(20)


def render_terrain_chart(
    lane_data,
    figsize: tuple = (10, 5),
    dpi: int = 180,
    dark_theme: bool = True,
    azimuth: float = -55,
    elevation: float = 28,
) -> BytesIO | None:
    """
    Render a 3D terrain surface chart for a single lane's intensity profile.

    Creates an elongated mountain ridge (not a square) matching the lane's
    aspect ratio: long along the migration axis, narrow across the depth.

    The surface represents:
    - X axis: position along the lane (migration direction)
    - Z axis: narrow Gaussian cross-section (lane width effect)
    - Y axis (up): intensity values

    Band regions are colored by proximity to band centers using ±3σ Gaussian
    falloff, matching the Three.js frontend renderer.

    Args:
        lane_data: LaneReportData with profile_data and bands
        figsize: matplotlib figure size
        dpi: output resolution
        dark_theme: use dark background matching densitometry UI
        azimuth: camera azimuth angle
        elevation: camera elevation angle

    Returns:
        BytesIO with PNG image, or None on failure
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    from scipy.ndimage import gaussian_filter1d

    if not lane_data.profile_data:
        return None

    profile = lane_data.profile_data
    intensities = np.array(profile.get("intensities", []), dtype=float)
    y_positions = np.array(profile.get("y_positions", []), dtype=float)

    if len(intensities) < 10 or len(y_positions) < 10:
        return None

    try:
        # ── Downsample to ~400 points ────────────────────────────────
        n_points = len(intensities)
        target_points = min(400, n_points)
        if n_points > target_points:
            indices = np.linspace(0, n_points - 1, target_points, dtype=int)
            intensities = intensities[indices]
            y_positions = y_positions[indices]

        # Light smoothing for nicer peaks (σ=2 samples)
        intensities = gaussian_filter1d(intensities, sigma=2.0)
        n = len(intensities)

        # Normalize intensities to [0, 1] for consistent scaling
        i_max = np.max(intensities)
        if not i_max > 0:
            return None
        intensities_norm = intensities / i_max

        # ── Elongated ridge geometry ──────────────────────────────────
        # X: position along the lane; Z: narrow cross-section; Y (height): intensity × a tight Gaussian
        # envelope (factor 3.0 matching Three.js).
        z_range = np.linspace(-DEPTH_HALF_WIDTH, DEPTH_HALF_WIDTH, N_DEPTH)
        X, Z = np.meshgrid(np.linspace(0, n - 1, n), z_range)
        gaussian_envelope = np.exp(-3.0 * z_range**2)
        Y = np.outer(gaussian_envelope, intensities_norm) * HEIGHT_SCALE

        band_info = _band_info(lane_data.bands)
        facecolors = _face_colors(X.shape, y_positions, intensities_norm, band_info, gaussian_envelope)

        # ── Figure ────────────────────────────────────────────────────
        theme = THEMES[bool(dark_theme)]
        fig = plt.figure(figsize=figsize, dpi=dpi)
        fig.patch.set_facecolor(theme["bg"])
        ax = fig.add_subplot(111, projection="3d", computed_zorder=False)
        ax.set_facecolor(theme["bg"])

        # The surface, lit like the Three.js directional light
        ax.plot_surface(
            X,
            Z,
            Y,
            facecolors=facecolors,
            rstride=1,
            cstride=1,
            shade=True,
            lightsource=LightSource(azdeg=225, altdeg=45),
            antialiased=True,
            zorder=5,
        )
        _draw_contours(ax, X, Z, Y, theme["contour"])

        # Ridge silhouette: the intensity profile drawn on top of the ridge (z=0 center)
        ax.plot(
            np.arange(n, dtype=float),
            np.zeros(n),
            intensities_norm * HEIGHT_SCALE,
            color=theme["ridge"],
            linewidth=0.8,
            alpha=0.5,
            zorder=10,
        )
        _draw_ground(ax, n, theme["ground"])
        _draw_peak_markers(ax, band_info, y_positions, intensities_norm)
        _style_axes(ax, theme, y_positions, n, elevation, azimuth)
        ax.set_title(_chart_title(lane_data), color=theme["text"], fontsize=10, fontweight="bold", pad=8, loc="left")
        _draw_legend(ax, band_info, theme)

        plt.subplots_adjust(left=0.02, right=0.95, top=0.92, bottom=0.05)

        buf = BytesIO()
        fig.savefig(
            buf,
            format="png",
            facecolor=fig.get_facecolor(),
            bbox_inches="tight",
            pad_inches=0.15,
        )
        plt.close(fig)
        buf.seek(0)
        return buf

    except Exception as e:
        logger.warning(f"Failed to render terrain chart: {e}", exc_info=True)
        return None
