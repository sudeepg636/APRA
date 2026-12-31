from apra.tools.retrieval.chunking import split_text
from apra.utils.text import fact_terms, norm, numbers_in, numbers_ok, quote_in_passage


def test_norm_unifies_quotes_and_case():
    assert norm("Don’t STOP – now") == "don't stop now"


def test_quote_must_appear_verbatim_and_be_long_enough():
    passage = "The proposed sniffer captures packets on the local interface using libpcap filters."
    assert quote_in_passage("captures packets on the local interface using libpcap", passage)
    assert not quote_in_passage("captures packets on the remote interface using libpcap", passage)
    assert not quote_in_passage("captures packets", passage)          # under 6 words


def test_numbers_ignore_source_ids_and_must_be_supported():
    assert numbers_in("accuracy 97.5 [S00012]") == ["97.5"]
    assert numbers_ok("accuracy was 97.5%", "we observed 97.5 percent accuracy")
    assert not numbers_ok("accuracy was 99%", "we observed 97.5 percent accuracy")


def test_fact_terms_drop_stopwords():
    assert fact_terms("The system uses a packet sniffer") == {"uses", "packet", "sniffer"}


def test_split_text_respects_size_and_minimum():
    text = "Packet sniffing captures traffic for analysis. " * 60
    chunks = split_text(text, chunk_size=300, overlap=40, min_chars=100)
    assert chunks and all(100 <= len(c) <= 300 for c in chunks)


def test_split_text_drops_tiny_text():
    assert split_text("Too short.", chunk_size=300, overlap=40, min_chars=100) == []
