"""The welcome page: the front door of Phoresis, open without signing in.

Two kinds of content, kept apart on purpose:

- What any visitor reads is a drawn gel, never an uploaded image: a ladder taken from the seeded templates
  (``seed_ladder_templates``) and a few textbook proteins, placed by the log-MW relation a calibration fits.
  Every figure of the page (the gel, the lane profiles, the standard curve, the shares of a lane) is computed
  here from those few numbers, so the page cannot say something its own drawing contradicts.
- What only a signed-in account reads: the counts of this install, and the links into the pages. An anonymous
  request gets neither, as every other page of the app gives an anonymous request nothing.
"""

from __future__ import annotations

import math
from functools import lru_cache

# The ladder of the drawn gel: the seeded dual-colour template (two pink reference bands among blue ones).
LADDER_KEY = "PRECISION_PLUS_DUAL_COLOR"

# The sample lanes: (label, [(protein, kDa, relative amount)]). Masses are the usual textbook values of the
# mature chains; the amounts only set how dark a band is drawn.
SAMPLES = [
    ("BSA", [("BSA", 66.4, 1.0)]),
    ("Ovalbumin", [("Ovalbumin", 42.7, 0.9)]),
    ("GFP", [("GFP", 26.9, 0.95)]),
    ("IgG, reduced", [("IgG heavy chain", 50.0, 0.9), ("IgG light chain", 25.0, 0.55)]),
    ("Lysozyme", [("Lysozyme", 14.3, 0.85)]),
    ("Mix", [("BSA", 66.4, 1.0), ("Ovalbumin", 42.7, 0.6), ("GFP", 26.9, 0.8), ("Lysozyme", 14.3, 0.4)]),
]
# The lane shown first, and by a browser without JavaScript: the mix, the only one with a profile worth reading.
FIRST_LANE = len(SAMPLES)

# Where the heaviest and the lightest ladder bands sit, as a fraction of the run (0 = well, 1 = dye front).
RF_TOP, RF_BOTTOM = 0.07, 0.93

# The gel's drawing, in SVG user units.
GEL_X, GEL_Y, GEL_W, GEL_H = 40, 12, 368, 344  # the slab
RUN_TOP, RUN_BOTTOM = 46, 344  # y of Rf 0 and Rf 1
WELL_Y, WELL_H = 22, 12
LANE_X, LANE_PITCH, LANE_W = 50, 51, 40
BAND_H = 7
TRACE_X, TRACE_W = 420, 118  # the selected lane's profile, beside the slab
SVG_W, SVG_H = TRACE_X + TRACE_W + 8, GEL_Y + GEL_H + 12

PEAK_SIGMA = 0.013  # a band's width on a profile, in Rf
SAMPLES_PER_PROFILE = 180

# The densitometry tile and the standard curve tile
DENSITO_W, DENSITO_H = 600, 150
CURVE_W, CURVE_H, CURVE_PAD = 300, 170, 18

PEAK_COLOURS = ["#60a5fa", "#a78bfa", "#f472b6", "#34d399"]


def _ladder():
    from gel_analyzer.management.commands.seed_ladder_templates import PRECISION_PLUS_LADDERS

    return PRECISION_PLUS_LADDERS[LADDER_KEY]


def rf_of(mw: float, heaviest: float, lightest: float) -> float:
    """Where a chain of ``mw`` kDa stops: log(MW) falls linearly with the distance run."""
    span = math.log10(heaviest) - math.log10(lightest)
    return RF_TOP + (RF_BOTTOM - RF_TOP) * (math.log10(heaviest) - math.log10(mw)) / span


def _y(rf: float) -> float:
    return RUN_TOP + rf * (RUN_BOTTOM - RUN_TOP)


def _profile(bands: list[dict]) -> list[float]:
    """The lane's intensity along the run, one value per sample: a Gaussian per band."""
    values = []
    for i in range(SAMPLES_PER_PROFILE):
        rf = i / (SAMPLES_PER_PROFILE - 1)
        values.append(sum(b["amount"] * math.exp(-((rf - b["rf"]) ** 2) / (2 * PEAK_SIGMA**2)) for b in bands))
    return values


def _trace_paths(values: list[float]) -> dict:
    """The profile drawn beside the slab: the run goes down, the intensity grows to the right."""
    top = max(max(values), 1.0)
    points = [(TRACE_X + v / top * (TRACE_W - 6), _y(i / (len(values) - 1))) for i, v in enumerate(values)]
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return {"line": line, "area": f"{line} L{TRACE_X},{RUN_BOTTOM} L{TRACE_X},{RUN_TOP} Z"}


def _densitometry(bands: list[dict]) -> dict:
    """The mix lane as the densitometry page draws a lane: the profile, and each band's own peak under it."""
    step = DENSITO_W / (SAMPLES_PER_PROFILE - 1)
    floor = DENSITO_H - 14

    def path(values: list[float]) -> str:
        return "M" + " L".join(f"{i * step:.1f},{floor - v * (floor - 10):.1f}" for i, v in enumerate(values))

    peaks = []
    for band, colour in zip(bands, PEAK_COLOURS, strict=False):
        line = path(_profile([band]))
        peaks.append(
            {**band, "colour": colour, "area": f"{line} L{DENSITO_W},{floor} L0,{floor} Z", "x": band["rf"] * DENSITO_W}
        )
    return {"width": DENSITO_W, "height": DENSITO_H, "floor": floor, "line": path(_profile(bands)), "peaks": peaks}


