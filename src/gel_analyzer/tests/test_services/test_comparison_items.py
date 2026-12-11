"""The comparison item of a lane: what it says is missing, and what it carries once it is there."""

import pytest

from gel_analyzer.models import LadderCalibration, LadderTemplate, Lane, LaneDensitometrySummary
from gel_analyzer.services.comparison_items import lane_item


def test_no_lane_is_a_critical_issue():
    item = lane_item(None)
    assert item["lane"] is None
    assert item["comparability"]["is_valid"] is False
    assert item["comparability"]["critical_issues"] == ["no_lane"]


@pytest.mark.django_db
def test_a_lane_without_profile_or_calibration_says_so_and_stays_comparable(complete_analysis):
    lane = Lane.objects.filter(analysis=complete_analysis, lane_type=Lane.LaneType.SAMPLE).first()
    item = lane_item(lane)
    assert item["comparability"] == {
        "is_valid": True,
        "issues": ["no_profile", "no_calibration"],
        "critical_issues": [],
        "message": None,
    }
    assert item["profile"] is None and item["calibration"] is None and item["mw_profile"] is None
    assert [band["position_y"] for band in item["bands"]] == [100.0, 200.0, 300.0]
    assert item["label"] == f"Lane {lane.lane_number}: {lane.sample_name}"


@pytest.mark.django_db
def test_a_profile_and_a_calibration_give_the_mw_of_each_position(complete_analysis):
    lane = Lane.objects.filter(analysis=complete_analysis, lane_type=Lane.LaneType.SAMPLE).first()
    profile = {"y_positions": [10, 250, 490], "intensities": [1.0, 5.5, 0.5]}
    LaneDensitometrySummary.objects.create(lane=lane, poi_percentage=42.5, profile_data=profile)
    template = LadderTemplate.objects.create(name="T", code="T1", mw_range_min=10, mw_range_max=250)
    LadderCalibration.objects.create(
        analysis=complete_analysis,
        template=template,
        coefficients={"slope": -1.2, "intercept": 2.4},
        r_squared=0.987,
        matched_band_count=3,
    )

    item = lane_item(Lane.objects.get(pk=lane.pk))

    assert item["comparability"]["issues"] == []
    assert item["profile"] == profile
    assert item["calibration"]["template_name"] == "T"
    assert item["calibration"]["mw_range"] == {"min": 10.0, "max": 250.0}
    assert item["mw_profile"]["y_positions"] == [10, 250, 490]
    assert item["mw_profile"]["mw_values"] == pytest.approx([10**2.4, 10**1.8, 10**1.2])
    assert item["densitometry"]["poi_percentage"] == 42.5
