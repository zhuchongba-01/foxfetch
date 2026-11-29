#!/usr/bin/env python3
"""Push local commits to GitHub through the REST API instead of the git protocol.

Why this exists: on some networks `github.com:443` is reset while `api.github.com`
answers fine, so `git push` cannot work but the API can. This script replays the local
commit chain through `/git/blobs`, `/git/trees` and `/git/commits`, then moves the branch
ref — the same objects git would have uploaded, with the same messages, authors and dates.

    python tools/push_via_api.py --repo zhuchongba-01/foxfetch --branch master --dry-run
    python tools/push_via_api.py --repo zhuchongba-01/foxfetch --branch master

The token comes from `git credential fill` (the same store git itself uses) or GITHUB_TOKEN.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"


def token_from_git() -> str:
    override = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if override:
        return override.strip()
    result = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True,
        text=True,
        check=False,
    )
    for line in result.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("no GitHub token: set GITHUB_TOKEN or configure git credentials")


def api(token: str, method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "foxfetch-push",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        raise SystemExit(f"{method} {path} -> {error.code}: {body[:500]}") from error


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, check=True)
    return result.stdout.decode("utf-8", "replace")


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def commits(branch: str) -> list[str]:
    return git("rev-list", "--reverse", "--topo-order", branch).split()


def files_at(sha: str) -> list[tuple[str, str, str]]:
    """(mode, path, blob sha) for every file in the commit."""
    output = git("ls-tree", "-r", "--full-tree", sha)
    entries = []
    for line in output.splitlines():
        if not line.strip():
            continue
        meta, path = line.split("\t", 1)
        mode, kind, object_sha = meta.split()
        if kind != "blob":
            continue
        entries.append((mode, path, object_sha))
    return entries


def meta_of(sha: str) -> dict[str, str]:
    fields = git("show", "-s", "--format=%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%B", sha).split("\x00")
    return {
        "author_name": fields[0],
        "author_email": fields[1],
        "author_date": fields[2],
        "committer_name": fields[3],
        "committer_email": fields[4],
        "committer_date": fields[5],
        "message": fields[6].rstrip("\n"),
    }


def bootstrap(token: str, repo: str, branch: str, sha: str, dry_run: bool) -> str:
    """Create one file through the Contents API so the git data API stops answering 409.

    GitHub refuses `/git/blobs` on a repository with no commits ("Git Repository is empty"),
    and no other endpoint can create the first object. Writing the root `.gitignore` — which
    is identical in every local commit — costs one extra ancestor commit and keeps the final
    tree byte-identical.
    """
    path = ".gitignore"
    try:
        content = git_bytes("show", f"{sha}:{path}")
    except subprocess.CalledProcessError:
        path = "README.md"
        content = git_bytes("show", f"{sha}:{path}")
    print(f"bootstrapping empty repository with {path}")
    if dry_run:
        return "<bootstrap>"
    result = api(
        token,
        "PUT",
        f"/repos/{repo}/contents/{path}",
        {
            "message": "chore: create the repository",
            "content": base64.b64encode(content).decode("ascii"),
            "branch": branch,
        },
    )
    return str(result["commit"]["sha"])


def head_of(token: str, repo: str, branch: str) -> str | None:
    try:
        ref = api(token, "GET", f"/repos/{repo}/git/ref/heads/{branch}")
        return str(ref["object"]["sha"])
    except SystemExit:
        return None


def push(repo: str, branch: str, dry_run: bool) -> None:
    token = token_from_git()
    who = api(token, "GET", "/user")
    print(f"authenticated as {who.get('login')} -> {repo}")

    chain = commits(branch)
    if not chain:
        raise SystemExit(f"branch {branch!r} has no commits")

    remote = f"/repos/{repo}/git"
    head = head_of(token, repo, branch)
    parents: list[str] = [head] if head else []
    if not head:
        parents = [bootstrap(token, repo, branch, chain[0], dry_run)]
    for index, sha in enumerate(chain, 1):
        meta = meta_of(sha)
        entries = files_at(sha)
        subject = meta["message"].splitlines()[0] if meta["message"] else "(no message)"
        print(f"[{index}/{len(chain)}] {sha[:7]} {subject[:60]} ({len(entries)} files)")
        if dry_run:
            parents = ["<dry-run>"]
            continue

        tree_entries = []
        for mode, path, object_sha in entries:
            blob = api(
                token,
                "POST",
                f"{remote}/blobs",
                {"content": base64.b64encode(git_bytes("cat-file", "blob", object_sha)).decode("ascii"), "encoding": "base64"},
            )
            tree_entries.append({"path": path, "mode": mode, "type": "blob", "sha": blob["sha"]})

        tree = api(token, "POST", f"{remote}/trees", {"tree": tree_entries})
        commit = api(
            token,
            "POST",
            f"{remote}/commits",
            {
                "message": meta["message"],
                "tree": tree["sha"],
                "parents": parents,
                "author": {"name": meta["author_name"], "email": meta["author_email"], "date": meta["author_date"]},
                "committer": {
                    "name": meta["committer_name"],
                    "email": meta["committer_email"],
                    "date": meta["committer_date"],
                },
            },
        )
        parents = [commit["sha"]]

        if not head and index == 1:
            api(token, "PATCH", f"{remote}/refs/heads/{branch}", {"sha": commit["sha"], "force": True})
        else:
            api(token, "PATCH", f"{remote}/refs/heads/{branch}", {"sha": commit["sha"], "force": True})

    if dry_run:
        print("dry run: nothing was written")
    else:
        print(f"pushed {len(chain)} commit(s); head = {parents[0]}")
        print(f"local tree == remote tree: run `git fetch origin` then `git diff {branch} origin/{branch} --stat`")
        print("note: commit ids differ from local ones (different committer signature), trees do not")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="owner/name on GitHub")
    parser.add_argument("--branch", default="master")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    push(args.repo, args.branch, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
