"""Stage 5 - VTU front matter generated from Meta (no LLM involved, so names/USNs can never be garbled).

expand_front_matter(spec) returns the section list with cover, certificate, declaration, acknowledgement,
index (and list of figures / tables when the report has any) added in preset order. Sections you wrote
yourself always win; only missing ones are generated. Switch on with  "auto_front_matter": true  in the spec.
Text overrides: spec.front_matter_text = {"acknowledgement": "para one\n\npara two", "certificate": ..., "declaration": ...}
"""
from __future__ import annotations
import re
from pathlib import Path
from .presets import load_preset
from .spec import (ReportSpec, Meta, Section, Paragraph, Run, TextStyle, ImageBlock, SignatureBlock, Signer,
                   Spacer, Figure, Diagram, TableBlock)

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "logos"
GENERATED = ("cover", "certificate", "declaration", "acknowledgement", "toc")
OPTIONAL_LISTS = ("list_of_figures", "list_of_tables")

# ---------------------------------------------------------------- small builders
def _dash(s: str) -> str:
    return re.sub(r"\s+-\s+", " \u2013 ", s or "")

def R(text: str, **style) -> Run:
    sup = style.pop("sup", False)
    return Run(text=text, style=TextStyle(**style) if style else None, superscript=sup)

def P(runs, align="center", size=None, before=0, after=0, ls=1.0, **style) -> Paragraph:
    runs = [R(runs, **style)] if isinstance(runs, str) else runs
    return Paragraph(text=runs, style=TextStyle(align=align, size_pt=size, space_before_pt=before,
                                                space_after_pt=after, line_spacing=ls))

def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

def _ordinal(sem: str) -> list[Run]:
    m = re.fullmatch(r"\s*(\d+)\s*(st|nd|rd|th)?\s*", sem or "")
    if not m: return [R(sem)]
    n = m.group(1)
    suf = m.group(2) or ("th" if 10 <= int(n) % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(int(n) % 10, "th"))
    return [R(n), R(suf, sup=True)]

def _logo(path: str | None, default: str, preset: dict | None = None, key: str = "") -> str | None:
    """meta path > the saved template's own logo ("" = that format has none) > the built-in VTU asset."""
    if path: return path
    logos = (preset or {}).get("logos")
    if logos is not None and key in logos:
        v = logos[key]
        return v if v and Path(v).exists() else None
    p = ASSETS / default
    return str(p) if p.exists() else None

def _no_logo(preset: dict, key: str) -> bool:
    """True when the template says it has no such logo, so a missing one is not worth a warning."""
    return (preset.get("logos") or {}).get(key, None) == ""

def _words(meta: Meta) -> dict:
    """I/we agreement: a single student writes 'I', a team writes 'we'."""
    one = len(meta.students) == 1
    return {"I": "I" if one else "We", "i": "I" if one else "we", "my": "my" if one else "our",
            "My": "My" if one else "Our", "me": "me" if one else "us", "am": "am" if one else "are"}

def _course(meta: Meta) -> str:
    name = (meta.course_name or "").upper()
    return f"{name} ({meta.course_code})" if name and meta.course_code else (name or meta.course_code or "")

def _guide_line(meta: Meta) -> str:
    g = meta.guide or meta.hod
    if not g: return ""
    return _dash(", ".join(x for x in (g.name, g.designation, g.department or meta.department) if x))

def _override(spec: ReportSpec, kind: str) -> list[Paragraph] | None:
    t = spec.front_matter_text.get(kind)
    if not t: return None
    return [Paragraph(text=re.sub(r"\s*\n\s*", " ", part).strip()) for part in re.split(r"\n\s*\n", t.strip()) if part.strip()]

