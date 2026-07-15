/**
 * URL normalization — mirrors `_normalize_repo_url` in contracts/provenance.py exactly.
 *
 * The contract treats github.com/Owner/Repo as a repository's identity. Scheme, www, trailing
 * slash, .git suffix, /tree/main/src, query, fragment and letter case are all noise. The frontend
 * must normalize identically, or the "is this already checked?" lookup would miss and we could
 * submit a duplicate.
 */

export interface Normalized {
  ok: true;
  key: string;
  owner: string;
  repo: string;
}

export interface NormalizeError {
  ok: false;
  error: string;
}

export function normalizeRepoUrl(raw: string): Normalized | NormalizeError {
  let url = (raw ?? "").trim();
  if (!url) {
    return { ok: false, error: "Enter a public GitHub repository URL in the format github.com/owner/repository." };
  }

  let lower = url.toLowerCase();
  for (const scheme of ["https://", "http://"]) {
    if (lower.startsWith(scheme)) {
      url = url.slice(scheme.length);
      lower = lower.slice(scheme.length);
      break;
    }
  }
  if (lower.startsWith("www.")) {
    url = url.slice(4);
    lower = lower.slice(4);
  }

  if (!lower.startsWith("github.com/")) {
    return { ok: false, error: "Enter a public GitHub repository URL in the format github.com/owner/repository." };
  }

  let rest = url.slice("github.com/".length);
  for (const sep of ["?", "#"]) {
    const cut = rest.indexOf(sep);
    if (cut !== -1) rest = rest.slice(0, cut);
  }

  const parts = rest.split("/").filter(Boolean);
  if (parts.length < 2) {
    return { ok: false, error: "Enter a public GitHub repository URL in the format github.com/owner/repository." };
  }

  const owner = parts[0].toLowerCase();
  let repo = parts[1];
  if (repo.toLowerCase().endsWith(".git")) repo = repo.slice(0, -4);
  repo = repo.toLowerCase();

  if (!owner || !repo) {
    return { ok: false, error: "Enter a public GitHub repository URL in the format github.com/owner/repository." };
  }

  return { ok: true, key: `github.com/${owner}/${repo}`, owner, repo };
}
