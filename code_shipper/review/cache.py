"""Review cache keyed on (repo, head_sha), with the question it answered recorded — C20, M9.

A review of a head we have already reviewed should not cost a model call. The cache is deliberately
keyed on the **head SHA**, not on a PR number: a PR whose head moved has genuinely different content,
and serving the previous review would be the worst kind of stale — plausible, confident, and about
code that is no longer there.

A head SHA is not a question, though. It says which tree this is; it does not say how deeply the tree was
read, which part of the change was in scope, or which policy the lenses were given. Keying on the SHA alone
meant a `deep` request was answered by a `quick` entry with zero model calls — at a head where an important
finding was already known (measured at 4d1a53c). So an entry records `level`, `scope` and a
`policy_revision`, and `match()` refuses an entry that cannot show all three match.

Why the same file is reused rather than one per (head, level): one entry per head keeps `get()`, which the
surfaces use to render findings without a token, unambiguous — "the last review of this head". The cost of
a mismatch is one more review, which is the cost correctness is allowed to charge here.

A corrupt or unreadable entry is a miss, never a crash: a cache is an optimisation, and an
optimisation that can fail a review is not worth having.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any


def policy_revision(*, profile: str, intent: str, repo_rules: str, claims: str,
                    memory_mode: str, paths: tuple[str, ...] | list[str]) -> str:
    """A stable digest of the inputs that decide *what the lenses are asked*.

    Not the level (that is a separate key part) and not the diff (the head SHA covers it). Anything that
    changes a prompt but not the tree — a repository rules file, an intent block, the volume profile, bot
    claims, review memory, the reviewed path set — must make the old answer unusable, because the lenses
    were asked a different question.

    A field that is not in this digest cannot invalidate the cache. That is the honest limit, and the test
    for it is `test_policy_revision_is_stable_and_sensitive`.
    """
    payload = {
        "profile": profile,
        "intent": intent,
        "repo_rules": repo_rules,
        "claims": claims,
        "memory_mode": memory_mode,
        "paths": sorted(paths),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


class ReviewCache:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root) / "review-cache"

    def _path(self, repo: str, head_sha: str) -> Path:
        key = hashlib.sha256(f"{repo}\x1f{head_sha}".encode()).hexdigest()[:24]
        safe_head = "".join(c for c in head_sha if c.isalnum())[:12]
        return self.root / f"{safe_head}-{key}.json"

    def get(self, repo: str, head_sha: str) -> dict[str, Any] | None:
        path = self._path(repo, head_sha)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        return payload.get("review")

    def put(self, repo: str, head_sha: str, review: dict[str, Any], *,
            level: str = "", scope: str = "", policy_revision: str = "",
            decision: dict[str, Any] | None = None) -> None:
        """Write the cache entry with a plain write, deliberately.

        Everywhere else in this tree a plain `write_text` is a bug, because a torn file read as empty and
        then overwritten destroys data. Here it does not: a torn entry fails to parse, the lookup misses,
        and the review runs again. A cache miss costs one model call, which is the exact thing a cache
        exists to absorb. Making this atomic would be work spent protecting data whose loss is the
        design, so it stays a plain write — and this comment says why, so it is not "fixed" later by
        someone applying the rule everywhere.

        The parameters default to empty on purpose: a caller with no opinion writes an entry that answers
        no depth question, and `match()` will never serve it. Silent reuse is the bug; silence here is not.
        """
        path = self._path(repo, head_sha)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"repo": repo, "head_sha": head_sha, "cached_at": time.time(),
                            "level": level, "scope": scope,
                            "policy_revision": policy_revision,
                            # The decision this entry's review produced. Without it a cache hit could only
                            # report the level and the counts, and a record built from an empty outcome said
                            # `clear` over an open finding (measured at 78f83bc).
                            "decision": decision or {},
                            "review": review}, sort_keys=True),
                encoding="utf-8",
            )
        except OSError:
            # A cache write that fails is not a review failure.
            pass

    def match(self, repo: str, head_sha: str, *, level: str, scope: str,
              policy_revision: str) -> dict[str, Any] | None:
        """The stored review, but only if it answered this exact question.

        Level, scope and policy revision must all match. An entry that recorded none of them — one written
        before this existed, or by a caller that did not say — never matches: it cannot show that it
        answered the question being asked, and a cache that guesses is worse than a cache that misses.

        Returns the whole entry, so a hit can also read the ``decision`` the cached review produced.
        """
        path = self._path(repo, head_sha)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("level") != level:
            return None
        if payload.get("scope") != scope:
            return None
        if payload.get("policy_revision") != policy_revision:
            return None
        review = payload.get("review")
        if not isinstance(review, dict):
            return None
        entry = dict(payload)
        entry["review"] = review
        return entry

    def clear(self, repo: str | None = None) -> int:
        removed = 0
        for path in self.root.glob("*.json") if self.root.exists() else []:
            try:
                if repo is not None:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    if payload.get("repo") != repo:
                        continue
                path.unlink()
                removed += 1
            except (OSError, json.JSONDecodeError):
                continue
        return removed