# ---------------------------------------------------------------- template wording (preset "front_text")
def _values(m: Meta) -> dict:
    """Placeholder values for preset front_text paragraphs: {title}, {students_usn}, {guide_name}, ..."""
    st = [f"{s.name} USN {s.usn}" for s in m.students]
    students_usn = ("Mr./Ms. " + (", ".join(st[:-1]) + ", and " + st[-1] if len(st) > 1 else st[0])) if st else ""
    g, h, c = m.guide, m.hod, m.coordinator
    return {"title": m.title, "students_usn": students_usn, "students": _join([s.name for s in m.students]) if m.students else "",
            "institution": m.institution, "institution_title": m.institution.title(),
            "degree": m.degree, "branch": _dash(m.branch), "branch_full": _dash(m.branch_full or m.branch),
            "university": m.university, "academic_year": m.academic_year, "department": _dash(m.department),
            "course_code": m.course_code or "", "course_name": m.course_name or "",
            "guide_name": g.name if g else "", "guide_designation": g.designation if g else "",
            "guide_department": _dash((g.department if g else "") or m.department),
            "hod_name": h.name if h else "", "principal": m.principal or "",
            "coordinator_name": c.name if c else "", "coordinator_designation": c.designation if c else "",
            "place": m.place, "I": _words(m)["I"], "we": _words(m)["i"], "our": _words(m)["my"]}


def _fill(text: str, m: Meta) -> str:
    """Fill {placeholders}. A ((optional part)) is dropped when any placeholder inside it is empty."""
    vals = _values(m)
    sub = lambda s: re.sub(r"\{(\w+)\}", lambda x: str(vals.get(x.group(1), x.group(0))), s)
    def opt(x):
        keys = re.findall(r"\{(\w+)\}", x.group(1))
        return sub(x.group(1)) if all(vals.get(k) for k in keys) else ""
    return sub(re.sub(r"\(\((.*?)\)\)", opt, text, flags=re.S))


def _text_paras(paras: list[str], m: Meta, after: float = 10) -> list[Paragraph]:
    return [Paragraph(text=_fill(t, m), style=TextStyle(line_spacing=1.5, align="justify", space_after_pt=after))
            for t in paras if _fill(t, m).strip()]


def _title_line(preset: dict, kind: str, text: str) -> Paragraph:
    ft = preset.get("front_matter_titles", {}).get(kind, {})
    return P(text, size=ft.get("size_pt", 14), before=6, after=12, bold=True, underline=ft.get("underline", False),
             color=ft.get("color"))


def _signer(role: str, m: Meta, place: str) -> Signer | None:
    if role == "guide" and m.guide:
        return Signer(label="Project Guide", name=m.guide.name, designation=place)
    if role == "hod" and m.hod:
        return Signer(label=f"HoD, {_dash(m.hod.department or m.branch)}", name=m.hod.name, designation=place)
    if role == "principal" and m.principal:
        return Signer(label="Principal", name=m.principal, designation=place)
    if role == "coordinator" and m.coordinator:
        return Signer(label="Project Coordinator", name=m.coordinator.name, designation=place)
    return None


