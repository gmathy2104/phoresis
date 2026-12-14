# `dashboard`

Phoresis landing page — KPI cards + recent gels + quick actions.

## Purpose

Single home view (`/`) showing:
- 4 KPI cards (total gels, total analyses, pending, new in 7d) — animated via CountUp.js.
- Up to 6 recent gels grid with thumbnails.
- Empty state with upload CTA when no gels exist yet.

## Public surface

- `dashboard:home` — `/` (signed in; an anonymous visitor is sent to the welcome page).
- `dashboard:welcome` — `/welcome/`, the one page open without signing in. It draws a gel computed in
  `welcome.py` (a seeded ladder and textbook proteins, placed by the log-MW relation), never an uploaded image;
  the counts and the links into the pages are for a signed-in account.
- `dashboard:errors` — `/errors/`, what broke on this install, for superusers only (403 for anyone else; the link is
  in the account menu of the top bar). One line per error, the selected one in a panel, "Mark resolved" with a note.
  Computed by `phoresis_core.error_board`; `dashboard:errors_action` (POST) is what its buttons do.
- `services.get_kpis()` and `services.get_recent_gels(limit=6)` are reusable from any app that wants the same aggregates.

## Key files

| File | Purpose |
|---|---|
| `views.py` | home_view, welcome_view |
| `welcome.py` | the drawn gel of the welcome page: lanes, profiles, standard curve, shares |
| `templates/dashboard/welcome.html`, `static/dashboard/{css/welcome.css,js/welcome.js}` | the welcome page (prefix `.wel-`, plain CSS on the design tokens, no Tailwind class) |
| `errors.py` | errors_view, errors_action_view (superusers) |
| `templates/dashboard/errors.html` + `_errors_*.html`, `templatetags/error_board_tags.py`, `static/dashboard/{css/errors.css,js/errors.js}` | the errors page (prefix `.erd-`, plain CSS on the design tokens) |
| `services.py` | get_kpis(), get_recent_gels() |
| `templates/dashboard/home.html` | KPI grid + recent gels |
| `nav.py` | Dashboard registration in nav_registry (Management group, shortcut `D`) |

## Integration

- Imports `gel_analyzer.models.GelImage` and `GelAnalysis` lazily inside `services.py` to avoid circular imports if dashboard ever loads before gel_analyzer.
- Adding a new KPI card: extend `services.DashboardKPIs` and add a `{% kpi %}` cell in the template grid.
