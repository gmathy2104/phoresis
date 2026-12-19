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
def page(live_server, client, django_user_model, settings):
    from playwright.sync_api import sync_playwright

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
    GelAnalysis.objects.create(gel_image=image, name="Long_analysis_name_" * 3, created_by=user)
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
