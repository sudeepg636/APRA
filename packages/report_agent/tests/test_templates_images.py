"""Uploaded .docx -> saved template -> report in that format; screenshots + project gallery. Offline (fake model)."""
import base64, io, json, zipfile
from pathlib import Path
import pytest
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image
from report_agent import load_spec, load_preset
from report_agent.agent import Job, AgentError
from report_agent.api import generate_report, add_images, remove_image, list_images
from report_agent.templates import save_template, use_template, list_templates, get_template, delete_template, TemplateError
from report_agent.images import caption_from_filename, import_image, ImageError
from report_agent.export import export_all
from test_agent import Fake, BRIEF

ROOT = Path(__file__).resolve().parent.parent
VTU_DOCX = ROOT / "templates" / "vtu_mini_project_template.docx"

@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    d = tmp_path / "library"
    monkeypatch.setenv("REPORT_TEMPLATES", str(d))
    return d

@pytest.fixture
def meta():
    return load_spec(ROOT / "examples/vtu_full.spec.json").meta

def png(path, size=(800, 500), color="#3366aa", fmt=None, **kw):
    Image.new("RGB", size, color).save(path, fmt, **kw)
    return Path(path)

def custom_docx(path: Path) -> Path:
    """A non-VTU format: US Letter, Arial 11pt, 'Fig. 1 - ...' captions, own chapter names and sections, no logos."""
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21.59), Cm(27.94)
    s.left_margin = s.right_margin = Cm(3.0)
    def para(text, size=11, bold=False, align=None):
        p = d.add_paragraph(); r = p.add_run(text); r.font.size = Pt(size); r.font.name = "Arial"; r.bold = bold
        if align is not None: p.alignment = align
        return p
    for t in ("CERTIFICATE", "ABSTRACT", "TABLE OF CONTENTS"):
        para(t, 14, True, WD_ALIGN_PARAGRAPH.CENTER)
        para("Some front matter text that is long enough to look like a real paragraph of the document here. " * 2)
    long = "This paragraph is ordinary body text written in the sample report so that the analyser can measure it. " * 3
    for n, (title, heads) in enumerate((("LITERATURE SURVEY", ["Existing Work", "Research Gap"]),
                                        ("METHODOLOGY", ["Data Collection", "Model Design", "Evaluation Plan"])), 1):
        para(f"CHAPTER {n}", 16, True, WD_ALIGN_PARAGRAPH.CENTER)
        para(title, 16, True, WD_ALIGN_PARAGRAPH.CENTER)
        for k, h in enumerate(heads, 1):
            para(f"{n}.{k} {h}", 13, True)
            para(f"{n}.{k}.1 Detail of {h.lower()}", 12, True)
            para(long, 11, False, WD_ALIGN_PARAGRAPH.JUSTIFY)
        buf = io.BytesIO(); Image.new("RGB", (200, 100), "red").save(buf, "PNG"); buf.seek(0)
        d.add_paragraph().add_run().add_picture(buf, width=Cm(5))
        para(f"Fig. {n} - Something", 10, False, WD_ALIGN_PARAGRAPH.CENTER)
    para("BIBLIOGRAPHY", 14, True, WD_ALIGN_PARAGRAPH.CENTER)
    d.save(path)
    return path

# ---------------------------------------------------------------- template library
@pytest.mark.skipif(not VTU_DOCX.exists(), reason="VTU .docx template is not shipped in the public repo")
def test_real_vtu_template_is_measured_not_guessed(library):
    info = save_template(VTU_DOCX, "college")
    assert (library / "college" / "source.docx").exists() and (library / "college" / "ANALYSIS.md").exists()
    p = load_preset("college")
    assert p["standard_chapters"][0] == "INTRODUCTION" and len(p["standard_chapters"]) == 7
    assert p["outline"]["INTRODUCTION"] == ["INTRODUCTION", "NEED FOR THE PROJECT", "MOTIVATION", "OBJECTIVES"]
    assert "Problem Analysis" in p["subtopics"]["ANALYSIS AND SYSTEM REQUIREMENT|SYSTEM ANALYSIS"]
    assert p["styles"]["body"]["size_pt"] == 13 and p["styles"]["body"]["align"] == "justify"
    assert p["page"]["border"]["width_pt"] == 3 and p["page"]["cover_margins_cm"]["top"] == 0.75
    assert p["header"]["left"] == "{title|upper}" and p["header"]["right"] == "{academic_year}"     # not the old project's title
    assert p["footer"]["left"] == "Dept. of {branch_short}" and "{page}" in p["footer"]["right"]
    assert p["toc"]["style"] == "table" and p["toc"]["title"] == "INDEX"
    assert p["front_matter_order"][:4] == ["cover", "certificate", "declaration", "acknowledgement"]
    assert p["gallery_title"] == "PROJECT GALLERY"
    for k in ("university", "college"):
        assert Path(p["logos"][k]).is_file()                     # resolved to absolute paths on load
    w, h = Image.open(p["logos"]["college"]).size
    assert w / h > 4                                             # baked-in department text cropped off the banner
    assert info["detected"] and isinstance(info["notes"], list)

