"""The 3D terrain chart of a lane: what it refuses, how a band colours the ridge, and that it renders."""

from types import SimpleNamespace

import numpy as np
import pytest

from gel_analyzer.services.report.terrain_chart import _band_info, _nearest_band, render_terrain_chart


def _band(position_y, band_type="POI", fwhm=None, peak_sigma=None):
    return SimpleNamespace(position_y=position_y, band_type=band_type, fwhm=fwhm, peak_sigma=peak_sigma)


def _lane(bands, n=300, flat=False):
    positions = np.arange(n, dtype=float)
    intensities = np.zeros(n) if flat else 100 * np.exp(-0.5 * ((positions - n / 2) / 8) ** 2) + 1
    return SimpleNamespace(
        profile_data={"intensities": intensities.tolist(), "y_positions": positions.tolist()},
        bands=bands,
        sample_name="S1",
        lane_number=3,
    )


def test_sigma_comes_from_the_fwhm_then_the_fitted_sigma_then_the_default():
    info = _band_info([_band(10, fwhm=23.55, peak_sigma=4), _band(20, fwhm=0, peak_sigma=4), _band(30), _band(None)])
    assert [(b["pos"], b["sigma"]) for b in info] == [(10.0, pytest.approx(10.0)), (20.0, 4), (30.0, 15.0)]


def test_a_position_belongs_to_the_closest_band_within_three_sigma():
    info = [{"pos": 100.0, "type": "POI", "sigma": 10.0}, {"pos": 120.0, "type": "OTHER", "sigma": 2.0}]
    assert _nearest_band(112, info) == (info[0], 12)  # 8px from the second, but beyond its 3 sigma
    assert _nearest_band(118, info) == (info[1], 2)
    assert _nearest_band(140, info) == (None, float("inf"))


@pytest.mark.parametrize("dark_theme", [True, False])
def test_renders_a_png(dark_theme):
    bands = [_band(150, fwhm=20), _band(40, band_type="MW_REFERENCE", peak_sigma=5), _band(None)]
    png = render_terrain_chart(_lane(bands), dpi=40, dark_theme=dark_theme)
    assert png.getvalue().startswith(b"\x89PNG")


def test_refuses_a_missing_short_or_flat_profile():
    assert render_terrain_chart(SimpleNamespace(profile_data=None, bands=[])) is None
    assert render_terrain_chart(_lane([], n=5)) is None
    assert render_terrain_chart(_lane([], flat=True)) is None
