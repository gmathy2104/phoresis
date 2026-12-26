"""Opt-in browser checks. Run npm run build:css and see docs/DESIGN.md for setup."""

import os

import pytest

from django.contrib.staticfiles.finders import find
from django.urls import reverse

from gel_analyzer.models import GelAnalysis, GelImage
from guided_tours.models import TourProgress
from guided_tours.registry import all_tours

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def signed_in(client, django_user_model):

    assert find("phoresis_ui/css/output.css"), "Run npm run build:css first"
    user = django_user_model.objects.create_superuser(
        username="test.account.with.a.long.name", email="test.account.with.a.long.name@example.org"
    )
    user.profile.theme = "dark"
    user.profile.save()
    # The first visit normally opens a tour over the controls being tested.
    TourProgress.objects.bulk_create(
        [
            TourProgress(user=user, tour_id=t.tour_id, version=t.version, status=TourProgress.Status.COMPLETED)
            for t in all_tours()
        ]
    )
    client.force_login(user)
    image = GelImage.objects.create(
        original_filename="long_file_name_" * 4 + ".png",
        original_file="placeholder.png",
        file_format=GelImage.FileFormat.PNG,
        width=400,
        height=500,
        bit_depth=8,
        gel_type=GelImage.GelType.SDS_PAGE,
        uploaded_by=user,
    )
    return GelAnalysis.objects.create(gel_image=image, name="Long_analysis_name_" * 3, created_by=user)


@pytest.fixture
def page(live_server, client, signed_in, settings):
    from playwright.sync_api import sync_playwright

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("PHORESIS_BROWSER"))
        tab = browser.new_page(base_url=live_server.url, reduced_motion="reduce", color_scheme="light")
        tab.on("pageerror", lambda error: errors.append(str(error)))
        cookie = client.cookies[settings.SESSION_COOKIE_NAME]
        tab.context.add_cookies([{"name": cookie.key, "value": cookie.value, "url": live_server.url}])
        tab.set_default_timeout(5000)
        yield tab
        browser.close()
    assert not errors


