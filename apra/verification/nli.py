"""Gated cross-document NLI verifier (DeBERTa-v3 cross-encoder + deterministic fallback).

Order of operations per pair:
  1. Pre-filter: no shared entity AND Jaccard < 0.30 -> NEI (NLI skipped)
  2. NLI (if the model loads):
     - CONTRADICTED only if max(contradiction) >= 0.90 AND a shared entity AND Jaccard >= 0.30
     - SUPPORTED only if BOTH directions entailment >= 0.80
  3. Deterministic fallback:
     - >= 2 shared entities and Jaccard >= 0.30          -> SUPPORTED
     - 1 shared entity and Jaccard >= 0.40               -> SUPPORTED
     - (shared entity and Jaccard >= 0.15) or J >= 0.55  -> RELATED
  4. Otherwise NEI

Entities = metric/algorithm vocabulary, acronyms (MAC, NIC, IPv4) and capitalised
names, but not words capitalised only because they start a sentence.
"""
from __future__ import annotations

from enum import Enum
import re
from typing import Dict, Optional, Tuple

from apra import config
from apra.utils.text import norm_terms


class ComparisonVerdict(str, Enum):
    SUPPORTED = "supported"        # bidirectional entailment OR strong entity+lex overlap
    RELATED = "related"            # entity overlap, not full entailment - flag for review
    CONTRADICTED = "contradicted"  # high contradiction score AND topical overlap
    NEI = "not_enough_info"        # insufficient evidence - dropped from output


_METRIC_VOCAB = {
    "accuracy", "precision", "recall", "f1", "auc", "roc", "throughput",
    "latency", "loss", "tpr", "fpr", "map", "ndcg", "bleu", "rouge",
    "perplexity", "mse", "rmse", "mae", "packetloss", "detectionrate",
    "bandwidth", "jitter",
}
_ALGORITHM_VOCAB = {
    "cnn", "rnn", "lstm", "gru", "transformer", "bert", "deberta",
    "randomforest", "svm", "knn", "xgboost", "gradientboosting",
    "isolationforest", "autoencoder", "variationalautoencoder", "gan",
    "kmeans", "dbscan", "naivebayes", "logisticregression",
    "decisiontree", "ocsvm", "ewma", "zscore", "scapy", "pyshark",
    "libpcap", "npcap", "wireshark", "tcpdump", "ethereal", "nmap",
    "zenmap", "snort", "tcpReplay", "tcpreplay", "bpf",
}
_CAPS_STOP = {
    "the", "this", "that", "these", "those", "however", "therefore",
    "thus", "figure", "table", "section", "equation", "protocol", "system",
    "network", "data",
}


def extract_entities(text: str) -> set:
    entities: set = set()
    for token in re.findall(r"[a-z][a-z0-9\-]{1,}", text.lower()):
        if token in _METRIC_VOCAB or token in _ALGORITHM_VOCAB:
            entities.add(token)
    for m in re.finditer(r"\b[A-Z][A-Za-z0-9\-]{1,}(?:\s+[A-Z][A-Za-z0-9\-]{1,})*\b", text):
        cap = m.group(0)
        is_acronym = sum(ch.isupper() for ch in cap.split()[0]) >= 2      # MAC, NIC, IPv4, NetworkMiner
        at_sentence_start = re.search(r"(^|[.!?:;]\s+|[\"'(\[]\s*)$", text[: m.start()]) is not None
        if at_sentence_start and not is_acronym:
            # "Captured files ...", "Users can ..." - capitalised only because a sentence starts there.
            cap = " ".join(cap.split()[1:])
            if not cap:
                continue
        if len(cap) >= 2 and cap.lower() not in _CAPS_STOP and (len(cap) > 2 or is_acronym):
            entities.add(cap.lower())
    return entities


class NLIVerifier:
    def __init__(self, model_name: str | None = None, device: Optional[str] = None,
                 entailment_threshold: float = 0.80, contradiction_threshold: float = 0.90,
                 prefilter_jaccard: float = 0.30, contradiction_min_jaccard: float = 0.30,
                 related_min_jaccard: float = 0.15):
        self.contradiction_min_jaccard = contradiction_min_jaccard
        self.related_min_jaccard = related_min_jaccard
        self.model_name = model_name or config.NLI_MODEL
        self.device = device
        self.entailment_threshold = entailment_threshold
        self.contradiction_threshold = contradiction_threshold
        self.prefilter_jaccard = prefilter_jaccard
        self._model = None
        self._label_idx: Dict[str, int] = {}
        self._load_failed = False

    def _load(self) -> bool:
        if self._model is not None:
            return True
        if self._load_failed:
            return False
        try:
            import torch
            from sentence_transformers import CrossEncoder

            if self.device is None:
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self._model = CrossEncoder(self.model_name, device=self.device)
            id2label = getattr(self._model.model.config, "id2label",
                               {0: "contradiction", 1: "entailment", 2: "neutral"})
            self._label_idx = {str(v).lower(): int(k) for k, v in id2label.items()}
            return True
        except Exception as e:
            print(f"[NLIVerifier] unavailable ({e}); using deterministic fallback only.")
            self._load_failed = True
            return False

    def _score(self, premise: str, hypothesis: str) -> Dict[str, float]:
        scores = self._model.predict([(premise[:1500], hypothesis[:400])], apply_softmax=True)[0]
        return {
            "contradiction": float(scores[self._label_idx.get("contradiction", 0)]),
            "entailment": float(scores[self._label_idx.get("entailment", 1)]),
            "neutral": float(scores[self._label_idx.get("neutral", 2)]),
        }

    def classify_pair(self, claim_a: str, span_a: str, claim_b: str, span_b: str) -> Tuple[ComparisonVerdict, dict]:
        meta: dict = {}
        terms_a, terms_b = norm_terms(claim_a), norm_terms(claim_b)
        if not terms_a or not terms_b:
            return ComparisonVerdict.NEI, meta

        jaccard = len(terms_a & terms_b) / max(len(terms_a | terms_b), 1)
        shared = extract_entities(claim_a + " " + span_a) & extract_entities(claim_b + " " + span_b)
        meta["jaccard"] = round(jaccard, 3)
        meta["shared_entities"] = sorted(shared)

        if not shared and jaccard < self.prefilter_jaccard:
            return ComparisonVerdict.NEI, meta

        if self._load():
            fwd, bwd = self._score(span_a, claim_b), self._score(span_b, claim_a)
            contra_max = max(fwd["contradiction"], bwd["contradiction"])
            meta["nli_contra_max"] = round(contra_max, 3)
            meta["nli_entail_fwd"] = round(fwd["entailment"], 3)
            meta["nli_entail_bwd"] = round(bwd["entailment"], 3)
            # A contradiction needs both claims to be about the same thing: a shared entity AND
            # real lexical overlap. MNLI models fire "contradiction" on unrelated sentence pairs.
            if (contra_max >= self.contradiction_threshold and shared
                    and jaccard >= self.contradiction_min_jaccard):
                return ComparisonVerdict.CONTRADICTED, meta
            if fwd["entailment"] >= self.entailment_threshold and bwd["entailment"] >= self.entailment_threshold:
                return ComparisonVerdict.SUPPORTED, meta

        if len(shared) >= 2 and jaccard >= 0.30:
            return ComparisonVerdict.SUPPORTED, meta
        if len(shared) >= 1 and jaccard >= 0.40:
            return ComparisonVerdict.SUPPORTED, meta
        if (len(shared) >= 1 and jaccard >= self.related_min_jaccard) or jaccard >= 0.55:
            return ComparisonVerdict.RELATED, meta
        return ComparisonVerdict.NEI, meta
