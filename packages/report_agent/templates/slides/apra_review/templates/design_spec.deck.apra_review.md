---
deck_id: apra_review
kind: deck
category: scenario
summary: Academic project phase-review and viva decks built from an APRA project report, presented to a guide and review panel.
keywords: [academic, project review, viva, report summary, literature survey]
primary_color: "#0F4761"
canvas_format: ppt169
canvas_width: 1280
canvas_height: 720
canvas_viewbox: "0 0 1280 720"
replication_mode: standard
native_structure_mode: structured
page_count: 10
placeholders:
  01_cover: ["{{TITLE}}", "{{SUBTITLE}}", "{{AUTHOR}}", "{{GUIDE}}", "{{DEPARTMENT}}", "{{DATE}}"]
  02_toc: ["{{PAGE_TITLE}}", "{{TOC_ITEM_1_TITLE}}", "{{PAGE_NUM}}"]
  03_chapter: ["{{CHAPTER_NUM}}", "{{CHAPTER_TITLE}}", "{{CHAPTER_DESC}}"]
  04a_content_bullets: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  04b_content_bullets_figure: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{CAPTION}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  04c_content_figure: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{CAPTION}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  04d_content_table: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{CAPTION}}", "{{CONTENT_AREA}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  04e_content_lit_survey: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{CONTENT_AREA}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  04f_content_references: ["{{PROJECT_TITLE}}", "{{ACADEMIC_YEAR}}", "{{PAGE_TITLE}}", "{{CONTENT_AREA}}", "{{DEPARTMENT}}", "{{PAGE_NUM}}"]
  05_ending: ["{{THANK_YOU}}", "{{ENDING_SUBTITLE}}", "{{CONTACT_INFO}}"]
---

# APRA Phase Review — Design Specification

## I. Template Overview

| Application context | Definition |
|---|---|
| Recurring presentation family | Phase reviews, mid-term reviews and final viva presentations of an engineering project, summarising the project report chapter by chapter |
| Intended audiences and outcomes | Project guide and review panel; they follow the work's problem, survey, design and results and question the team |
| Delivery and reading assumptions | Presented on a classroom projector, 12–25 slides; the deck is also shared as a file afterwards |
| Representative narrative/page roles | Cover with team and guide, agenda, chapter dividers, bullet points, a figure from the report, a report table, the literature survey comparison, references, thank-you |

- Light academic theme taken from the APRA Phase-I report: white pages, deep blue titles, a thin blue rule under the running header and above the footer (as on the report's chapter pages), gold accent bars.
- Chapter dividers and the closing slide invert to a deep blue field so the chapter rhythm is visible from the back of the room.

## II. Color Scheme

| Role | HEX | Use |
|---|---|---|
| Primary | `#0F4761` | Titles, header/footer rules, divider and ending backgrounds (the report's heading colour) |
| Secondary | `#38761D` | Course / phase line on the cover (the report cover's university line) |
| Accent | `#BF9000` | Short accent bars, chapter numbers, year on the cover (the report cover's guide block) |
| Ink | `#1F2937` | Body text, captions |
| Muted | `#6B7280` | Running header, footer, placeholder hints |
| Tint | `#EEF3F8` | Figure frame, table bands |
| On dark | `#D6E2EC` | Secondary text on the blue fields |

## III. Typography

- Titles: Cambria (serif, echoing the report's Times New Roman), bold; fallback Georgia.
- Body, captions, header/footer: Calibri; fallback Arial.
- Body baseline 22 px on bullet slides, 20 px beside a figure, 15 px for references; captions 16 px bold italic like the report's figure captions.

## IV. Signature Design Elements

- Running header: project title (left, italic) and academic year (right, italic) over a 1.5 px blue rule at y 58; footer: department (left) and slide number (right, bold blue) under a rule at y 668 — the report's chapter-page chrome.
- Gold 72 × 4 accent bar under every content title.
- Captions follow the report: "Figure n.m – text" centred under figures, "Table n.m: text" above tables.
- Cover: two logo picture slots (university square, college wide) filled per report; deep blue footer band carrying department and year.
- Content zone y 152–656; tables are native PowerPoint tables placed in the object slot frame.

## V. Page Roster

| File | Layout key / picker name | Role and character | Slots (bounds x y w h) |
|---|---|---|---|
| `01_cover.svg` | `cover` / APRA Cover | White cover, logos top, large serif title, team and guide columns, blue footer band | picture idx1 university logo 56 36 96 96; picture idx2 college logo 880 50 344 72; subtitle idx3 course/phase 56 168 1168 36; title 56 212 1168 160; body idx4 team 56 420 580 196; body idx5 guide 684 420 540 196; body idx6 department 56 664 900 44; date idx7 year 1004 664 220 44 |
| `02_toc.svg` | `toc` / APRA Agenda | Blue side panel with the title, numbered chapter list on white | title 56 200 300 90; body idx1 list 456 72 768 576; body idx13 slide number |
| `03_chapter.svg` | `chapter` / APRA Chapter Divider | Full blue field, gold chapter number, white title, section list | body idx1 number 96 96 400 200; title 96 300 1088 90; body idx2 sections 96 424 1088 200 |
| `04a_content_bullets.svg` | `content_bullets` / APRA Bullets | Header/footer chrome, one wide bullet column (5–7 bullets) | chrome; body idx1 56 160 1168 488 |
| `04b_content_bullets_figure.svg` | `content_bullets_figure` / APRA Bullets and Figure | Bullets left, framed figure right with caption | chrome; body idx1 56 160 560 488; picture idx2 660 172 552 432; body idx3 caption 648 620 576 36 |
| `04c_content_figure.svg` | `content_figure` / APRA Full Figure | One large figure with centred caption | chrome; picture idx2 140 156 1000 448; body idx3 caption 140 612 1000 40 |
| `04d_content_table.svg` | `content_table` / APRA Table | Caption above, native table in the object frame | chrome; body idx3 caption 56 152 1168 36; object idx2 table 56 196 1168 456 |
| `04e_content_lit_survey.svg` | `content_lit_survey` / APRA Literature Survey Table | Widest table frame for the six-column survey (Title of the paper, Author(s), Year, Methodology, Drawbacks, Improvements), 3–4 papers per slide, continued slides tagged | chrome; body idx3 tag 1048 98 168 26; object idx2 table 32 152 1216 504 |
| `04f_content_references.svg` | `content_references` / APRA References | Compact IEEE list beside a gold rule | chrome; body idx1 80 160 1144 488 |
| `05_ending.svg` | `ending` / APRA Thank You | Blue field, centred thank-you, gold subtitle, team line | title 140 200 1000 120; subtitle idx1 140 396 1000 50; body idx2 140 470 1000 150 |

Chrome on every `04*` page: body idx10 project title 56 22 820 30; body idx11 year 1004 22 220 30; title 56 72 1168 60; body idx12 department 56 676 820 30; body idx13 slide number 1104 676 120 30. Running header, footer and slide number are ordinary body slots so a filler that adds slides from a Layout can write them.

## VI. Assets

| File | Use |
|---|---|
| `images/picture_placeholder.png` | Neutral preview for figure picture slots |
| `images/logo_square_placeholder.png` | Preview for the university logo slot |
| `images/logo_wide_placeholder.png` | Preview for the college logo slot |

No college or university logo is part of the template; each report supplies its own.

## VII. Placeholder Overrides

Frontmatter `placeholders:` lists each prototype's markers. Added names: `{{GUIDE}}`, `{{DEPARTMENT}}`, `{{PROJECT_TITLE}}`, `{{ACADEMIC_YEAR}}`, `{{CAPTION}}`.
