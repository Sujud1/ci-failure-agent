"""Group failures that share a root cause.

Pipeline:
1. normalise volatile text (paths, numbers, hex addresses, uuids, timestamps, ips)
2. bucket failures with an identical fingerprint (error type + normalised message + top
   project frame)
3. merge buckets with average-linkage agglomerative clustering over a weighted mix of
   TF-IDF cosine similarity (message / error lines / code tokens), frame overlap and
   error-type equality.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from .models import Cluster, Failure
from .parsers.traceback import error_lines, frames, is_library_path

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_HEX = re.compile(r"\b0x[0-9a-f]+\b", re.I)
_TS = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_WIN_PATH = re.compile(r"\b[A-Za-z]:\\(?:[^\\\s'\"<>|:]+\\)*([^\\\s'\"<>|:]+)")
_POSIX_PATH = re.compile(r"(?<![\w.])(?:/[^/\s'\"<>|:()]+)+/([^/\s'\"<>|:()]+)")
_REL_PATH = re.compile(r"\b(?:[\w.-]+[/\\])+([\w.-]+\.\w+)\b")
_NUM = re.compile(r"(?<!\w)[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?")
_LONG_HASH = re.compile(r"\b[0-9a-f]{12,}\b", re.I)
_WS = re.compile(r"\s+")
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}")
_DEF = re.compile(r"\bdef (\w+)\(")
_IN_FUNC = re.compile(
    r'^\s*(?:File "(?P<p1>[^"]+)", line \d+, in (?P<f1>\S+)'
    r"|(?P<p2>\S+\.py):\d+: in (?P<f2>\S+))"
)

_STOP = {
    "the",
    "and",
    "for",
    "not",
    "with",
    "from",
    "was",
    "are",
    "this",
    "that",
    "self",
    "assert",
    "where",
    "none",
    "true",
    "false",
    "def",
    "return",
    "line",
    "file",
    "in",
    "is",
    "of",
    "to",
    "at",
    "py",
    "error",
    "lambda",
    "module",
}


def normalize_text(text: str) -> str:
    """Remove run-specific noise so equivalent errors compare equal."""
    if not text:
        return ""
    s = _UUID.sub("<uuid>", text)
    s = _TS.sub("<ts>", s)
    s = _HEX.sub("<hex>", s)
    s = _IP.sub("<ip>", s)
    s = _WIN_PATH.sub(r"\1", s)
    s = _POSIX_PATH.sub(r"\1", s)
    s = _REL_PATH.sub(r"\1", s)
    s = _LONG_HASH.sub("<hash>", s)
    s = _NUM.sub("<n>", s)
    return _WS.sub(" ", s).strip()


def _basename(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _is_test_token(tok: str) -> bool:
    t = tok.lower()
    return t.startswith("test_") or t.startswith("test") and t[4:5].isupper()


def project_frames(f: Failure) -> list[str]:
    """Normalised 'file.py' frames from project code, deepest last (no line numbers)."""
    out = []
    for path, _ in frames(f.stack_trace):
        if not is_library_path(path):
            out.append(_basename(path))
    if not out and f.file:
        out.append(_basename(f.file))
    return out


def code_symbols(f: Failure) -> list[str]:
    syms = list(_DEF.findall(f.stack_trace))
    for line in f.stack_trace.splitlines():
        m = _IN_FUNC.match(line)
        if m and not is_library_path(m.group("p1") or m.group("p2")):
            syms.append(m.group("f1") or m.group("f2"))
    return [s for s in syms if s and not _is_test_token(s) and not s.startswith("<")]


def fingerprint(f: Failure) -> str:
    """Exact-match key: error type + normalised message + deepest non-test project frame."""
    pf = [p for p in project_frames(f) if not _basename(p).startswith("test_")]
    syms = code_symbols(f)
    anchor = ":".join(x for x in (pf[-1] if pf else "", syms[-1] if syms else "") if x)
    return f"{f.error_type}|{normalize_text(f.message)}|{anchor}"


def _tokens(text: str) -> list[str]:
    return [
        t.lower() for t in _TOKEN.findall(text) if t.lower() not in _STOP and not _is_test_token(t)
    ]


@dataclass
class _Features:
    text: Counter  # message / E-lines / code tokens
    frames: set[str]
    error_type: str


def _features(f: Failure) -> _Features:
    body = " ".join([f.message, *error_lines(f.stack_trace)])
    toks = _tokens(normalize_text(body)) * 2  # message counts double
    # source lines shown in the trace (lines starting with '>' or indented code)
    for line in f.stack_trace.splitlines():
        st = line.strip()
        if st.startswith(">") or (line.startswith("    ") and not st.startswith("E ")):
            toks.extend(_tokens(normalize_text(st.lstrip("> "))))
    toks.extend(s.lower() for s in code_symbols(f))
    fr = {p for p in project_frames(f) if not p.startswith("test_")} | {
        s.lower() for s in code_symbols(f)
    }
    return _Features(Counter(toks), fr, f.error_type)


def _tfidf(counters: list[Counter]) -> list[dict[str, float]]:
    n = len(counters)
    df: Counter = Counter()
    for c in counters:
        df.update(c.keys())
    vecs = []
    for c in counters:
        v = {t: (1 + math.log(cnt)) * (math.log((1 + n) / (1 + df[t])) + 1) for t, cnt in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return vecs


def _cos(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


W_TEXT, W_FRAMES, W_TYPE = 0.6, 0.25, 0.15


def similarity(a: _Features, b: _Features, va: dict, vb: dict) -> float:
    """Weighted similarity in [0, 1]. Frame overlap only counts when both sides have frames
    (assertion failures raised directly in a test have none), so a missing signal is not
    treated as disagreement."""
    same_type = 1.0 if a.error_type == b.error_type else 0.0
    score = W_TEXT * _cos(va, vb) + W_TYPE * same_type
    if a.frames and b.frames:
        return score + W_FRAMES * _jaccard(a.frames, b.frames)
    return score / (W_TEXT + W_TYPE)


DEFAULT_THRESHOLD = 0.5


def cluster_failures(
    failures: Iterable[Failure], threshold: float = DEFAULT_THRESHOLD
) -> list[Cluster]:
    """Cluster failures; returns clusters sorted by size (largest first)."""
    failures = list(failures)
    if not failures:
        return []

    # 1. exact fingerprint buckets
    buckets: dict[str, list[Failure]] = {}
    for f in failures:
        buckets.setdefault(fingerprint(f), []).append(f)
    keys = list(buckets)
    groups: list[list[int]] = [[i] for i in range(len(keys))]

    # 2. features per bucket (merged counters)
    feats = []
    for k in keys:
        fs = [_features(f) for f in buckets[k]]
        text: Counter = Counter()
        fr: set[str] = set()
        for x in fs:
            text.update(x.text)
            fr |= x.frames
        feats.append(_Features(text, fr, fs[0].error_type))
    vecs = _tfidf([f.text for f in feats])
    n = len(keys)
    sim = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            sim[i][j] = sim[j][i] = similarity(feats[i], feats[j], vecs[i], vecs[j])

    # 3. average-linkage agglomeration
    while len(groups) > 1:
        best, pair = -1.0, None
        for gi in range(len(groups)):
            for gj in range(gi + 1, len(groups)):
                s = sum(sim[a][b] for a in groups[gi] for b in groups[gj]) / (
                    len(groups[gi]) * len(groups[gj])
                )
                if s > best:
                    best, pair = s, (gi, gj)
        if pair is None or best < threshold:
            break
        gi, gj = pair
        groups[gi].extend(groups.pop(gj))

    clusters = []
    for g in groups:
        members = [f for idx in g for f in buckets[keys[idx]]]
        # signature from the largest bucket in the group
        main = max(g, key=lambda idx: len(buckets[keys[idx]]))
        clusters.append(Cluster(id=0, signature=_display_signature(keys[main]), failures=members))
    clusters.sort(key=lambda c: (-c.size, c.signature))
    for i, c in enumerate(clusters, 1):
        c.id = i
    return clusters


def _display_signature(fp: str) -> str:
    etype, msg, anchor = fp.split("|", 2)
    sig = f"{etype}: {msg}" if msg else etype
    if len(sig) > 140:
        sig = sig[:137] + "..."
    return f"{sig} @ {anchor}" if anchor else sig


def summary_line(failures_count: int, clusters: list[Cluster]) -> str:
    k = len(clusters)
    return (
        f"{failures_count} failure{'s' if failures_count != 1 else ''} -> "
        f"{k} root cause{'s' if k != 1 else ''}"
    )
