"""
NON-PRODUCTION leader-stage timing harness.

Replays the EXACT leader work of contracts/provenance.py::_fetch_repo_evidence stage by stage,
against the five controlled repositories, and times each stage independently. It imports nothing
from the contract and adds no instrumentation to it; it mirrors the logic.

Stages timed:
  1 normalize      URL normalization only (pure)
  2 meta           GitHub repo metadata  (1 call)
  3 tree           GitHub recursive tree (1 call)
  4 readme         raw README fetch      (0-1 calls)
  5 files          raw code-file fetches (0-3 calls)
  6 assemble       evidence dict + prompt construction (pure)
  -- LLM judgment is NOT timed here: see the note in main().

What this CANNOT do: it cannot reproduce the Bradbury validator environment. There is no local
GenVM, no validator LLM provider, and no node-side scheduling. It measures the GitHub-facing work
only, from this machine's network.
"""

from __future__ import annotations

import json
import statistics
import sys
import time

import requests

UA = "provenance-genlayer-originality-checker"
GH = {"Accept": "application/vnd.github+json", "User-Agent": UA}
RAW = {"User-Agent": UA}

MAX_README, MAX_FILE, MAX_FILES = 1500, 1200, 2
MAX_DESCRIPTION = 150
EXCLUDED = ("node_modules/", "/test", "tests/", "test_", "_test.", ".venv/", "venv/",
            "__pycache__/", "dist/", "build/", "vendor/", "migrations/", ".github/",
            "example/", "examples/", "docs/")
CORE = (".py", ".sol", ".rs", ".move", ".cairo")
SUPPORTING = (".ts", ".tsx", ".js", ".jsx", ".go")

REPOS = [
    ("run1", "GIFTEDLOV", "genlayer-milestone-escrow"),
    ("run2", "GIFTEDLOV", "genlayer-bounty-adjudicator"),
    ("run3", "GIFTEDLOV", "gengame-arena"),
    ("run4", "GIFTEDLOV", "genlayer-weather-oracle"),
    ("run5", "GIFTEDLOV", "genlayer-weather-insurance"),
]


def _encoded_len(t):
    return len(json.dumps(t)) - 2


def _clip(t, n):
    # Mirror contracts/provenance.py::_clip: cap on JSON-ENCODED bytes, not characters, so escaping
    # and control chars cannot inflate a field past its budget.
    if _encoded_len(t) <= n:
        return t
    budget = n - _encoded_len("…[truncated]")
    if budget <= 0:
        return "…[truncated]"
    lo, hi = 0, len(t)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _encoded_len(t[:mid]) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return t[:lo] + "…[truncated]"