def _cover_text(spec: ReportSpec, preset: dict, ct: dict, warn: list[str]) -> Section:
    """Cover laid out by the template's own lines (e.g. 'A Major Project Phase – I (BIC685)' / 'Report on')."""
    m, c = spec.meta, preset.get("cover", {})
    green = c.get("university_line", {}).get("color", "538135")
    blue = c.get("degree_block", {}).get("color", "006FC0")
    red = c.get("student_lines", {}).get("color", "C00000")
    gold = c.get("guide_lines", {}).get("color", "9E7500")
    b: list = [P(m.university.upper(), size=c.get("university_line", {}).get("size_pt", 16), bold=True, color=green),
               P(_dash(m.university_address), size=c.get("address_line", {}).get("size_pt", 14), bold=True,
                 color=c.get("address_line", {}).get("color", green), after=10)]
    emblem = _logo(m.logo_university, "vtu_emblem.png", preset, "university")
    if emblem: b.append(ImageBlock(path=emblem, width_cm=c.get("logo_university_width_cm", 4.0), space_after_pt=10))
    for line in ct.get("lines_before_title", ["Report on"]):
        b.append(P(_fill(line, m), size=14, bold=True, after=4))
    b += [P(f"“{m.title}”", size=c.get("title_quote", {}).get("size_pt", 16), bold=True,
            color=c.get("title_quote", {}).get("color", green), after=8),
          P("Submitted in partial fulfilment of the requirements for award of degree", size=12, italic=True, after=2),
          P("of", size=12, after=2), P(m.degree.upper(), size=13, bold=True, color=blue, after=2)]
    if m.branch:
        b += [P("In", size=12, after=2), P(_dash(m.branch), size=13, bold=True, color=blue, after=8)]
    if m.students:
        b.append(P(ct.get("by", "By"), size=12, after=4))
        for s in m.students:
            b.append(Paragraph(text=[R(s.name, bold=True, color=red), R("\t"), R(s.usn, bold=True, color=red)],
                               style=TextStyle(align="left", left_indent_cm=4.0, tab_stops_cm=[10.5],
                                               space_after_pt=2)))
    if m.guide:
        b += [P(ct.get("guidance", "Under the guidance of"), size=12, before=10, after=2),
              P(m.guide.name, size=13, bold=True, color=gold, after=1),
              P(m.guide.designation, size=12, bold=True, color=gold, after=1),
              P(_dash(m.guide.department or m.department), size=12, bold=True, color=gold)]
    logo = _logo(m.logo_college, "college_logo.png", preset, "college")
    b += _institution_banner(m, preset, logo, warn, spacing_before=16)
    return Section(id="cover", kind="cover", page_numbering="roman", layout="cover", blocks=b)


def _certificate_text(spec: ReportSpec, preset: dict, ct: dict, warn: list[str]) -> Section:
    m = spec.meta
    b: list = _institution_banner(m, preset, _logo(m.logo_college, "college_logo.png", preset, "college"), warn)
    b.append(_title_line(preset, "certificate", "CERTIFICATE"))
    b += _text_paras(ct.get("paragraphs", []), m)
    b.append(Spacer(lines=3))
    signers = [s for s in (_signer(r, m, ct.get("signer_place", "")) for r in ct.get("signers", ["guide", "hod"])) if s]
    if signers: b.append(SignatureBlock(signers=signers))
    if ct.get("examiners"):
        b += [Spacer(lines=1),
              Paragraph(text=[R("Name of the Examiners", bold=True), R("\t"), R("Signature with date", bold=True)],
                        style=TextStyle(align="left", tab_stops_cm=[10.0], space_after_pt=14))]
        for i in range(1, int(ct["examiners"]) + 1):
            b.append(Paragraph(text=[R(f"{i}.  " + "_ " * 17), R("\t"), R("_ " * 15)],
                               style=TextStyle(align="left", tab_stops_cm=[10.0], space_after_pt=14)))
    return Section(id="certificate", kind="certificate", title="CERTIFICATE", show_title=False,
                   page_numbering="roman", blocks=b)


def _declaration_text(spec: ReportSpec, preset: dict, ct: dict, warn: list[str]) -> Section:
    m = spec.meta
    b: list = _text_paras(ct.get("paragraphs", []), m)
    b += [Spacer(lines=2), P(ct.get("sign_line", "Signature of the Students"), align="right", size=12, bold=True,
                             after=10)]
    for i, s in enumerate(m.students, 1):
        b.append(Paragraph(text=[R(f"{i}. {s.name}"), R("\t"), R(f"USN: {s.usn}")],
                           style=TextStyle(align="left", tab_stops_cm=[7.0], space_after_pt=6)))
    return Section(id="declaration", kind="declaration", title="DECLARATION", page_numbering="roman", blocks=b)


def _acknowledgement_text(spec: ReportSpec, preset: dict, ct: dict, warn: list[str]) -> Section:
    m = spec.meta
    b: list = _text_paras(ct.get("paragraphs", []), m)
    if ct.get("sign_off", True):
        b.append(Spacer(lines=1))
        for s in m.students:
            b.append(P(f"{s.name} ({s.usn})", align="right", size=12, bold=True, after=2))
    return Section(id="acknowledgement", kind="acknowledgement", title="ACKNOWLEDGEMENT",
                   page_numbering="roman", blocks=b)


