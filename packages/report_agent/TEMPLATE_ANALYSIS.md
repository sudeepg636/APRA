# VTU template analysis (MINI_PROJECT_REPORT.docx)

| Item | Finding |
|---|---|
| Page | A4 (11906 x 16838 twips) |
| Margins (body) | L/R 2.54 cm, T/B 1.9 cm, header 1.25 cm, footer 0.76 cm |
| Margins (cover) | very tight: L 1.25, R 1.0, T/B 0.75 cm |
| Page border | single line, 3 pt, offset 24 pt from page edge, all four sides, every section |
| Font | Times New Roman everywhere (2587 uses); Segoe UI Symbol/Emoji only for bullets |
| Body text | 12 pt, justified (304 paragraphs), line spacing 1.5 |
| Other sizes seen | 13, 14, 16, 18, 20, 22 pt for headings / cover |
| Colours | C00000 red (names, front-matter titles), 538135 green (university, title), 006FC0 blue (degree, CERTIFICATE), 9E7500 gold (guide) |
| Page numbers | Front matter lowerRoman (i, ii, iii...), main matter decimal starting at Chapter I |
| Header (main matter) | Project title in caps (left) ... academic year (right) |
| Footer | "Dept. of CSE(IoT&CSBT)" (left) ... page number (right) |
| Sections | 4 Word sections: cover (title page differs) / front matter / main body / end |
| Captions | "Figure 4.2: ..." using Word SEQ Figure fields, centred, below figure |
| Tables | 1 table (Index), TableGrid style, 3 columns CHAPTER / ACTIVITIES / PAGE NO. |
| Images | 64 drawings (logos, screenshots, diagrams) |
| Order | Cover, Certificate, Declaration, Acknowledgement, Abstract, Index, Chapters I-VII, References, Appendix, Project Gallery |
| Chapters | I Introduction, II Analysis and System Requirement, III System Design and Modelling, IV Implementation, V Testing & Result, VI Conclusion, VII SDG |

## Issues in the template itself (the agent should not copy these)
- Hard line breaks inside paragraphs (Abstract, Need for the Project): text is broken line by line, so it reflows badly.
- Chapter headings use a custom "heading" style, not Word's built-in Heading 1-3, so Word cannot build an automatic TOC from them. The agent will use real heading styles and a real TOC.
- The Index page numbers are typed by hand. The agent will compute them.
- Typos ("REQUIRMENT", "GALERY") and the Acknowledgement mixes "I/my" with "we/our". Worth fixing in your own report.
- Heading 2/3 styles in styles.xml are Word defaults (blue, Calibri-style theme font) and are not used.