def normalize(url: str):
    u = url.strip()
    for s in ("https://", "http://"):
        if u.lower().startswith(s):
            u = u[len(s):]
    if u.lower().startswith("www."):
        u = u[4:]
    rest = u[len("github.com/"):]
    parts = [p for p in rest.split("/") if p]
    owner, repo = parts[0], parts[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    return f"github.com/{owner.lower()}/{repo.lower()}", owner.lower(), repo.lower()


def pick_code_files(paths):
    scored = []
    for p in paths:
        low = p.lower()
        if any(x in low for x in EXCLUDED) or low.split("/")[-1].startswith("readme"):
            continue
        s = 100 if low.startswith("contracts/") else 0
        if any(low.endswith(e) for e in CORE):
            s += 60
        elif any(low.endswith(e) for e in SUPPORTING):
            s += 30
        else:
            continue
        s -= p.count("/") * 5
        scored.append((-s, p))
    scored.sort()
    return [p for _s, p in scored[:MAX_FILES]]


def time_repo(owner, repo):
    out = {"repo": f"{owner}/{repo}", "web_calls": 0, "llm_calls": 1, "stages": {}, "errors": []}
    t = time.perf_counter

    t0 = t()
    normalize(f"https://github.com/{owner}/{repo}")
    out["stages"]["1_normalize_ms"] = round((t() - t0) * 1000, 2)

    t0 = t()
    r = requests.get(f"https://api.github.com/repos/{owner}/{repo}", headers=GH, timeout=60)
    out["stages"]["2_meta_ms"] = round((t() - t0) * 1000, 1)
    out["web_calls"] += 1
    out["meta_status"] = r.status_code
    out["meta_bytes"] = len(r.content)
    meta = r.json()
    branch = meta.get("default_branch") or "main"

    t0 = t()
    r = requests.get(
        f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1",
        headers=GH, timeout=60)
    out["stages"]["3_tree_ms"] = round((t() - t0) * 1000, 1)
    out["web_calls"] += 1
    out["tree_status"] = r.status_code
    out["tree_bytes"] = len(r.content)
    tree = r.json()
    paths = [n["path"] for n in tree.get("tree", []) if n.get("type") == "blob"]
    out["tree_blobs"] = len(paths)

    readmes = sorted([p for p in paths if p.split("/")[-1].lower().startswith("readme")],
                     key=lambda p: (p.count("/"), p))
    t0 = t()
    readme = ""
    if readmes:
        r = requests.get(
            f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{readmes[0]}",
            headers=RAW, timeout=60)
        out["web_calls"] += 1
        out["readme_status"] = r.status_code
        readme = _clip(r.text, MAX_README) if r.status_code == 200 else ""
    out["stages"]["4_readme_ms"] = round((t() - t0) * 1000, 1)
    out["readme_chars"] = len(readme)

    picked = pick_code_files(paths)
    out["files_fetched"] = len(picked)
    t0 = t()
    files, files_chars = [], 0
    for p in picked:
        r = requests.get(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{p}",
                         headers=RAW, timeout=60)
        out["web_calls"] += 1
        if r.status_code == 200 and r.text:
            c = _clip(r.text, MAX_FILE)
            files.append({"path": p, "content": c})
            files_chars += len(c)
    out["stages"]["5_files_ms"] = round((t() - t0) * 1000, 1)
    out["files_chars"] = files_chars

    t0 = t()
    evidence = {
        "repo": f"{owner}/{repo}",
        "description": _clip(str(meta.get("description") or ""), MAX_DESCRIPTION),
        "language": str(meta.get("language") or ""),
        "readme": readme,
        "files": files,
    }
    payload = json.dumps({"evidence": evidence, "judgment": {}}, sort_keys=True)
    out["stages"]["6_assemble_ms"] = round((t() - t0) * 1000, 2)

    out["evidence_chars"] = out["readme_chars"] + out["files_chars"]
    out["leader_return_chars"] = len(payload)
    out["bytes_processed"] = out["meta_bytes"] + out["tree_bytes"] + out["evidence_chars"]
    out["github_total_ms"] = round(sum(v for k, v in out["stages"].items() if k[0] in "2345"), 1)
    return out


def main() -> int:
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    print(f"Leader-stage timing, {reps} repetitions per repo. GitHub work only.")
    print("The LLM judgment stage is NOT measured: there is no local GenVM and no validator LLM\n"
          "provider available here, so it cannot be reproduced. See the report.\n")

    all_rows = []
    for label, owner, repo in REPOS:
        runs = []
        for _ in range(reps):
            try:
                runs.append(time_repo(owner, repo))
            except Exception as e:
                print(f"{label} {repo}: EXCEPTION {type(e).__name__}: {e}")
        if not runs:
            continue
        base = runs[0]
        ghs = [r["github_total_ms"] for r in runs]
        row = {
            "run": label, "repo": repo,
            "web_calls": base["web_calls"], "llm_calls": 1,
            "files": base["files_fetched"], "tree_blobs": base["tree_blobs"],
            "evidence_chars": base["evidence_chars"],
            "leader_return_chars": base["leader_return_chars"],
            "bytes_processed": base["bytes_processed"],
            "github_ms_min": min(ghs), "github_ms_med": round(statistics.median(ghs), 1),
            "github_ms_max": max(ghs),
            "stages": base["stages"],
        }
        all_rows.append(row)
        print(f"{label} {repo}")
        print(f"   web_calls={row['web_calls']} files={row['files']} tree_blobs={row['tree_blobs']}")
        print(f"   evidence={row['evidence_chars']} leader_return={row['leader_return_chars']} "
              f"bytes={row['bytes_processed']}")
        print(f"   stages={base['stages']}")
        print(f"   github_total_ms  min={row['github_ms_min']} med={row['github_ms_med']} "
              f"max={row['github_ms_max']}\n")

    print("=" * 92)
    print(f"{'run':<6}{'repo':<30}{'web':>4}{'llm':>4}{'files':>6}{'evid':>7}{'return':>8}{'gh_ms_med':>10}{'gh_ms_max':>10}")
    for r in all_rows:
        print(f"{r['run']:<6}{r['repo']:<30}{r['web_calls']:>4}{1:>4}{r['files']:>6}"
              f"{r['evidence_chars']:>7}{r['leader_return_chars']:>8}"
              f"{r['github_ms_med']:>10}{r['github_ms_max']:>10}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