_TEXT_BUILDERS = {"cover": _cover_text, "certificate": _certificate_text, "declaration": _declaration_text,
                  "acknowledgement": _acknowledgement_text}


# ---------------------------------------------------------------- sections
def cover(spec: ReportSpec, preset: dict, warn: list[str]) -> Section:
    m, c = spec.meta, preset.get("cover", {})
    green, blue, red, gold = (c.get(k, {}).get("color", d) for k, d in (
        ("university_line", "538135"), ("degree_block", "006FC0"), ("student_lines", "C00000"), ("guide_lines", "9E7500")))
    b: list = [P(m.university.upper(), size=c.get("university_line", {}).get("size_pt", 16), bold=True, color=green),
               P(_dash(m.university_address), size=c.get("address_line", {}).get("size_pt", 14), bold=True, color=green, after=14)]
    emblem = _logo(m.logo_university, "vtu_emblem.png", preset, "university")
    if emblem: b.append(ImageBlock(path=emblem, width_cm=c.get("logo_university_width_cm", 4.5), space_after_pt=18))
    elif not _no_logo(preset, "university"): warn.append("cover: university emblem not found (set meta.logo_university or run scripts/extract_logos.py)")
    b += [P("Project on", size=15, bold=True, before=10, after=4),
          P(f"\u201c{m.title}\u201d", size=c.get("title_quote", {}).get("size_pt", 16), bold=True, color=green, after=8),
          P("Submitted in partial fulfilment of the requirements for award of degree", size=13, italic=True, after=4),
          P("Of", size=13, after=4),
          P(m.degree.upper(), size=13, bold=True, color=blue, after=4)]
    if m.branch:
        b += [P("In", size=13, after=4), P(_dash(m.branch), size=13, bold=True, color=blue)]
    if m.students:
        b.append(P("Submitted By", size=13, before=18, after=4))
        for i, st in enumerate(m.students, 1):
            b.append(P(f"{i}. {st.name.upper()} \u2013 {st.usn}", size=13, bold=True, color=red, after=3))
    g = m.guide
    if g:
        b.append(P("Under the Guidance of", size=13, before=18, after=4))
        b += [P(g.name, size=13, bold=True, color=gold, after=2), P(g.designation, size=13, bold=True, color=gold, after=2)]
        if g.department or m.department:
            b.append(P(_dash(g.department or m.department), size=13, bold=True, color=gold))
    logo = _logo(m.logo_college, "college_logo.png", preset, "college")
    b += _institution_banner(m, preset, logo, warn, spacing_before=40)
    return Section(id="cover", kind="cover", page_numbering="roman", layout="cover", blocks=b)

def _institution_banner(m: Meta, preset: dict, logo: str | None, warn: list[str], spacing_before: float = 0) -> list:
    c = preset.get("cover", {})
    out: list = []
    if logo: out.append(ImageBlock(path=logo, width_cm=c.get("logo_width_cm", 13.0), space_after_pt=2,
                                    space_before_pt=spacing_before))
    elif m.institution: out.append(P(m.institution.upper(), size=14, bold=True, color="C00000", before=spacing_before))
    if logo is None and not m.logo_college and not _no_logo(preset, "college"):
        warn.append("college logo not found (set meta.logo_college); using the institution name as text")
    if m.branch:
        out.append(P(f"Department Of {_dash(m.branch)}", size=13, color=c.get("department_line", {}).get("color", "A50000")))
    if m.institution_approval:
        out.append(P(m.institution_approval, size=10.5, color=c.get("approval_line", {}).get("color", "2E5C8A")))
    if m.institution_address:
        out.append(P(_dash(m.institution_address), size=10.5, color=c.get("approval_line", {}).get("color", "2E5C8A")))
    return out

