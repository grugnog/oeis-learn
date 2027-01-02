"""Validate unfinished proposals before either migration or training restore."""

import json

from . import CATALOG_PAGE_SIZE, _native, attribution, retained

PROPOSAL_SOURCES = ("model", "independent", "edit", "archive_transfer")


def program(job):
    if "proposal_source" in job and job["proposal_source"] not in PROPOSAL_SOURCES:
        raise ValueError("incompatible proposal source")
    attribution.validate(job["origin"])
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
