"""Stage S6: reference metadata from Crossref / OpenAlex, accepted only when the title matches; IEEE format."""
from apra.reports import ref_metadata as rm
from apra.reports.bibliography import BibEntry, initials

CROSSREF_HIT = {"message": {"title": ["Overview on Intrusion Detection Systems for Computers Networking Security"],
                            "author": [{"given": "Lorenzo", "family": "Diana"}, {"given": "Pierpaolo", "family": "Dini"}],
                            "issued": {"date-parts": [[2025, 3]]}, "container-title": ["Computers"], "volume": "14",
                            "issue": "3", "page": "87", "DOI": "10.3390/computers14030087"}}
WRONG = {"message": {"items": [{"title": ["Packet Loss in Wireless Sensor Networks"], "author": [{"family": "X"}],
                                "issued": {"date-parts": [[2019]]}, "DOI": "10.1/other"}]}, "results": []}


def test_doi_in_the_paper_is_used_when_its_title_matches():
    seen = []

    def fetch(url, params=None):
        seen.append(url)
        return CROSSREF_HIT
    rec = rm.find("Overview on Intrusion Detection Systems for Computers Networking Security",
                  "Computers 2025, 14, 87. https://doi.org/10.3390/computers14030087", "Diana2025.pdf", fetch)
    assert rec["volume"] == "14" and rec["source"] == "Crossref" and seen[0].endswith("computers14030087")


def test_a_different_paper_is_never_used():
    assert rm.find("Packet Sniffing and Sniffing Detection", "", "Packetsniffing.pdf",
                   lambda url, params=None: WRONG) is None
    assert rm.same_title("REALM: Retrieval-Augmented Language Model Pre-Training",
                         "REALM: Retrieval-Augmented Language Model Pre-Training.")
    assert not rm.same_title("A Study of Packet Sniffer Tools", "A Study of Packet Loss")


def test_lookup_caches_hits_and_misses(tmp_path, monkeypatch):
    monkeypatch.setattr(rm.config, "LIBRARY_DIR", tmp_path)
    calls = []

    def fetch(url, params=None):
        calls.append(url)
        return WRONG
    assert rm.lookup("p.pdf", "Packet Sniffing and Sniffing Detection", fetch=fetch) is None
    n = len(calls)
    assert rm.lookup("p.pdf", "Packet Sniffing and Sniffing Detection", fetch=fetch) is None and len(calls) == n


def test_ieee_format():
    assert initials("Mathew J. Walter") == "M. J. Walter" and initials("Hemachithambaram B A") == "Hemachithambaram B A"
    e = BibEntry("d.pdf", "Overview on IDS", ["Lorenzo Diana", "Pierpaolo Dini", "Davide Paolini"], "Computers",
                 "2025", "14", "3", "87", "10.3390/computers14030087", "Crossref")
    assert e.ieee() == ("L. Diana, P. Dini, and D. Paolini, “Overview on IDS,” Computers, vol. 14, no. 3, p. 87, 2025, "
                        "doi: 10.3390/computers14030087.")
    many = BibEntry("r.pdf", "RAG", [f"Author{i} Name{i}" for i in range(8)], "arXiv:2005.11401", "2020")
    assert many.ieee() == "A. Name0 et al., “RAG,” arXiv:2005.11401, 2020."


def test_a_report_cover_gets_no_title_but_a_paper_does(tmp_path, monkeypatch):
    import pymupdf
    from apra.reports.bibliography import read_entry
    monkeypatch.setenv("APRA_REF_LOOKUP", "0")
    monkeypatch.setattr("apra.reports.bibliography._from_catalog", lambda f: None)

    def pdf(name, big, small):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((60, 90), big, fontsize=20)
        page.insert_text((60, 130), small, fontsize=10)
        doc.save(tmp_path / name)
        return str(tmp_path / name)
    cover = pdf("report.pdf", "TECHNOLOGICAL UNIVERSITY", "Submitted in partial fulfilment of the Bachelor of Engineering")
    paper = pdf("paper.pdf", "Dense Passage Retrieval", "Vladimir Karpukhin, Barlas Oguz")
    assert read_entry("report.pdf", cover).title == ""
    assert read_entry("paper.pdf", paper).title == "Dense Passage Retrieval"