def certificate(spec: ReportSpec, preset: dict, warn: list[str]) -> Section:
    m = spec.meta
    b: list = _institution_banner(m, preset, _logo(m.logo_college, "college_logo.png", preset, "college"), warn)
    ft = preset.get("front_matter_titles", {}).get("certificate", {})
    b.append(P("CERTIFICATE", size=ft.get("size_pt", 14), before=22, after=6, bold=True, underline=ft.get("underline", True),
               color=ft.get("color", "006FC0")))
    over = _override(spec, "certificate")
    if over:
        b += over
    else:
        names = [R(f"{s.name} ({s.usn})", bold=True, color="C00000") for s in m.students]
        who: list[Run] = []
        for i, r in enumerate(names):
            who.append(r)
            if i < len(names) - 2: who.append(R(", "))
            elif i == len(names) - 2: who.append(R(" and "))
        runs = [R("This is to certify that the course work entitled "), R(f"\u201c{m.title}\u201d", bold=True),
                R(f" of subject \u201c{_course(m)}\u201d is a bonafide work carried out by "), *who]
        if m.semester:
            runs += [R(", students of "), *_ordinal(m.semester), R(f" Sem {_dash(m.branch)},")]
        runs += [R(" in partial fulfilment for the award of "), R(m.degree, bold=True), R(" in "),
                 R(_dash(m.branch_full or m.branch), bold=True), R(" of "), R(m.university, bold=True),
                 R(f", Belagavi, for the academic year {m.academic_year}.")]
        b.append(Paragraph(text=runs, style=TextStyle(space_before_pt=14, line_spacing=1.5, align="justify")))
    b.append(Spacer(lines=4))
    signers = [Signer(label="Sign. of Guide", name=m.guide.name, designation=m.guide.designation,
                      department=_dash(m.guide.department or m.department))] if m.guide else []
    if m.hod:
        signers.append(Signer(label="Signature of the HoD", name=m.hod.name, designation=m.hod.designation,
                              department=_dash(m.hod.department or m.department)))
    if signers: b.append(SignatureBlock(signers=signers))
    return Section(id="certificate", kind="certificate", title="CERTIFICATE", show_title=False,
                   page_numbering="roman", blocks=b)

def declaration(spec: ReportSpec, preset: dict, warn: list[str]) -> Section:
    m, w = spec.meta, _words(spec.meta)
    over = _override(spec, "declaration")
    b: list = [Spacer(lines=1)]
    if over:
        b += over
    else:
        guide = _guide_line(m)
        runs = [R(f"{w['I']}, hereby declare that the project titled "), R(f"\u201c{m.title}\u201d", bold=True),
                R(f" of subject \u201c{_course(m)}\u201d is carried out at "), R(m.institution.upper(), bold=True)]
        if guide: runs.append(R(f", under the guidance of {guide}"))
        runs.append(R(f", for partial fulfilment of the degree of {m.degree} in {_dash(m.branch)} under {m.university}, Belagavi."))
        b.append(Paragraph(text=runs, style=TextStyle(line_spacing=1.5, align="justify")))
    b.append(Spacer(lines=1))
    for s in m.students:
        b.append(P(f"{s.name} ({s.usn})", align="left", size=12, bold=True, before=0, after=8, ls=1.5))
    b += [Spacer(lines=1), P("Date:", align="left", size=12, ls=1.5)]
    if m.place: b.append(P(f"Place: {m.place}", align="left", size=12, ls=1.5))
    return Section(id="declaration", kind="declaration", title="DECLARATION", page_numbering="roman", blocks=b)

