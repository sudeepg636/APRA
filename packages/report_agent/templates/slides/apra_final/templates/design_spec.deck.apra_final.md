---
deck_id: apra_final
kind: deck
category: scenario
summary: Department-branded project presentation decks built from an APRA project report, in the style of the team's APRA_FINAL.pptx.
keywords: [academic, project presentation, department band, literature survey, viva]
primary_color: "#002060"
canvas_format: ppt169
canvas_width: 1280
canvas_height: 720
canvas_viewbox: "0 0 1280 720"
source_canvas_width: 1280
source_canvas_height: 720
source_viewbox: "0 0 1280 720"
replication_mode: standard
native_structure_mode: structured
page_count: 10
placeholders:
  01_cover: ["{{COLLEGE}}", "{{SUBTITLE}}", "{{TITLE}}", "{{AUTHOR}}", "{{COMMITTEE}}", "{{GUIDE}}", "{{DEPARTMENT}}"]
  02_toc: ["{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  03_chapter: ["{{CHAPTER_NUM}}", "{{CHAPTER_TITLE}}", "{{CHAPTER_DESC}}", "{{DEPARTMENT}}"]
  04a_content_bullets: ["{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  04b_content_bullets_figure: ["{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{CAPTION}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  04c_content_figure: ["{{PAGE_TITLE}}", "{{CAPTION}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  04d_content_table: ["{{PAGE_TITLE}}", "{{CAPTION}}", "{{CONTENT_AREA}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  04e_content_lit_survey: ["{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{CONTENT_AREA}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  04f_content_references: ["{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{PAGE_NUM}}", "{{DEPARTMENT}}"]
  05_ending: ["{{THANK_YOU}}", "{{ENDING_SUBTITLE}}", "{{CONTACT_INFO}}", "{{DEPARTMENT}}"]
---

# APRA Final — Design Specification

Rebuilt from `D:\SG\APRA_FINAL.pptx` (10 hand-made slides on one "Title Slide" layout, content in loose text boxes; no reusable layouts to mirror). Layout keys, picker names and slot indices equal `apra_review`'s, so one filler serves both templates.

## I. Template Overview

| Application context | Definition |
|---|---|
| Recurring presentation family | Department project presentations and phase reviews (e.g. BIC685) summarising the project report |
| Intended audiences and outcomes | Project committee and guide; they follow abstract, objectives, survey, requirements and conclusion and question the team |
| Delivery and reading assumptions | Presented on a projector; shared as a file afterwards |
| Representative narrative/page roles | Cover with team and committee, section slides with justified bullets, literature survey table, references |

- Light theme; the full-width navy department band on every slide is the identity. Centred all-caps serif slide titles; Calibri body.

## II. Color Scheme

| Role | HEX | Use |
|---|---|---|
| Primary | `#002060` | Header band (master), chapter/ending bands, cover team/committee/guide text |
| Title | `#7F7F7F` | Slide titles and the cover college name (source renders a lighter grey; darkened for projector contrast) |
| Secondary | `#00589A` | Cover project title, ending subtitle |
| Accent | `#300B97` | Cover course line |
| Ink | `#1F2937` | Body, captions |
| Muted | `#6B7280` | Slide number, continued-table tag |
| Table | `#4472C4` header, `#CFD5EA` / `#E9EBF5` bands | Native tables, as the source's literature survey |

## III. Typography

- Header band and cover display lines: Bahnschrift bold (Bahnschrift Condensed for the cover project title in the source); fallback Arial.
- Slide titles and college name: Times New Roman bold, all caps by the filler.
- Body: Calibri 24 px (20 px beside a figure, 17 px references); the filler justifies body paragraphs.

## IV. Signature Design Elements

- Navy band 0–62 px across every slide with the department name centred in white (body idx12).
- Titles centred under the band; no rules or accent bars.
- Literature survey: compact title under the band and the widest table frame (32 104 1216 572); 7 columns Sl No, Title, Authors, Year, Methodology, Drawbacks, Improvements; blue header row, banded rows.
- Chapter divider and ending reuse the band language as a wide navy strip across the middle.

## V. Page Roster

| File | Layout key / picker name | Role and character | Slots (bounds x y w h) |
|---|---|---|---|
| `01_cover.svg` | `cover` / APRA Cover | Band, college name, centred logo, course line, project title, team left, committee right, guidance line | body idx9 college 40 76 1200 56; picture idx2 logo 540 142 200 152; subtitle idx3 course 40 312 1200 44; title 100 362 1080 74; body idx4 team 60 448 480 196; body idx8 committee 568 448 680 196; body idx5 guide 60 652 900 44 |
| `02_toc.svg` | `toc` / APRA Agenda | Centred title, list | title 40 74 1200 64; body idx1 160 168 960 492; body idx13 |
| `03_chapter.svg` | `chapter` / APRA Chapter Divider | Grey chapter number, white title on a navy strip, section list below | body idx1 40 150 1200 90; title 40 300 1200 100; body idx2 140 472 1000 200 |
| `04a_content_bullets.svg` | `content_bullets` / APRA Bullets | Centred title, wide justified bullets | title; body idx1 60 168 1160 500; body idx13 |
| `04b_content_bullets_figure.svg` | `content_bullets_figure` / APRA Bullets and Figure | Bullets left, figure right, caption | title; body idx1 40 168 580 500; picture idx2 652 168 588 448; body idx3 652 624 588 40; body idx13 |
| `04c_content_figure.svg` | `content_figure` / APRA Full Figure | Large figure, caption | title; picture idx2 140 160 1000 452; body idx3 140 620 1000 44; body idx13 |
| `04d_content_table.svg` | `content_table` / APRA Table | Caption above a native table | title; body idx3 40 160 1200 34; object idx2 32 200 1216 472; body idx13 |
| `04e_content_lit_survey.svg` | `content_lit_survey` / APRA Literature Survey Table | Compact title, continued tag, widest table | title 340 62 600 40; body idx3 1040 66 216 30; object idx2 32 104 1216 572; body idx13 |
| `04f_content_references.svg` | `content_references` / APRA References | Centred title, justified IEEE list | title; body idx1 100 168 1080 500; body idx13 |
| `05_ending.svg` | `ending` / APRA Thank You | Navy strip with thank-you, subtitle and team below | title 140 250 1000 120; subtitle idx1 140 440 1000 50; body idx2 140 500 1000 150 |

Every page also carries body idx12 (department) in the master band; content pages carry body idx13 (slide number) at 1124 680 132 30. Slots that apra_review has and this deck does not (university logo idx1, year idx7, cover department idx6, running header idx10/11) are absent on purpose; the filler removes unfilled slots.

## VI. Assets

| File | Use |
|---|---|
| `images/picture_placeholder.png` | Neutral preview for figure slots |
| `images/logo_square_placeholder.png` | Preview for the cover logo slot |

No logo from the source deck is packaged; each report supplies its own.

## VII. Placeholder Overrides

Frontmatter `placeholders:` lists each prototype's markers. Added names: `{{COLLEGE}}`, `{{COMMITTEE}}`, `{{GUIDE}}`, `{{DEPARTMENT}}`, `{{CAPTION}}`.