def test_responsive_pages(page):
    for path in ("/", "/images/", "/analyses/", "/comparisons/", "/accounts/profile/", "/errors/", "/tours/"):
        response = page.goto(path)
        assert response.status == 200 and response.url.endswith(path)
        page.locator("#main-content").wait_for()
        for width in (320, 390, 768, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth") == width, (path, width)
        if path == "/images/":
            page.set_viewport_size({"width": 320, "height": 640})
            for summary in page.locator("form details summary").all():
                summary.click()
                assert page.evaluate("document.documentElement.scrollWidth") == 320
                summary.click()
            page.locator('[data-tour="il-card"]').first.click()
            page.locator('[data-tour="ip-details"]').wait_for()
            assert page.evaluate("document.documentElement.scrollWidth") == 320
        if path == "/analyses/":
            page.set_viewport_size({"width": 320, "height": 640})
            region = page.get_by_role("region", name="Analyses")
            assert region.evaluate("el => el.scrollWidth > el.clientWidth && getComputedStyle(el).overflowX === 'auto'")


def test_navigation_and_theme_with_storage_blocked(page):
    page.add_init_script("""
        Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Storage blocked', 'SecurityError') }
        })
    """)
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto(reverse("gel_analyzer:image_list"))
    page.locator('[aria-label="Dark mode"][aria-pressed=true]').wait_for()
    assert page.locator("html").get_attribute("data-theme") == "dark"
    toggle = page.get_by_role("button", name="Main navigation")
    toggle.click()
    nav = page.get_by_role("navigation", name="Main")
    nav.wait_for()
    assert nav.get_by_role("link").count() == 6
    page.keyboard.press("Tab")
    assert nav.locator("a:focus-visible").count() == 1
    page.keyboard.press("Escape")
    nav.wait_for(state="hidden")
    assert toggle.evaluate("el => el === document.activeElement")
    page.get_by_role("button", name="Light mode").click()
    assert page.locator("html").get_attribute("data-theme") == "light"
    page.locator('[data-tour="all-search"]').click()
    page.locator('[x-ref="paletteInput"]:focus').wait_for()
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    page.keyboard.press("Escape")
    page.locator('[x-ref="paletteInput"]').wait_for(state="hidden")
    page.set_viewport_size({"width": 1280, "height": 800})
    main = page.locator("#main-content")
    left = main.bounding_box()["x"]
    nav.hover()
    assert main.bounding_box()["x"] == left
    page.get_by_role("button", name="Pin sidebar").click()
    assert main.bounding_box()["x"] > left
    page.set_viewport_size({"width": 320, "height": 640})
    assert main.bounding_box()["x"] == 0


def _luminance(rgb):
    def linear(channel):
        v = channel / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = map(linear, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_button_and_badge_contrast(page):
    from phoresis_ui.templatetags.ui_components import badge, btn

    page.goto("/images/")
    page.locator('[aria-label="Dark mode"][aria-pressed=true]').wait_for()
    samples = [btn("Save"), btn("Delete", variant="danger")]
    samples.extend(
        badge(key, variant=key) for key in ("muted", "primary", "success", "warning", "danger", "info", "band")
    )
    page.locator("#main-content").evaluate("(el, html) => el.innerHTML = html", "".join(samples))
    for theme in ("Dark", "Light"):
        page.get_by_role("button", name=f"{theme} mode").click()
        # Paint each translucent badge over its actual page background. The browser
        # handles Tailwind's color-mix() output and converts the pixels to sRGB.
        colors = page.locator("#main-content > *").evaluate_all("""
            elements => {
                const ctx = document.createElement('canvas').getContext('2d');
                const paint = color => {
                    ctx.fillStyle = color;
                    ctx.fillRect(0, 0, 1, 1);
                    return Array.from(ctx.getImageData(0, 0, 1, 1).data.slice(0, 3));
                };
                return elements.map(el => {
                    paint(getComputedStyle(document.body).backgroundColor);
                    const css = getComputedStyle(el);
                    return [el.textContent, paint(css.backgroundColor), paint(css.color)];
                });
            }
        """)
        assert len(colors) == len(samples)
        for label, background, foreground in colors:
            low, high = sorted((_luminance(background), _luminance(foreground)))
            ratio = (high + 0.05) / (low + 0.05)
            assert ratio >= 4.5, (theme, label, ratio)


@pytest.fixture
def shape(signed_in, settings, tmp_path):
    from io import BytesIO

    from PIL import Image, ImageDraw

    from django.core.files.base import ContentFile

    from gel_analyzer.models import Band, Lane

    settings.MEDIA_ROOT = tmp_path
    analysis = signed_in
    image = analysis.gel_image
    picture = Image.new("RGB", (500, 300), "#dcdcdc")
    ImageDraw.Draw(picture).rectangle((110, 90, 389, 179), fill="#1e3c6e")
    png = BytesIO()
    picture.save(png, "PNG")
    image.width, image.height = picture.size
    image.original_file.save("shape.png", ContentFile(png.getvalue()), save=False)
    image.display_file.save("shape.png", ContentFile(png.getvalue()))
    lane = Lane.objects.create(analysis=analysis, lane_number=1, x=50, y=10, width=400, height=280)
    band = Band.objects.create(
        lane=lane,
        position_y=135,
        bbox_x=100,
        bbox_y=85,
        bbox_width=300,
        bbox_height=100,
        created_by=analysis.created_by,
    )
    return analysis, band


def test_sam2_preview(shape, page):
    """Exercise the actual ONNX files, a non-square image and the normal edit endpoint."""
    analysis, band = shape
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    page.on("console", lambda m: print(m.text[:400]) if m.type == "error" else None)
    page.goto(f"/analyses/{analysis.pk}/annotate/")
    target = page.locator(f"#band-{band.pk}")
    target.wait_for()
    assert not any(url.endswith(".onnx") for url in requests)

    def propose():
        target.click(button="right")
        page.get_by_role("button", name="Refine outline with SAM 2.1").click()
        dialog = page.locator("#gv-outline")
        dialog.wait_for()
        page.wait_for_function(
            """() => /proposed outline|could not|unchanged|No outline|Cannot prepare/i.test(
                document.querySelector('#gv-outline [role=status]').textContent)""",
            timeout=90000,
        )
        assert dialog.locator("canvas").is_visible(), dialog.inner_text()
        assert_device(dialog.locator("[role=status]").inner_text())

    propose()
    page.keyboard.press("Escape")
    assert not page.locator("#gv-outline").is_visible()
    assert page.locator(f"rect#band-{band.pk}").count() == 1
    assert not any("/api/bands/" in url for url in requests)
    propose()
    with page.expect_response(
        lambda r: r.request.method == "PUT" and r.url.endswith(f"/api/bands/{band.pk}/")
    ) as response:
        page.get_by_role("button", name="Apply outline").click()
    assert response.value.ok
    assert len([url for url in requests if url.endswith(".onnx")]) == 2
    assert target.count() == 1
    page.reload()
    polygon = page.locator(f"polygon#band-{band.pk}")
    polygon.wait_for()
    box = polygon.evaluate("el => { const {x,y,width,height} = el.getBBox(); return {x,y,width,height}; }")
    assert abs(box["x"] - 110) < 6 and abs(box["y"] - 90) < 6
    assert abs(box["width"] - 280) < 8 and abs(box["height"] - 90) < 8


def assert_device(label, *, cpu=False):
    import re

    device = "CPU" if cpu else "WebGPU" if os.environ.get("PHORESIS_EXPECT_WEBGPU") else "(?:CPU|WebGPU)"
    assert re.search(rf"{device} · [0-9.]+ (?:s|ms)", label), label


@pytest.fixture
def grid(signed_in, settings, tmp_path):
    import math
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFilter

    from django.core.files.base import ContentFile

    settings.MEDIA_ROOT = tmp_path
    picture = Image.new("RGB", (640, 640), "#111111")
    draw = ImageDraw.Draw(picture)
    for x in range(8):
        for y in range(12):
            intensity = 75 + (x * 37 + y * 143) % 166
            left, top = 25 + x * 76, 65 + y * 44 + round(15 * math.sin(x * y))
            draw.rectangle((left, top, left + 51, top + 8), fill=(intensity,) * 3)
    png = BytesIO()
    picture.filter(ImageFilter.GaussianBlur(radius=3)).save(png, "PNG")
    image = signed_in.gel_image
    image.width, image.height = picture.size
    image.original_file.save("grid.png", ContentFile(png.getvalue()), save=False)
    image.display_file.save("grid.png", ContentFile(png.getvalue()))
    return signed_in


@pytest.mark.parametrize("cpu", [False, True])
def test_lane_model_device(grid, page, cpu):
    """The same geometric grid should yield eight columns with either execution provider."""
    if cpu:
        page.add_init_script("try { localStorage.setItem('gelViewer.inferenceBackend', 'wasm'); } catch {}")
    urls = []
    page.on("request", lambda r: urls.append(r.url) if r.url.endswith(".onnx") else None)
    page.goto(f"/analyses/{grid.pk}/annotate/")
    page.wait_for_function("document.getElementById('gel-image')?.naturalWidth === 640")
    assert urls == []
    page.locator("#btn-auto-detect").click()
    label = page.locator("#review-device")
    label.wait_for(timeout=90000)
    assert_device(label.inner_text(), cpu=cpu)
    assert "8 of 8" in page.locator("#review-count").inner_text()
    if cpu or os.environ.get("PHORESIS_EXPECT_WEBGPU"):
        assert len(urls) == 1
        assert ("gel_analysis_webgpu" in urls[0]) is not cpu
    for width in (1280, 900, 390, 320):
        page.set_viewport_size({"width": width, "height": 740})
        panel = page.locator("#review-panel")
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth"), width
        assert page.locator("#review-accept-selected").evaluate("""
            el => el.getBoundingClientRect().right <= el.closest('#review-panel').getBoundingClientRect().right + 1
        """), width
    page.locator("#review-reject-all").click()


@pytest.fixture
def saved_grid(grid):
    from gel_analyzer.models import Band, Lane

    lanes = [
        Lane.objects.create(analysis=grid, lane_number=n + 1, x=16 + 76 * n, y=8, width=70, height=610)
        for n in range(8)
    ]
    band = Band.objects.create(
        lane=lanes[0],
        position_y=590,
        bbox_x=24,
        bbox_y=580,
        bbox_width=56,
        bbox_height=20,
        created_by=grid.created_by,
    )
    return grid, band


def test_band_model_device(saved_grid, page):
    analysis, band = saved_grid
    page.goto(f"/analyses/{analysis.pk}/annotate/")
    saved = page.locator(f"#band-{band.pk}")
    saved.wait_for()
    saved_fill = saved.evaluate("el => getComputedStyle(el).fill")
    assert saved_fill != "none"
    page.locator("#toggle-band-model").click()
    page.locator("#gv-bm-detect-btn").click()
    result = page.locator(".gv-bm-results-total")
    result.or_(page.locator("#gv-bm-error:visible")).first.wait_for(timeout=90000)
    assert result.is_visible(), page.locator("#gv-bm-error").inner_text()
    assert_device(result.inner_text())
    proposals = page.locator("#band-model-previews .gv-bm-preview-band")
    assert proposals.count() > 0
    for theme in ("light", "dark"):
        page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        assert proposals.evaluate_all("""
            bands => bands.every(el => {
                const style = getComputedStyle(el);
                return style.fill === 'none' && style.stroke !== 'none'
                    && style.strokeDasharray !== 'none' && style.pointerEvents === 'none';
            })
        """)
        assert saved.evaluate("el => getComputedStyle(el).fill") == saved_fill
    page.keyboard.press("Escape")
    assert proposals.count() == 0
    assert saved.is_visible()


@pytest.fixture
def workbenches(saved_grid):
    """Populate both real views with synthetic chart data and a long table heading."""
    from gel_analyzer.models import DensitometryResult, LaneDensitometrySummary

    analysis, band = saved_grid
    analysis.update_counts()
    band.band_type = "POI"
    band.save(update_fields=["band_type"])
    band.lane.sample_name = "Long sample name " * 3
    band.lane.save(update_fields=["sample_name"])
    DensitometryResult.objects.create(
        band=band,
        peak_center_y=590,
        peak_amplitude=50,
        peak_sigma=3,
        fwhm=7,
        integrated_area=120,
        corrected_area=100,
        fit_r_squared=0.99,
        snr=10,
        relative_percent_lane=100,
        relative_percent_gel=100,
    )
    lanes = list(analysis.lanes.order_by("lane_number"))
    for lane in lanes:
        LaneDensitometrySummary.objects.create(
            lane=lane,
            band_count=int(lane.pk == band.lane_id),
            profile_data={"y_positions": [0, 100, 300, 590, 640], "intensities": [5, 35, 18, 60, 12]},
        )
    return (
        reverse("gel_analyzer:analysis_densitometry", args=[analysis.pk]),
        reverse("gel_analyzer:sample_comparison") + "?lanes=" + ",".join(str(lane.pk) for lane in lanes),
    )


def test_workbench_layout(workbenches, page):
    """1024×576 is the CSS viewport of a 720p display at 125% browser zoom."""
    densitometry, comparison = workbenches
    for url in workbenches:
        page.set_viewport_size({"width": 1280, "height": 720})
        assert page.goto(url).ok
        if url == densitometry:
            page.locator(".dm-lanes-table tbody tr").first.click()
        page.locator(".dm-chromatogram-svg .tick text").first.wait_for()
        for width, height in (
            (1280, 720),
            (1366, 768),
            (1440, 900),
            (1920, 1080),
            (2048, 1536),
            (2560, 1440),
            (3440, 1440),
            (3840, 2160),
            (960, 540),
            (1024, 576),
        ):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function("""() => {
                const svg = document.querySelector('.dm-chromatogram-svg');
                return svg && Math.abs(svg.getBoundingClientRect().height - svg.parentElement.clientHeight) < 3;
            }""")
            assert page.evaluate("""() => {
                const panels = [...document.querySelectorAll('.dm-main .dm-panel')];
                const rects = panels.map(p => p.getBoundingClientRect());
                return document.documentElement.scrollWidth <= innerWidth && rects.length === 4 &&
                    rects.every((a, i) => a.top >= 0 && a.bottom <= innerHeight + 1 &&
                        panels[i].querySelector('.dm-panel-content').clientHeight >= 90 &&
                        rects.slice(i + 1).every(b => a.right <= b.left || a.bottom <= b.top));
            }"""), (url, width, height)
            ticks = page.locator(".dm-chromatogram-svg .y-axis .tick text")
            size = ticks.first.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
            assert size == (11 if width <= 1280 or height <= 720 else 12)
            assert ticks.evaluate_all("""labels => {
                const boxes = labels.map(e => e.getBoundingClientRect()).sort((a,b) => a.y - b.y);
                return boxes.length >= 2 && boxes.every((b,i) => !i || b.y >= boxes[i-1].bottom);
            }""")
            if url == comparison:
                if width == 2048:
                    # At this width the preview wraps onto a second row.
                    page.wait_for_function("""() => {
                        const host = document.querySelector('.ga-cmp-strips');
                        const cards = [...host.querySelectorAll('.ga-lst-card')];
                        return cards.length === 8 && cards.every(card =>
                            card.getBoundingClientRect().bottom <= host.getBoundingClientRect().bottom + 1);
                    }""")
                assert page.locator(".dm-chart-legend-panel").evaluate("""legend => {
                    const box = legend.getBoundingClientRect();
                    const plot = legend.parentElement.querySelector('svg').getBoundingClientRect();
                    return plot.right <= box.left && box.bottom <= plot.bottom;
                }""")
        if url == comparison:
            page.locator(".dm-legend-toggle").click()
            page.locator(".dm-chart-legend-panel.collapsed").wait_for()
            page.locator(".dm-legend-toggle").click()
            last = page.locator(".dm-legend-item").last
            last.scroll_into_view_if_needed()
            last.locator("button").click(trial=True)
        else:
            page.locator("#legend-toggle-btn").click()
            page.locator(".chart-legend text").first.wait_for()

        for width, height in ((820, 1180), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            assert page.evaluate("""() => {
                const panels = [...document.querySelectorAll('.dm-main .dm-panel')];
                const boxes = panels.map(p => p.getBoundingClientRect()).sort((a,b) => a.top - b.top);
                return document.documentElement.scrollWidth <= innerWidth && boxes.length === 4 &&
                    boxes.every((b,i) => b.width > 0 && b.height > 0 && (!i || b.top >= boxes[i-1].bottom));
            }""")


def test_workbench_dialogs(workbenches, page):
    densitometry, comparison = workbenches
    for url, dialogs in (
        (
            densitometry,
            (
                ("#dm-more-btn", "#open-report-modal-btn", "#report-modal-cancel"),
                ("#dm-more-btn", "#how-it-works-btn", "#how-it-works-ok-btn"),
                ("#open-quantification-btn", "#quantification-modal .dm-btn[data-close]"),
            ),
        ),
        (
            comparison,
            (
                ("#save-comparison-btn", "#save-modal-close"),
                ("#add-sample-btn", ".dm-gel-card", "#wizard-cancel-btn"),
            ),
        ),
    ):
        page.set_viewport_size({"width": 1280, "height": 720})
        assert page.goto(url).ok
        page.add_style_tag(content=".dm-modal, .dm-modal-card { animation: none !important }")
        for actions in dialogs:
            for action in actions[:-1]:
                page.locator(action).first.click()
            cancel = page.locator(actions[-1])
            cancel.wait_for()
            for width, height in ((1280, 720), (1024, 576), (3840, 2160)):
                page.set_viewport_size({"width": width, "height": height})
                assert cancel.evaluate("""button => {
                    const card = button.closest('.dm-modal-card, .dm-modal');
                    const r = card.getBoundingClientRect();
                    const b = button.getBoundingClientRect();
                    return r.top >= 0 && r.bottom <= innerHeight + 1 && r.left >= 0 && r.right <= innerWidth + 1
                        && b.top >= r.top && b.bottom <= r.bottom && card.scrollWidth <= card.clientWidth + 1;
                }"""), (actions, width, height)
                if actions[0] == "#open-quantification-btn":
                    page.wait_for_function("""() => {
                        const canvas = document.querySelector('#qcm-curve-chart');
                        const frame = canvas.parentElement;
                        return canvas.dataset.cssWidth && canvas.clientWidth === frame.clientWidth
                            && canvas.clientHeight === frame.clientHeight;
                    }""")
            cancel.click()
            page.set_viewport_size({"width": 1280, "height": 720})


def test_workbench_context_menus(workbenches, page):
    """Right-click targets the clicked row or card. Only an action changes selection."""
    densitometry, comparison = workbenches
    page.set_viewport_size({"width": 1280, "height": 720})
    menu = page.locator(".ga-wb-context")
    page.goto(densitometry)
    lane = page.locator(".dm-lanes-row").nth(1)
    lane.wait_for()
    before = page.evaluate("densitometryApp.state.selectedLaneId")
    lane.locator("td").first.click(button="right")
    assert page.evaluate("densitometryApp.state.selectedLaneId") == before
    assert menu.get_attribute("aria-label") == "Lane 2"
    menu.get_by_text("Select lane").click()
    assert page.evaluate("densitometryApp.state.selectedLaneId") == int(lane.get_attribute("data-lane-id"))
    page.locator(".dm-lanes-row td").first.click(button="right")
    menu.get_by_text("Show band measurements").click()
    band = page.locator(".dm-band-row").first
    band.locator("td").first.click(button="right")
    menu.get_by_text("Select band").click()
    assert str(page.evaluate("densitometryApp.state.selectedBandId")) == band.get_attribute("data-band-id")
    page.locator("#results-table-panel .dm-panel-title").click(button="right")
    assert menu.evaluate("""el => {
        const b = el.getBoundingClientRect();
        return b.right <= innerWidth && b.bottom <= innerHeight;
    }""")
    page.keyboard.press("Escape")
    assert not menu.count()

    page.goto(comparison)
    card = page.locator(".dm-sample-card").nth(1)
    card.click(button="right")
    menu.get_by_text("Find in table").click()
    assert str(page.evaluate("sampleComparisonHandle.getState().selectedSampleId")) == card.get_attribute(
        "data-sample-id"
    )
    card.click(button="right")
    menu.get_by_text("Hide trace").click()
    card.click(button="right")
    menu.get_by_text("Show trace").click()
    page.locator(".dm-lane-column [data-band-id]").first.click(button="right")
    menu.get_by_text("Select band").click()
    assert page.evaluate("!!sampleComparisonHandle.getState().selectedBandId")
    page.locator(".ga-lst-card").nth(1).click(button="right")
    menu.get_by_text("Find in table").click()
    assert page.locator("th.sample-col").nth(1).evaluate("e => e.classList.contains('selected-column')")
    page.locator("#mw-tolerance").click(button="right")
    assert not menu.count()
    expand = page.locator("#results-panel .dm-panel-expand-btn")
    expand.focus()
    page.keyboard.press("Shift+F10")
    page.keyboard.press("End")
    assert menu.locator(":focus").inner_text().strip() == "Expand panel"
    page.keyboard.press("Enter")
    page.locator("#magnify-content .sample-col").first.click(button="right")
    page.keyboard.press("Escape")
    assert not menu.count() and page.locator("#magnify-content").is_visible()
    page.locator("#magnify-content .sample-col").first.click(button="right")
    menu.get_by_text("Restore panel").click()
    page.locator("#magnify-content").wait_for(state="hidden")


def test_annotation_context_shortcuts(saved_grid, page):
    analysis, band = saved_grid
    page.goto(f"/analyses/{analysis.pk}/annotate/")
    lane = page.locator(f"#lane-{band.lane_id}")
    lane.click(button="right")
    menu = page.locator("#context-menu .gv-context-menu-content.visible")
    menu.get_by_text("Toggle Band Editor").click()
    page.locator("#band-table-panel").wait_for()
    assert not menu.is_visible()


def test_annotation_tool_rail(saved_grid, page):
    """The rail reuses the phone controls and preserves the chosen tool and shape."""
    analysis, band = saved_grid
    url = f"/analyses/{analysis.pk}/annotate/"
    page.set_viewport_size({"width": 1280, "height": 720})
    page.goto(url)
    page.locator(f"#lane-{band.lane_id}").wait_for()
    rail = page.locator("#gv-annotation-tools")
    toggle = rail.locator("#gv-tool-labels")
    assert toggle.get_attribute("aria-expanded") == "false"
    assert rail.evaluate("r => r.clientWidth < 60 && r.scrollHeight <= r.clientHeight + 1")
    assert page.locator(".gv-wb-bar #save-btn").count() == 1
    toggle.click()
    assert page.locator("[data-tool=select] .gv-tool-caption").is_visible()
    lane = rail.locator("[data-tool=lane]")
    lane.click()
    lane.click()
    rail.locator("[data-lane-shape=POLYGON]").click()
    assert rail.locator("[data-lane-shape=POLYGON].active").count() == 1
    page.set_viewport_size({"width": 390, "height": 844})
    rail.locator("#save-btn").wait_for()
    assert rail.get_attribute("aria-orientation") == "horizontal"
    assert rail.locator("[data-phone-shape=POLYGON]").is_visible()
    page.set_viewport_size({"width": 1920, "height": 1080})
    toggle.wait_for()
    assert page.locator("#save-btn").count() == 1
    toggle.click()
    page.reload()
    assert toggle.get_attribute("aria-expanded") == "false"
    page.add_init_script("""
        Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Storage blocked', 'SecurityError') }
        });
    """)
    page.reload()
    toggle.click()
    assert toggle.get_attribute("aria-expanded") == "false"


def test_expanded_panels(workbenches, page):
    """The same chart and gel move together. Pinning is transient and dragging never selects a lane."""
    for url in workbenches:
        comparison = url == workbenches[1]
        page.set_viewport_size({"width": 1280, "height": 720})
        assert page.goto(url).ok
        page.locator(".dm-sample-card" if comparison else ".dm-lanes-row").nth(1).click()
        page.locator(".dm-chromatogram-svg .tick text").first.wait_for()
        original = page.locator(".dm-main .dm-panel").evaluate_all("els => els.map(e=>e.id)")
        expand = page.locator("#gel-overview-panel .dm-panel-expand-btn")
        expand.click()
        view = page.locator("#panel-magnify-overlay")
        lane = view.locator("[data-focus=lane]")
        assert lane.input_value() == "1"
        view.locator("[data-focus=pair]").select_option("chromatogram-panel")
        assert view.locator(".dm-panel-header").count() == 2
        if comparison:
            strips = view.locator(".ga-lst-card")
            strips.nth(4).click()
            assert lane.input_value() == "4"
            assert strips.nth(4).evaluate("el => el.classList.contains('is-selected')")
            lane.select_option("1")
            view.locator("[data-focus=pin]").click()
            assert view.locator(".profile-line.dm-pinned-trace").count() == 1
            view.locator("[data-lanes-view=crops]").click()
        view.locator("[data-focus=next]").click()
        assert lane.input_value() == "2"
        canvas = view.locator(".dm-magnified-gel-canvas" if comparison else ".dm-gel-canvas").first
        canvas.wait_for()
        view.locator('[data-zoom="in"]').click()
        assert view.locator("output").first.inner_text() == "150%"
        box = canvas.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 75, y + 30, steps=6)
        page.mouse.up()
        assert lane.input_value() == "2"
        # On this square grid the fifth lane is just to the right of the
        # centre. Its hit area must have followed the 75px drag in both views.
        page.mouse.click(x + 115, y + 30)
        assert lane.input_value() == "4"
        view.locator("[data-zoom=fit]").click()
        assert view.locator("output").first.inner_text() == "100%"
        for w, h in ((1280, 720), (3840, 2160), (390, 844)):
            page.set_viewport_size({"width": w, "height": h})
            assert view.evaluate("""el => {
                const b = el.querySelector('#magnify-content').getBoundingClientRect();
                const close = el.querySelector('#magnify-close').getBoundingClientRect();
                return b.width > innerWidth * .95 && el.scrollWidth <= innerWidth &&
                    close.x >= 0 && close.right <= innerWidth && close.bottom <= innerHeight;
            }""")
        page.set_viewport_size({"width": 1280, "height": 720})
        view.locator("[data-focus=pair]").select_option("results-panel" if comparison else "results-table-panel")
        view.locator(".sample-col" if comparison else ".dm-lanes-row").first.wait_for()
        page.keyboard.press("Escape")
        view.wait_for(state="hidden")
        assert page.locator(".dm-main .dm-panel").evaluate_all("els => els.map(e=>e.id)") == original
        assert expand.evaluate("e => document.activeElement === e")
        assert not page.locator(".dm-pinned-trace").count()
