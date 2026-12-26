# Phoresis design system

The [application tokens](../src/phoresis_ui/static/phoresis_ui/css/tokens.css) and
[component tags](../src/phoresis_ui/templatetags/ui_components.py) define the shared interface.
See [browser checks](#11-browser-checks) for the visual regression suite.

## 1. Design philosophy

Keep lab data dense and readable. Give actions a consistent blue accent, show status in words,
and keep navigation usable by keyboard. A long filename must remain readable on its detail page.
A wide table may scroll inside its own labelled region. The rest of the page should stay in view.

## 2. Tokens

`npm run build:css` builds `phoresis_ui/css/input.css` into the ignored `output.css`.
The build uses the source globs in `tailwind.config.js`. Keep utility names as complete strings
in application templates, Python or JavaScript. Documentation, tests, migrations and vendored
files do not contribute utility classes. Tailwind 4 reads the values directly from `@theme static` in `tokens.css`. This also emits
properties used only by separate stylesheets, including the errors page and tours. Add new
values there once, with any overrides under `[data-theme="dark"]`. Avoid declarations such as
`--color-bg: var(--color-bg)`, which are cyclic. Keep the two build inputs out of collectstatic.

| Role | Properties |
|---|---|
| Page, cards and secondary surfaces | `--color-bg`, `--color-surface`, `--color-surface-elevated` |
| Text | `--color-text`, `--color-text-muted` |
| Dividers and form control outlines | `--color-border`, `--color-control` |
| Primary button with white label | `--color-accent-600`, then `--color-accent-hover` |
| Links, selected text and soft backgrounds | `--color-accent-700` on `--color-accent-50` |
| Focus ring | `--color-accent-500` |
| Status text | `--color-success`, `--color-warning`, `--color-danger`, `--color-info` |
| Other solid fills with white text | `--color-danger-fill`, `--color-band-fill` |
| Type | `--font-sans`, `--font-mono` with system fallbacks |
| Shape | `--radius-sm`, `--radius`, `--radius-lg`, `--radius-xl` |
| Motion | `--duration-fast`, `--duration`, `--duration-slow`, `--ease-out` |

The standalone gel workbenches have their own palette in
[ga-workbench.css](../src/gel_analyzer/static/gel_analyzer/css/ga-workbench.css).
Their `--ga-wb-*` properties are inherited by the embedded views. Keep the lane and band
colours independent of application badge fills. The workbench uses the dark palette by
default and switches to day under `:root[data-theme="light"]`.

## 3. Components catalogue

Every component is implemented as a Django templatetag in `src/phoresis_ui/templatetags/ui_components.py`. Tags either render inline HTML (for simple chrome) or include a partial from `src/phoresis_ui/templates/components/_*.html` (for tags with template loops or sub-tags). Tests live in `src/phoresis_ui/tests/test_components.py`.

### Buttons and cards

```django
{% load ui_components %}
{% card_open hover=False %}
    {% btn "Save" type_="submit" icon="check" %}
    {% btn "Loading" loading=True %}
    {% btn "Browse gels" href="/images/" variant="secondary" icon="image" %}
    {% btn "Delete" variant="danger" disabled=True %}
{% card_close %}
```

Button variants are `primary`, `secondary`, `ghost` and `danger`. Use `sm`, `md` or `lg`
for size. Loading replaces the optional icon with the local loader and keeps the label.
Cards accept `class_` and `hover`. Paired tags let the template own the card body.

### Status and empty states

```django
{% badge "Running" variant="info" %}
{% badge "12 bands" variant="band" %}
{% badge "Failed" variant="danger" %}
{% kpi "Gels uploaded" 42 trend=12 trend_label="this week" icon="image" %}
{% empty_state "No gels yet" message="Upload your first gel." icon="image" cta_label="Upload" cta_href="/images/upload/" %}
{% skeleton height="1rem" width="8rem" %}
```

Other badge variants include `default`, `primary`, `success`, `warning` and `muted`.
Always provide a text label. KPI values render on the server and animate only when motion is enabled.

### Overlays

`{% modal_chrome id_="details" title="Details" %}` emits a shell with a `data-modal-body` slot.
`{% confirm id_="confirm-delete" title="Delete?" message="This cannot be undone." %}` renders
a confirmation prompt. Place these tags in an Alpine scope. The `modal` store controls visibility.
`{% toast_container %}` mounts the polite live region in the app layout. Toasts default to five seconds.

## 4. Layout

Public pages use `components/base.html`. Authenticated pages extend `components/app_base.html`
and fill its `content` block. Standalone tools use `gel_analyzer/_ga_base_minimal.html`.

- Below 64rem, the menu button opens a scrollable panel under the top bar. Escape returns focus
  to the button. The desktop pin preference cannot take space away from mobile content.
- At 64rem and up, the 4.5rem sidebar expands over the page on hover or keyboard focus.
  Pinning reserves 15rem. The sidebar scrolls vertically on short screens.
- The sticky top bar keeps search, the optional tour launcher, theme and account controls available.
- Use `.ui-page-header` for a title and an action group. Let actions wrap. Use a single explicit
  grid column on narrow screens so a truncated filename cannot widen an implicit grid track.
- Analysis detail loads the Handsontable styles and `gel-preview.css` only when there are lanes.

### Annotation tools

See the [1.6.0 illustrated guide](releases/1.6.0.md#where-to-find-the-changes)
for the toolbar, paired panels and pinned traces.

- Above 768px the annotation tools sit on the left. Zoom and Save move into the
  header. The chevron switches between icons and labelled tools. Labels start
  visible at 1500 × 840 and above unless the user has chosen a preference.
  At 768px and below, the same controls return to the bottom toolbar.
- Keep the original controls and IDs when switching layouts. Keyboard shortcuts,
  shape selection, review state and tour targets must survive a resize.

### Densitometry and comparison

- Size the workbench against the available CSS viewport. At 960px and above it uses four
  resizable panels. Narrower windows stack the panels and scroll vertically. At heights up to
  800px the toolbar and cards use less padding. Keep table scrolling inside each panel.
- At a 16px root, page titles use 16px, panel titles 14px, table values and toolbar buttons
  13px and ticks 12px. At widths up to 1280px or heights up to 720px these become
  15, 13, 12 and 11px respectively. Larger windows expose more rows and lanes. A 3840 × 2160
  display at 150% scaling typically has 2560 × 1440 CSS pixels before browser chrome.
  Profile labels yield to the selection when space runs out. Zoom to reveal more values.
- The comparison default is an even vertical split. Saved splitter positions still win.
  Long sample names have a full title on hover. The comparison table abbreviates lane
  prefixes and the digital gel uses lane numbers when the columns are narrow.
- Right-click an annotation, a data row, a lane or its profile for local actions. In the
  editor, the target becomes selected. The two measurement views only select when a
  command runs. Shift+F10 or the Menu key on a focused panel control opens the menu.
  Arrow keys navigate, Enter activates and Escape closes. Keep native menus on form
  inputs and links. Shared workbench menus live in `js/shared/workbench-menu.js`.
- Expand a panel and choose **Alongside** to work with a second panel. The same
  panels move into the expanded view and return to their slots on Escape or Restore.
  Selection stays in sync. At 1120px or below, and in portrait orientation, the
  panels stack and scroll vertically when necessary.
- In the expanded gel, **Fit** is 100%. Zoom up to 600% and drag to pan, or use
  the arrow keys while a zoom control has focus. In comparison, choose **Crops**
  to see full gels. **Pin trace** keeps the chosen profile dashed while browsing
  other lanes. Hiding the trace or closing its panel removes the highlight.
  Pinning does not change the comparison reference or saved results.
- Report, help and settings cards keep actions visible and scroll the body. The sample
  selector can use the whole screen on small devices. Size the quantification canvas from
  its frame and let its renderer apply the device pixel ratio.
- The profile legend in densitometry starts hidden when space is tight. The comparison
  legend scrolls beside the plot when the panel is at least 720px wide and starts
  collapsed on smaller panels. Both can be toggled manually.

## 5. Animations & micro-interactions

The [animation helpers](../src/phoresis_ui/static/phoresis_ui/js/animations.js) handle
the button ripple, CountUp, HTMX progress and view transitions. Both page families load
`reduced-motion.css`. The app imports it into the Tailwind build and standalone pages
link it through Django static storage. The reduced-motion preference also skips the
CountUp import, ripple creation and view transitions.

## 6. Light / Dark mode

Before first paint, the script in `components/base.html` resolves a valid local choice,
then the profile preference, then the system setting for `auto`. The resolved palette
goes into `data-theme` and the choice into `data-user-theme`. Alpine reads that choice
to avoid changing the theme a second time. A signed-in change also posts to
`/accounts/theme/`. Use the guarded storage helpers in `alpine-init.js` for preferences.

## 7. Icon system

`{% load ui_icons %}` makes `{% icon "image" size=20 %}` available.
The local [Lucide sprite](../src/phoresis_ui/static/phoresis_ui/icons/lucide.svg)
contains a subset of names. Check the symbol before using a new one. The
[icon tag](../src/phoresis_ui/templatetags/ui_icons.py) also inlines the custom domain
icons from `phoresis_ui/icons/custom/`. Give icon-only buttons an accessible name.

## 8. Phoresis app icon

The Phoresis app icon is a gradient lane silhouette overlaid with three horizontal bands tinted at the brand colors (accent blue, gel magenta, MW-ref green). The source vector lives at `assets/icons/phoresis.svg`. Raster outputs (`.ico`, `.png` at 16/32/48/256 px, plus the macOS-style mask SVG used in the Windows shortcut) are generated by `tools/generate_app_icon.py`, which uses Pillow only — no ImageMagick dependency, so it runs as part of `uv run` on a vanilla install.

## 9. Accessibility checklist

- Walk the page with Tab, Shift+Tab and Escape. Check focus rings at the edges of scrolling panels.
- Try both themes with browser storage blocked. Check labels against tinted backgrounds and
  white text on filled buttons. Use at least 4.5 to 1 contrast for normal text.
- Test long filenames, email addresses, open filters, empty tables and populated tables at 320px.
- Check motion preferences, text alternatives for icons and explicit status labels.

## 10. Adding a new component

1. **Define the templatetag** in `src/phoresis_ui/templatetags/ui_components.py`. Use `format_html()` for any caller-supplied arg (it auto-escapes); use `mark_safe()` only for trusted constants the templatetag itself controls.
2. **Add a partial** at `src/phoresis_ui/templates/components/_<name>.html` only if the component needs Django template features (loops, sub-tags, includes). Otherwise inline the HTML in the templatetag — fewer files, faster to read.
3. **Write a test** in `src/phoresis_ui/tests/test_components.py`. Assert the key DOM attributes (variant classes, `aria-*`, role) using `RequestFactory` + `Template().render()`.
4. **Document** the component in this file's §3 catalogue: usage example, variants, accessibility notes.

## 11. Browser checks

From an isolated development checkout with a test database and [LFS assets](MODELS.md), build the local assets and
run the optional [Playwright tests](../tools/test_responsive.py). Playwright is a test
tool only. With Chrome already installed, the following commands use the project lockfile and add Playwright only for the test run.

```sh
git lfs pull
npm run build:css
PHORESIS_BROWSER=chrome uv run --frozen --extra dev --with playwright python -m pytest tools/test_responsive.py
```

Omit `PHORESIS_BROWSER` to use Playwright's installed Chromium. The tests use Django's
live test server and generated accounts. They exercise page widths, table scrolling,
filters, theme selection with storage blocked, keyboard navigation, sidebar pinning
and text contrast for two button variants and seven badge variants.
Append `-k workbench` to check the four panels, axis labels, legends and dialogs with
synthetic data and long names. These checks cover compact windows, laptops, ultrawide
displays and 4K. To exercise the annotation rail, context menus and paired panels
together, append `-k "tool_rail or context or expanded_panels"`. These tests check
tool selection through a resize, Escape handling, trace pinning, lane selection
after zooming and dragging, and restoration of the original layout.

The SAM 2.1 test runs both ONNX graphs on a synthetic rectangle, cancels a preview,
then applies a second preview and checks the saved outline after reloading.
The lane tests compare automatic selection with forced CPU on a synthetic grid.
The band test checks the preview without saving. Set `PHORESIS_EXPECT_WEBGPU=1`
in the command above to require WebGPU on the automatic path. For layout checks
without model files, append `-k "not sam2 and not model_device"` to the command.
Exercise adapter denial, device loss and failed retries independently with
`node src/gel_analyzer/static/gel_analyzer/js/gel-viewer/__tests__/onnx-session.test.js`.
