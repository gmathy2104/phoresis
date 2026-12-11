"""Template-guided detection of a ladder lane: which peak each template band takes, and what a run saves."""

from types import SimpleNamespace

import numpy as np
import pytest

from gel_analyzer.models import Band, LadderBandDefinition, LadderCalibration, LadderTemplate
from gel_analyzer.services.band_detection.service import BandDetectionService

pick = BandDetectionService._pick_peak
INF = float("inf")


def test_the_highest_mw_takes_the_first_unused_peak_whatever_its_distance():
    assert pick([0.1, 0.5, 0.9], set(), 0.8, 0.05, "first") == (0, pytest.approx(0.7))
    assert pick([0.1, 0.5, 0.9], {0}, 0.8, 0.05, "first") == (1, pytest.approx(0.3))


def test_the_lowest_mw_takes_the_last_unused_peak():
    assert pick([0.1, 0.5, 0.9], set(), 0.2, 0.05, "last") == (2, pytest.approx(0.7))
    assert pick([0.1, 0.5, 0.9], {2}, 0.2, 0.05, "last") == (1, pytest.approx(0.3))


def test_a_middle_band_takes_the_closest_unused_peak_within_its_tolerance():
    assert pick([0.1, 0.48, 0.51, 0.9], set(), 0.5, 0.05, None) == (2, pytest.approx(0.01))
    assert pick([0.1, 0.48, 0.51, 0.9], {2}, 0.5, 0.05, None) == (1, pytest.approx(0.02))
    assert pick([0.1, 0.9], set(), 0.5, 0.05, None) == (-1, INF)


def test_no_peak_left_is_no_match():
    assert pick([0.1], {0}, 0.1, 0.05, "first") == (-1, INF)
    assert pick([], set(), 0.1, 0.05, "last") == (-1, INF)


def test_a_peak_is_given_to_one_template_band_only():
    lane = SimpleNamespace(y=0, height=100, lane_number=1)
    peaks = [SimpleNamespace(position_y=y) for y in (10, 50, 90)]
    expected = [
        SimpleNamespace(band_order=order, mw_kda=mw, expected_rf=rf, expected_rf_tolerance=0.05)
        for order, mw, rf in ((1, 250, 0.1), (2, 100, 0.12), (3, 50, 0.5), (4, 10, 0.9))
    ]
    matched = BandDetectionService(enable_sam=False)._match_template_bands(peaks, expected, lane)
    # band 2 sits at the Rf of the peak band 1 already took: it stays unmatched
    assert [(b.position_y, b.estimated_mw_kda, b.template_band_order) for b in matched] == [
        (10, 250, 1),
        (50, 50, 3),
        (90, 10, 4),
    ]
    assert [b.matched_rf for b in matched] == [0.1, 0.5, 0.9]


def _ladder_image(centers):
    """A gel with one bright Gaussian band per centre across the ladder lane (x 100..140)."""
    image = np.random.default_rng(3).integers(0, 12, (500, 400)).astype(float)
    rows = np.arange(500)[:, None]
    for centre in centers:
        image[:, 95:145] += 170 * np.exp(-0.5 * ((rows - centre) / 4.0) ** 2)
    return np.clip(image, 0, 255).astype(np.uint8)


@pytest.mark.django_db
def test_a_guided_run_saves_the_template_bands_and_calibrates(ladder_lane, test_user):
    template = LadderTemplate.objects.create(name="Guided", code="GUIDED")
    mws = (250, 150, 100, 50, 25, 10)
    for order, (mw, rf) in enumerate(zip(mws, (0.10, 0.23, 0.40, 0.60, 0.77, 0.90), strict=True), start=1):
        LadderBandDefinition.objects.create(template=template, mw_kda=mw, band_order=order, expected_rf=rf)
    for source in (Band.DetectionSource.AUTO, Band.DetectionSource.MANUAL):
        Band.objects.create(
            lane=ladder_lane,
            detection_source=source,
            position_y=33,
            bbox_x=100,
            bbox_y=30,
            bbox_width=40,
            bbox_height=6,
        )

    image = _ladder_image((60, 120, 200, 300, 380, 440))
    result = BandDetectionService(enable_sam=False)._detect_ladder_guided(ladder_lane, image, template, test_user)

    assert result.success
    assert [(b.position_y, b.estimated_mw_kda) for b in result.bands] == list(
        zip((60, 120, 200, 300, 380, 440), mws, strict=True)
    )
    saved = Band.objects.filter(lane=ladder_lane, band_type=Band.BandType.MW_REFERENCE).order_by("band_number")
    assert [(b.band_number, b.estimated_mw_kda, b.mw_estimation_method) for b in saved] == [
        (number, mw, "TEMPLATE:GUIDED") for number, mw in enumerate(mws, start=1)
    ]
    # the automatic band is replaced, the hand-drawn one stays
    assert Band.objects.filter(lane=ladder_lane).exclude(pk__in=saved).count() == 1
    assert LadderCalibration.objects.filter(analysis=ladder_lane.analysis, template=template).count() == 1


@pytest.mark.django_db
def test_a_guided_run_without_peaks_or_that_breaks_saves_nothing(ladder_lane, test_user):
    template = LadderTemplate.objects.create(name="Guided", code="GUIDED")
    LadderBandDefinition.objects.create(template=template, mw_kda=250, band_order=1, expected_rf=0.1)
    service = BandDetectionService(enable_sam=False)

    blank = service._detect_ladder_guided(ladder_lane, np.zeros((500, 400), dtype=np.uint8), template, test_user)
    broken = service._detect_ladder_guided(ladder_lane, None, template, test_user)

    assert blank.success and blank.bands == []
    assert not broken.success and broken.error_message
    assert not Band.objects.filter(lane=ladder_lane).exists()