def test_custom_format_drives_plan_captions_and_page(tmp_path, meta):
    src = custom_docx(tmp_path / "Our Format.docx")
    name = use_template(src)                                     # auto-save on first use
    assert name == "our-format" and use_template(src) == "our-format"   # same file again: reused, not duplicated
    p = load_preset(name)
    assert p["page"]["size"] == "Letter" and p["fonts"]["body"] == "Arial" and p["styles"]["body"]["size_pt"] == 11
    assert p["standard_chapters"] == ["LITERATURE SURVEY", "METHODOLOGY"]
    assert p["outline"]["METHODOLOGY"] == ["DATA COLLECTION", "MODEL DESIGN", "EVALUATION PLAN"]
    assert p["captions"]["figure_format"] == "Fig. {n} - {text}"
    assert p["logos"] == {"university": "", "college": ""}       # this format has no logos: none drawn, no warning
    assert p["front_matter_order"][:3] == ["certificate", "abstract", "toc"] and p["toc"]["style"] == "field"
    assert p["references"]["heading"] == "BIBLIOGRAPHY"

    job = Job.create(tmp_path / "j", meta, BRIEF, preset=name)
    tasks = job.ensure_plan()
    assert [t.heading for t in tasks if t.kind == "section"] == ["EXISTING WORK", "RESEARCH GAP", "DATA COLLECTION",
                                                                "MODEL DESIGN", "EVALUATION PLAN"]
    fake = Fake(); job.run(fake)
    assert any("sub-topics" in pr and "Detail of model design" in pr for pr in fake.prompts)
    job.add_images([png(tmp_path / "home_screen.png")])
    made, warnings = job.export(["docx", "md"], diagrams=False)
    assert not [w for w in warnings if "logo" in w]
    d = Document(made["docx"])
    assert abs(d.sections[0].page_width.cm - 21.59) < 0.05
    assert any(p.text.startswith("Fig. 1 - Home screen") for p in d.paragraphs)   # continuous numbering, template style
    assert "Fig. 1 - Home screen" in made["md"].read_text(encoding="utf8")

def test_library_rules(tmp_path):
    src = custom_docx(tmp_path / "f.docx")
    save_template(src, "mine")
    with pytest.raises(TemplateError, match="already exists"): save_template(src, "mine")
    save_template(src, "mine", overwrite=True)
    with pytest.raises(TemplateError, match="built-in"): save_template(src, "vtu_mini_project")
    (tmp_path / "x.docx").write_bytes(b"not a zip")
    with pytest.raises(TemplateError, match="not a Word"): save_template(tmp_path / "x.docx")
    with pytest.raises(TemplateError, match="no template"): use_template("nope")
    assert use_template(None) == "vtu_mini_project"
    names = [t["name"] for t in list_templates()]
    assert "vtu_mini_project" in names and "mine" in names
    with pytest.raises(TemplateError): delete_template("vtu_mini_project")
    delete_template("mine"); assert "mine" not in [t["name"] for t in list_templates()]
    with pytest.raises(FileNotFoundError): load_preset("../presets/vtu_mini_project")

def test_job_refuses_unknown_template(tmp_path, meta):
    with pytest.raises(AgentError, match="not found"):
        Job.create(tmp_path / "j", meta, BRIEF, preset="does-not-exist")

# ---------------------------------------------------------------- images
def test_caption_from_filename():
    assert caption_from_filename("login_page.png") == "Login page"
    assert caption_from_filename("02-dashboardView.jpg") == "Dashboard View"
    for auto in ("IMG_20250312_101500.jpg", "Screenshot 2025-03-01 at 10.20.30.png", "PXL_20240101_120000.jpg",
                 "WhatsApp Image 2025-01-01 at 10.20.30 PM.jpeg", "1234.png"):
        assert caption_from_filename(auto) == "", auto

