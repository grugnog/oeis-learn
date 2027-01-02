"""Validate unfinished proposals before either migration or training restore."""

import json

from . import CATALOG_PAGE_SIZE, _native, attribution, retained

PROPOSAL_SOURCES = ("model", "independent", "edit", "archive_transfer")


def program(job):
    if "proposal_source" in job and job["proposal_source"] not in PROPOSAL_SOURCES:
        raise ValueError("incompatible proposal source")
    attribution.validate(job["origin"], child=job["structure"])
    retained.validate_refit(job["origin"], job["structure"])
    _native.tokens(job["structure"])


def require_prompt(prompt, label, recovery):
    if prompt != json.loads(recovery.prompt(prompt["entry"])):
        raise ValueError(f"incompatible {label}")


def buffers(search, continuation, version, check_prompt):
    ready = search.get("transfer_ready", [])
    if len(ready) > 64:
        raise ValueError("oversized transfer queue")
    for req in ready:
        check_prompt(req["prompt"], "transfer recipient")
        _native.tokens(req["structure"])
        if "origin" not in req:
            raise ValueError("missing transfer origin")
        attribution.validate(req["origin"])
    if not continuation:
        return ready, []
    pages, = continuation
    proposed = search.get("proposal_version")
    if (not isinstance(pages, list) or not pages or type(proposed) is not int
            or type(version) is not int or not 0 <= proposed <= version):
        raise ValueError("incompatible decoded proposal continuation")
    for page in pages:
        if not isinstance(page, list) or not 1 <= len(page) <= CATALOG_PAGE_SIZE:
            raise ValueError("incompatible decoded proposal page")
        for prompt, structure in page:
            check_prompt(prompt, "decoded proposal prompt")
            _native.tokens(structure)
    return ready, pages


def worker_split(row, policy):
    """Only reuse a fully acknowledged split under the same CPU policy."""
    if not row or any(row.get(name) != value for name, value in policy.items()):
        return None
    split = row.get("split")
    if (not isinstance(split, list) or len(split) != 3 or any(type(n) is not int or n < 1 for n in split)
            or split[0] != 2 or split[1] > 16 or split[2] > policy["ceiling"] or sum(split) > policy["budget"]):
        raise ValueError("incompatible saved worker capacity")
    if row.get("reevaluate") is not None:
        pending = row["reevaluate"]
        if (not isinstance(pending, list) or len(pending) != 3 or pending[0] not in ("solver", "check")
                or type(pending[1]) not in (int, float) or not 0 < pending[1] < float("inf")
                or type(pending[2]) is not int or pending[2] <= 0):
            raise ValueError("incompatible worker observation")
    if type(row.get("startup_done")) is not bool:
        raise ValueError("missing saved startup state")
    return split
