"""Stage X2: tables in a PyMuPDF layout chunk become their own pieces, rows on their own lines."""
from apra.tools.documents.pdf_loader import split_tables

CHUNK = """### **4.1 Results**
We compare three models below.
Table 2: Accuracy of the models on the test set.
|**Model**|Acc<br>(%)|F1|
|---|---|---|
|BM25|61.2|0.58|
|DPR|78.4|0.75|
|RAG|82.1|0.80|
The RAG model is best."""


def test_table_split_from_prose():
    prose, tables = split_tables(CHUNK)
    assert "|" not in prose and "RAG model is best" in prose
    assert tables == ["Table 2: Accuracy of the models on the test set.\n|Model|Acc (%)|F1|\n|---|---|---|\n"
                      "|BM25|61.2|0.58|\n|DPR|78.4|0.75|\n|RAG|82.1|0.80|"]


def test_long_table_cut_between_rows_with_header_repeated():
    rows = "\n".join(f"|model {i}|{i}.5|" for i in range(40))
    _, tables = split_tables(f"Table 1: Big.\n|Name|Score|\n|---|---|\n{rows}", size=120)
    assert len(tables) > 1
    for t in tables:
        lines = t.splitlines()
        assert lines[:3] == ["Table 1: Big.", "|Name|Score|", "|---|---|"]
        assert len(t) <= 120 and all(l.startswith("|") and l.endswith("|") for l in lines[1:])
    body = [l for t in tables for l in t.splitlines()[3:]]
    assert body == [f"|model {i}|{i}.5|" for i in range(40)]      # every row once, in order


def test_two_tables_get_their_own_captions_and_a_lone_row_is_prose():
    text = ("Table 1: First.\nTable 2: Second.\n|a|b|\n|1|2|\nsome words\n|c|d|\n|3|4|\nmore words\n|only one row|")
    prose, tables = split_tables(text)
    assert [t.splitlines()[0] for t in tables] == ["Table 1: First.", "Table 2: Second."]
    assert "|only one row|" in prose


def test_no_table_rows_means_no_tables():
    assert split_tables("Just a paragraph with a | pipe.") == ("Just a paragraph with a | pipe.", [])