def acknowledgement(spec: ReportSpec, preset: dict, warn: list[str]) -> Section:
    m, w = spec.meta, _words(spec.meta)
    over = _override(spec, "acknowledgement")
    if over:
        paras = over
    else:
        t: list[list[Run]] = [
            [R(f"{w['I']} would like to express {w['my']} sincere gratitude to everyone who guided and supported {w['me']} "
               f"in the successful completion of this project.")]]
        if m.institution:
            t.append([R(f"{w['I']} {w['am']} grateful to {w['my']} institution, "), R(m.institution, bold=True),
                      R(f", for its ideals and inspiration and for providing {w['me']} with the facilities that helped "
                        f"make this project a success.")])
        if m.principal:
            t.append([R(f"{w['I']} express {w['my']} gratitude to "), R(m.principal, bold=True),
                      R(f", Principal, for being a source of inspiration and for providing an amiable atmosphere to work in.")])
        if m.hod:
            t.append([R(f"{w['I']} would like to express {w['my']} kind gratitude towards "), R(m.hod.name, bold=True),
                      R(f", {m.hod.designation}, {_dash(m.hod.department or m.department)}, and the whole department for providing "
                        f"a conducive environment for the successful completion of this project.")])
        if m.guide:
            t.append([R(f"{w['I']} also extend {w['my']} sincere thanks to {w['my']} guide "), R(m.guide.name, bold=True),
                      R(f", {m.guide.designation}, for the timely suggestions, guidance and co-operation throughout this project.")])
        if m.branch:
            t.append([R(f"It is {w['my']} duty to thank one and all faculty members of the "), R(_dash(m.branch), bold=True),
                      R(f" department who have directly or indirectly supported {w['me']} in accomplishing this project successfully.")])
        t.append([R(f"{w['I']} would also like to thank {w['my']} friends, who helped {w['me']} complete this project.")])
        paras = [Paragraph(text=r, style=TextStyle(space_after_pt=10)) for r in t]
    return Section(id="acknowledgement", kind="acknowledgement", title="ACKNOWLEDGEMENT",
                   page_numbering="roman", blocks=paras)

def index(spec: ReportSpec, preset: dict, warn: list[str]) -> Section:
    return Section(id="toc", kind="toc", title=preset.get("toc", {}).get("title", "INDEX"), page_numbering="roman")

BUILDERS = {"cover": cover, "certificate": certificate, "declaration": declaration,
            "acknowledgement": acknowledgement, "toc": index}

# ---------------------------------------------------------------- assembly
def _has_figures(spec: ReportSpec) -> bool:
    return any(isinstance(b, (Figure, Diagram)) for s in spec.sections for b in s.blocks)

def _has_tables(spec: ReportSpec) -> bool:
    return any(isinstance(b, TableBlock) and b.caption for s in spec.sections for b in s.blocks)

def expand_front_matter(spec: ReportSpec) -> tuple[list[Section], list[str]]:
    """-> (sections with front matter added in preset order, warnings). Existing sections are never altered
    except that the first chapter restarts page numbering at 1 (arabic) after the roman front matter."""
    preset = load_preset(spec.preset)
    warn: list[str] = []
    order = preset.get("front_matter_order", ["cover", "certificate", "declaration", "acknowledgement",
                                              "abstract", "toc", "list_of_figures", "list_of_tables"])
    have: dict[str, list[Section]] = {}
    rest: list[Section] = []
    front_kinds = set(order)
    for s in spec.sections:
        (have.setdefault(s.kind, []) if s.kind in front_kinds else rest).append(s)
    used_ids = {s.id for s in spec.sections}
    front: list[Section] = []
    for kind in order:
        if kind in have:
            front += have[kind]
        elif kind in BUILDERS:
            ft = preset.get("front_text", {})
            if kind in _TEXT_BUILDERS and kind in ft and not spec.front_matter_text.get(kind):
                sec = _TEXT_BUILDERS[kind](spec, preset, ft[kind], warn)   # the template's own wording
            else:
                sec = BUILDERS[kind](spec, preset, warn)
            if sec.id in used_ids: sec = sec.model_copy(update={"id": sec.id + "_auto"})
            front.append(sec)
        elif kind == "list_of_figures" and _has_figures(spec):
            front.append(Section(id="lof_auto", kind="list_of_figures", page_numbering="roman"))
        elif kind == "list_of_tables" and _has_tables(spec):
            front.append(Section(id="lot_auto", kind="list_of_tables", page_numbering="roman"))
    first = next((i for i, s in enumerate(rest) if s.kind == "chapter"), None)
    if first is not None and not rest[first].restart_numbering:
        rest[first] = rest[first].model_copy(update={"restart_numbering": True})
    for s in front:                                   # front matter is always roman-numbered
        if s.page_numbering != "roman":
            front[front.index(s)] = s.model_copy(update={"page_numbering": "roman"})
    return front + rest, warn
