# ArsenEye: Design System

World: **staff gauge · warning scale** (ไม้วัดระดับน้ำ). It comes from Irrigation Department water-level gauge boards and flood warning signs. Every result is read as a position on a gauge. Mode: Operate (a working app), with light and dark designed together.

Source of truth: `app/static/css/app.css` (tokens) and `app/templates/_macros.html` (components). Direction contract: `.impeccable/briefs/app.md`.

## Color

Strategy: **the blue lives in the data, not the frame** (Impeccable critique, 2026-11-22). Near-neutral cool-white ground, a calm deep-blue rail, and bright sky blue only on the primary button, the gauge pointer, the U pin, chart lines and focus. The team pinned the sky-blue palette (no black and white). Every pair passes AA.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--ground` | `#f4f7fa` | `#0b1118` | Page background (near-neutral) |
| `--plate` | `#ffffff` | `#111c28` | Inputs, gauge face, chart area |
| `--ink` | `#0b2a45` | `#e4f1fb` | Text, gauge ticks (navy) |
| `--ink-2` / `--ink-3` | `#3a5873` / `#4c6882` | `#a8c2d8` / `#8aa4bb` | Secondary text / table headers, hints |
| `--rail` | `#0d3b60` | `#0a2a45` | Menu rail; the active item is a light tint with a `--rail-accent` icon (no white pill) |
| `--sky` | `#0a6fbd` | `#56b6f2` | Primary button, focus, U pin, first chart series, checkboxes/radios |
| `--green` / `--yellow` / `--red` | `#17784c` / `#f2b705` / `#d0302a` | `#45c487` / `#ffc933` / `#ff5a4f` | Low / near limit / over limit **only** |
| `--hatch` | `#0b2a45` | `#141000` | Stripes in the near-limit zone (a fixed color so they don't fade in dark mode) |

Signal-color rules:
- On every gauge, **only the zone the reading falls in is lit**; the other zones fade to 22%.
- The pointer and the big number take the level color (red/green; yellow uses `--yellow-ink` text).
- Over-limit rows on the station board get a 6% red wash.
- Values above the scale show a "> 20" pointer at the end of the gauge, not an outline on 10–20.
- Text on yellow always uses `--yellow-ink`.

## Typography

- UI and Thai body text: **Anuphan**, 17px body (raised from 15px so it reads easily on a laptop during the demo)
- Numbers and readings: **Barlow Semi Condensed** (`.num`, `--num`), tabular figures
- Fixed scale: h1 1.95rem · h2 1.22rem · tables 1rem · gauge labels .95rem · small .9rem (≈15px; nothing goes below that)
- Weight 700 only for h1, the big result number and the pointer. Table headers 500 in `--ink-3`. Links in tables are not underlined (underline on hover).
- Chemistry notation uses real subscripts: ΔA*<sub>รวม</sub>, A*<sub>U</sub>, P<sub>dark</sub> (`<sub>`); never variable names with `_`.

## Shape and spacing

- Corners: `--r: 3px`
- One layout language: sections separated by rules (heading + 1px `--rule-2`), never floating cards. `.card` is a ruled section with no background.
- Lines: 1px `--rule-2` under page headings, section headings and table headers; 1px `--rule` between rows
- Content area up to 1680px wide; the station board on the first page spans the full width so the gauge is long (≈600px at a 1470px screen)
- No soft shadows (only the map markers have a small shadow)

## Components

- **Gauge** `gauge(run)`: 0–20 µg/L with marks at 5 and 10 and a green / yellow-black / red zone band. When the number may be shown: a pointer plus the value. When it may not: an outline around the level's range. When there is no result: faded.
- **Level chip** `level_badge(run, full)`: a 3-segment mini gauge with the label. Tables use the short label; result pages use `full=true` for the detail.
- **QC plate** `qc_badge`: VALID = navy outline · RETRY = yellow · INVALID = red
- **U/O/R mechanism** `mechanism(run)`: A* scale with U/O/R pins and ΔA* brackets (R = gray-blue, U = sky blue, O = navy; ΔA*_total in red)
- **Screening note** `screening_note()`: sits under every result. A permanent line at the bottom of the rail repeats it on every page.
- **Map**: square sign plates colored by level on grayscale tiles (inverted in dark mode), so the markers carry the only color
- **Charts**: square points, a blue/neutral series ramp (`AE.palette()`), dashed lines from the 5th series on, and level zone bands on concentration charts
- **Form controls**: custom select (chevron), checkbox and radio in `--sky`; disabled buttons use `--plate-2` and `--ink-3` (no opacity fade)

## Refused (do not bring back)

Stat-card grids, pill badges with dots, emoji or Unicode glyphs as icons, soft shadows on cards, a small label above headings, the same yellow warning box at the top of every page, text smaller than about 15px.