def test_import_normalises_images(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    exif = Image.Exif(); exif[0x0112] = 6                       # phone photo stored sideways
    Image.new("RGB", (400, 200), "red").save(src / "phone.jpg", exif=exif)
    out = import_image(src / "phone.jpg", tmp_path / "a", "p")
    assert out.suffix == ".jpg" and Image.open(out).size == (200, 400)          # turned upright
    png(src / "big.webp", (5000, 2500), fmt="WEBP")
    out = import_image(src / "big.webp", tmp_path / "a", "b")
    assert max(Image.open(out).size) == 2400 and out.suffix in (".jpg", ".png")  # Word can't take WEBP
    Image.new("P", (100, 100)).save(src / "pal.gif")
    assert import_image(src / "pal.gif", tmp_path / "a", "g").suffix == ".png"
    (src / "fake.png").write_text("hello")
    with pytest.raises(ImageError, match="not an image"): import_image(src / "fake.png", tmp_path / "a", "f")

def test_screenshots_and_gallery_end_to_end(tmp_path, meta):
    imgs = tmp_path / "in"; imgs.mkdir()
    a, b, c = (png(imgs / n) for n in ("login_page.png", "alert_view.png", "graph.png"))
    g1, g2 = png(imgs / "IMG_0001.jpg", (600, 900)), png(imgs / "stall.jpg", (900, 600))
    r = generate_report(tmp_path / "j", meta=meta, brief=BRIEF, llm=Fake(), formats=["docx", "html", "md"], diagrams=False,
                        references=['A. B, "T," J., 2020.'],
                        images=[{"path": str(a)}, {"path": str(b), "caption": "Alert raised for a SYN flood"},
                                {"path": str(g1), "kind": "gallery", "group": "REVIEW 1"},
                                {"path": str(g2), "kind": "gallery", "group": "PROJECT EXPO", "caption": "Our stall"}])
    assert r.complete
    job = Job(tmp_path / "j")
    spec = load_spec(job.path / "spec.json")
    kinds = [s.kind for s in spec.sections]
    assert kinds[-2:] == ["references", "gallery"]                # template order: references, then gallery
    results = next(s for s in spec.sections if s.title == "TESTING & RESULT")
    figs = [x for x in results.blocks if x.type == "figure"]
    assert [f.caption for f in figs] == ["Login page", "Alert raised for a SYN flood"]
    i = [x.type for x in results.blocks].index("figure")
    assert results.blocks[i - 1].type == "paragraph" and "{{ref:fig_img1}}" in results.blocks[i - 1].text  # lead-in
    gal = spec.sections[-1].blocks
    assert [g.title for g in gal] == ["REVIEW 1", "PROJECT EXPO"] and gal[0].items[0].caption == ""
    d = Document(r.files["docx"])
    assert any("Figure 5.1: Login page" in p.text for p in d.paragraphs)
    assert any("Figure 5.1" in p.text and "Figure 5.2" in p.text for p in d.paragraphs)    # refs resolved in lead-in
    with zipfile.ZipFile(r.files["docx"]) as z:
        assert len([n for n in z.namelist() if n.startswith("word/media/")]) >= 4
    html = r.files["html"].read_text(encoding="utf8")
    assert 'class="gallery"' in html and "Our stall" in html and "PROJECT EXPO" in html

    # target another section; ambiguous / bad section is a question, not a guess
    add_images(job.path, [c], section="system architecture", captions=["Architecture graph"], export=False)
    arch = next(s for s in load_spec(job.path / "spec.json").sections if s.title == "SYSTEM DESIGN AND MODELLING")
    assert any(x.type == "figure" and x.caption == "Architecture graph" for x in arch.blocks)
    with pytest.raises(AgentError, match="Which section"): job.add_images([c], section="zzzz qqq")
    with pytest.raises(AgentError, match="caption"): job.add_images([a, b], captions=["only one"])
    assert {i["id"]: i.get("placed_in") for i in list_images(job.path)}["img5"] == "SYSTEM ARCHITECTURE"
    job.update_image("img1", caption="Sign-in page")
    assert "Sign-in page" in json.dumps(load_spec(job.path / "spec.json").model_dump())
    files = remove_image(job.path, "img3", formats=["md"], diagrams=False)
    assert files["removed"] == "img3" and not any(i["id"] == "img3" for i in Job(job.path).images())
    assert not list((job.path / "assets").glob("img3-*"))

def test_bad_image_creates_nothing(tmp_path, meta):
    (tmp_path / "bad.png").write_text("no")
    with pytest.raises(AgentError, match="not an image"):
        generate_report(tmp_path / "j", meta=meta, brief=BRIEF, llm=Fake(), formats=["md"],
                        images=[{"path": str(tmp_path / "bad.png")}])
    assert not (tmp_path / "j" / "job.json").exists()
    with pytest.raises(AgentError, match="kind"):
        generate_report(tmp_path / "j", meta=meta, brief=BRIEF, llm=Fake(), images=[{"path": "x.png", "kind": "logo"}])

def test_images_cli(tmp_path, meta, capsys):
    import argparse
    from report_agent.agent_cli import add_commands, run_agent
    ap = argparse.ArgumentParser(); add_commands(ap.add_subparsers(dest="cmd"))
    Job.create(tmp_path / "j", meta, BRIEF).ensure_plan()
    a = png(tmp_path / "IMG_1.png")
    assert run_agent(ap.parse_args(["images", str(tmp_path / "j"), "add", str(a), "--no-export"])) == 0
    assert "need a caption" in capsys.readouterr().out          # IMG_1.png has no meaningful name
    assert run_agent(ap.parse_args(["images", str(tmp_path / "j"), "caption", "img1", "Home", "--no-export"])) == 0
    assert run_agent(ap.parse_args(["images", str(tmp_path / "j"), "list"])) == 0
    assert "Home" in capsys.readouterr().out
    src = custom_docx(tmp_path / "fmt.docx")
    assert run_agent(ap.parse_args(["template", "save", str(src), "--name", "fmt"])) == 0
    assert run_agent(ap.parse_args(["template", "list"])) == 0 and "fmt" in capsys.readouterr().out
    assert run_agent(ap.parse_args(["template", "show", "nope"])) == 1