def _standard_curve(ladder_bands: list[dict], sample: dict) -> dict:
    """log10(MW) against Rf for the ladder's bands, the line through them, and one sample band read off it."""
    heaviest, lightest = ladder_bands[0]["mw"], ladder_bands[-1]["mw"]
    high, low = math.log10(heaviest), math.log10(lightest)

    def point(rf: float, mw: float) -> tuple[float, float]:
        x = CURVE_PAD + rf * (CURVE_W - 2 * CURVE_PAD)
        y = CURVE_PAD + (high - math.log10(mw)) / (high - low) * (CURVE_H - 2 * CURVE_PAD)
        return round(x, 1), round(y, 1)

    x1, y1 = point(RF_TOP, heaviest)
    x2, y2 = point(RF_BOTTOM, lightest)
    sx, sy = point(sample["rf"], sample["mw"])
    return {
        "width": CURVE_W,
        "height": CURVE_H,
        "pad": CURVE_PAD,
        "points": [{"x": p[0], "y": p[1], "mw": b["mw"]} for b in ladder_bands for p in [point(b["rf"], b["mw"])]],
        "line": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
        "sample": {"x": sx, "y": sy, "name": sample["name"], "mw": sample["mw"], "rf": sample["rf"]},
    }


def _number(mw: float) -> str:
    """66.4 stays 66.4, 50.0 reads 50."""
    return f"{mw:g}"


@lru_cache(maxsize=1)
def drawn_gel() -> dict:
    """Everything the page draws. Computed once per process: it depends on the code alone."""
    template = _ladder()
    weights = [float(b["mw_kda"]) for b in template["bands"]]
    heaviest, lightest = max(weights), min(weights)

    def band(name: str, mw: float, amount: float, **more) -> dict:
        rf = rf_of(mw, heaviest, lightest)
        y = _y(rf)
        return {
            "name": name,
            "mw": mw,
            "mw_label": _number(mw),
            "amount": amount,
            "rf": rf,
            "rf_label": f"{rf:.2f}",
            "y": round(y - BAND_H / 2, 1),
            "cy": round(y, 1),
            "box_y": round(y - BAND_H / 2 - 2, 1),
            # How far the band has come from its well: the animation starts it there
            "travel": round(y - (WELL_Y + WELL_H), 1),
            "opacity": round(0.35 + 0.65 * amount, 2),
            **more,
        }

    ladder_bands = [
        band(f"{_number(float(b['mw_kda']))} kDa", float(b["mw_kda"]), 0.7, reference=bool(b.get("is_reference_band")))
        for b in template["bands"]
    ]
    lanes = [{"number": 0, "tag": "L", "label": "Ladder", "is_ladder": True, "bands": ladder_bands}]
    for number, (label, proteins) in enumerate(SAMPLES, start=1):
        bands = [band(name, mw, amount) for name, mw, amount in proteins]
        total = sum(b["amount"] for b in bands)
        for b in bands:
            b["share"] = round(100 * b["amount"] / total)
        lanes.append({"number": number, "tag": str(number), "label": label, "is_ladder": False, "bands": bands})
    for lane in lanes:
        lane["x"] = LANE_X + lane["number"] * LANE_PITCH
        lane["cx"] = lane["x"] + LANE_W / 2
        lane["trace"] = _trace_paths(_profile(lane["bands"]))
        lane["first"] = lane["number"] == FIRST_LANE

    mix = lanes[FIRST_LANE]
    read = next(b for b in lanes[3]["bands"])  # GFP, read off the curve on the calibration tile
    return {
        "svg": {"width": SVG_W, "height": SVG_H},
        "slab": {"x": GEL_X, "y": GEL_Y, "width": GEL_W, "height": GEL_H},
        "run": {"top": RUN_TOP, "bottom": RUN_BOTTOM},
        "well": {"y": WELL_Y, "height": WELL_H},
        "lane_width": LANE_W,
        "band_height": BAND_H,
        "trace": {"x": TRACE_X, "width": TRACE_W},
        "lanes": lanes,
        "ladder": {"bands": ladder_bands, "heaviest": _number(heaviest), "lightest": _number(lightest)},
        "mix": mix,
        "densitometry": _densitometry(mix["bands"]),
        "curve": _standard_curve(ladder_bands, read),
        # The lanes the Comparison tile sets side by side
        "compared": [lanes[1], lanes[3], lanes[FIRST_LANE]],
    }


def welcome_context(user) -> dict:
    context = {"gel": drawn_gel(), "signed_in": user.is_authenticated}
    if user.is_authenticated:
        from .services import get_kpis

        context["kpis"] = get_kpis()
    return context
