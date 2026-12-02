"""The welcome page: open without signing in, built from a drawn gel (dashboard/welcome.py)."""

import io
import math

import pytest
from PIL import Image

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from accounts.tests.factories import UserFactory
from dashboard import welcome
from gel_analyzer.management.commands.seed_ladder_templates import PRECISION_PLUS_LADDERS
from gel_analyzer.models import GelImage

WELCOME = reverse("dashboard:welcome")


@pytest.fixture
def add_gel(db, settings, tmp_path):
    """Uploads a gel image under a name, into a media folder of the test."""
    settings.MEDIA_ROOT = str(tmp_path)
    owner = UserFactory(username="uploader")

    def add(name: str = "gel.png") -> GelImage:
        buffer = io.BytesIO()
        Image.new("L", (8, 8)).save(buffer, format="PNG")
        return GelImage.objects.create(
            original_file=SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png"),
            original_filename=name,
            file_format=GelImage.FileFormat.PNG,
            gel_type=GelImage.GelType.SDS_PAGE,
            uploaded_by=owner,
        )

    return add


def test_the_ladder_of_the_drawn_gel_is_a_seeded_template() -> None:
    gel = welcome.drawn_gel()
    seeded = [float(b["mw_kda"]) for b in PRECISION_PLUS_LADDERS[welcome.LADDER_KEY]["bands"]]
    ladder, *samples = gel["lanes"]
    assert ladder["is_ladder"] and [b["mw"] for b in ladder["bands"]] == seeded
    assert [lane["label"] for lane in samples] == [label for label, _ in welcome.SAMPLES]
    # the two pink bands of the dual-colour ladder
    assert [b["mw"] for b in ladder["bands"] if b["reference"]] == [75.0, 25.0]


def test_every_band_sits_where_its_weight_puts_it() -> None:
    """Heavier chains stop higher, and log(MW) is linear in the distance run: what a calibration fits."""
    gel = welcome.drawn_gel()
    bands = sorted((b for lane in gel["lanes"] for b in lane["bands"]), key=lambda b: b["mw"], reverse=True)
    assert [b["rf"] for b in bands] == sorted(b["rf"] for b in bands)
    assert bands[0]["rf"] == pytest.approx(welcome.RF_TOP) and bands[-1]["rf"] == pytest.approx(welcome.RF_BOTTOM)

    heaviest, lightest = bands[0], bands[-1]
    slope = (math.log10(lightest["mw"]) - math.log10(heaviest["mw"])) / (lightest["rf"] - heaviest["rf"])
    for band in bands:
        assert math.log10(band["mw"]) == pytest.approx(
            math.log10(heaviest["mw"]) + slope * (band["rf"] - heaviest["rf"])
        )


def test_the_shares_of_a_lane_add_up() -> None:
    gel = welcome.drawn_gel()
    for lane in gel["lanes"][1:]:
        assert sum(b["share"] for b in lane["bands"]) == 100
    assert gel["mix"]["label"] == "Mix" and gel["mix"]["first"]
    assert [p["name"] for p in gel["densitometry"]["peaks"]] == [b["name"] for b in gel["mix"]["bands"]]
    # the band read off the standard curve is one of the gel's
    assert gel["curve"]["sample"]["name"] == "GFP" and len(gel["curve"]["points"]) == len(gel["lanes"][0]["bands"])


@pytest.mark.django_db
def test_welcome_is_open_without_signing_in_and_tells_nothing_of_the_install(
    client, add_gel, django_assert_num_queries
) -> None:
    gel = add_gel("secret-prep-lot-42.png")
    with django_assert_num_queries(0):
        response = client.get(WELCOME)
    assert response.status_code == 200
    page = response.content.decode()

    assert "read band by band" in page and "Drawn, not photographed" in page
    assert page.count('<ul class="wel-readout') == len(welcome.SAMPLES)
    assert f'href="{reverse("accounts:login")}"' in page
    # nothing of this install: no count, no link into the pages, no file name
    assert "wel-stat" not in page
    assert gel.original_filename not in page
    for name in (
        "gel_analyzer:image_list",
        "gel_analyzer:analysis_list",
        "gel_analyzer:image_upload",
        "dashboard:home",
    ):
        assert f'href="{reverse(name)}"' not in page
    assert "/media/" not in page


@pytest.mark.django_db
def test_welcome_gives_a_signed_in_account_its_counts_and_links(client, add_gel) -> None:
    add_gel("a.png")
    add_gel("b.png")
    client.force_login(UserFactory(username="mira", first_name="Mira"))
    page = client.get(WELCOME).content.decode()

    assert "Welcome back, Mira" in page
    assert '<span class="wel-stat-v">2</span><span class="wel-stat-l">gels</span>' in page
    for name in ("dashboard:home", "gel_analyzer:image_upload", "gel_analyzer:comparison_list", "guided_tours:index"):
        assert f'href="{reverse(name)}"' in page
    assert f'action="{reverse("accounts:logout")}"' in page
    assert f'href="{reverse("accounts:login")}"' not in page


@pytest.mark.django_db
def test_welcome_takes_a_get_only(client) -> None:
    assert client.post(WELCOME).status_code == 405


@pytest.mark.django_db
def test_a_session_waiting_for_its_second_factor_does_not_read_the_counts(client, settings) -> None:
    settings.PHORESIS_REQUIRE_2FA = "staff"
    client.force_login(UserFactory(username="yan", is_staff=True))
    response = client.get(WELCOME)
    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:two_factor_setup"))
