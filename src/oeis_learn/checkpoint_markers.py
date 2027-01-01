"""Read authenticated commit markers and maintain the recovery watermark."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from .checkpoint_files import digest, file_stamp, fsync_directory, observed
from .tested import encode


class RecoveryUnavailable(ValueError):
    """The caller must restore these inputs or use a compatible revision."""


def marker_bytes(record):
    return json.dumps(record, allow_nan=False, sort_keys=True).encode()


def marker_name(generation, raw):
    return f"{generation:016d}-{hashlib.sha256(raw).hexdigest()}.commit"


def read_marker(path):
    """Return the identity of the descriptor that supplied the authenticated bytes."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("indirect recovery marker")
    stamp = file_stamp(before)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if file_stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError("changed recovery marker")
        raw = stream.read()
        if file_stamp(os.fstat(stream.fileno())) != stamp or observed(path) != stamp:
            raise ValueError("changed recovery marker")
    return raw, stamp


def metadata_seal(row):
    """Bind the verified logical publication to the exact frozen SQL image.

    Only a writer which completed full validation publishes this receipt.
    The last clock sample is collected under the freeze. It has no effect
    on the queries and is still authenticated by the outer commit digest.
    """
    payload = {k: v for k, v in row.items() if k not in ("verified_metadata", "discovery_clock")}
    return hashlib.sha256(encode(["publication-metadata/v1", payload])).hexdigest()


class PublicationLog:
    """A publication names one immutable cut and its actual predecessor."""

    digest = staticmethod(digest)

    def __init__(self, root, timing):
        self.root = Path(root) / "recovery"
        self.timing = timing
        self._marker_names = None
        self._checking = None

    @property
    def receipt(self):
        return self.root.parent / "recovery-generation"

    def _watermark(self):
        if self.receipt.is_symlink():
            raise ValueError("indirect recovery generation, repair the publication")
        try:
            raw = self.receipt.read_bytes()
        except FileNotFoundError:
            return None
        if raw.startswith(b"{"):
            # The first marker waits at this name immediately before
            # publication. Its presence proves that rename did not happen.
            try:
                row = self._parse_marker(raw, 1)
                if row["parent"] is None and self.receipt.stat().st_nlink == 1:
                    return 0
            except (ValueError, KeyError, TypeError):
                pass
        if not re.fullmatch(rb"published/v1 [0-9]{16}\n", raw):
            raise ValueError("invalid recovery generation, repair the publication")
        return int(raw.split()[1])

    def _remember(self, number):
        """A zero is written before the first tail can exist. Advance only
        after the marker is durable, independently of the recovery tree.
        """
        directory = self.root.parent
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            stream.write(f"published/v1 {number:016d}\n".encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(Path(stream.name), self.receipt)
        fsync_directory(directory)

    def has_publication(self):
        """Read-only check. Never infer a new study from silence."""
        if self._records():
            return True
        generation = self._watermark()
        directory = self.root.parent
        evidence = any((directory / name).exists() for name in ("migration.json", "history"))
        tail = any((directory / ("current.sqlite" + s)).exists() for s in ("", "-wal", "-shm", "-journal"))
        objects = list(self.root.iterdir()) if self.root.exists() else []
        if (generation or evidence or generation is None and (objects or tail)
                or any(p.name.endswith(".commit") or re.match(r"[0-9]{16}-", p.name) for p in objects)):
            raise ValueError("published recovery markers missing or malformed, repair from the stopped backup")
        return False

    def next_generation(self, *, refresh=False):
        records = self._records(refresh=refresh)
        return max(self._watermark() or 0, int(records[0].name[:16]) if records else 0) + 1

    def _records(self, *, strict=False, refresh=False):
        if not strict and not refresh and self._checking is not None:
            return list(self._checking)
        if self.root.is_symlink():
            raise ValueError("indirect recovery directory")
        try:
            # glob suppresses directory read errors. A denied directory is
            # not evidence that this is a new study.
            before = file_stamp(self.root.lstat())
            # A same-tick rename can preserve every directory stamp field.
            # Selection and retirement must see a fresh listing. The writer
            # can still share names between pair checks within a save.
            if strict or refresh or self._marker_names is None or self._marker_names[0] != before:
                markers, unexpected = [], False
                with os.scandir(self.root) as files:
                    for item in files:
                        if item.name.endswith(".commit"):
                            if re.fullmatch(r"[0-9]{16}-[0-9a-f]{64}\.commit", item.name):
                                markers.append(self.root / item.name)
                            else:
                                unexpected = True
                if self.timing.enabled:
                    self.timing.counters["recovery_directory_walks"] += 1
                self._marker_names = before, sorted(markers, reverse=True), unexpected
            if strict and self._marker_names[2]:
                raise ValueError("unexpected recovery marker")
            return list(self._marker_names[1])
        except FileNotFoundError:
            return []

    @staticmethod
    def _check_inputs(inputs, *, private=False):
        # Even the earliest format-1 work images identify a snapshot and
        # all three roots. Check structure before comparing caller settings.
        config = inputs.get("configuration")
        roots = inputs.get("roots")
        if (not isinstance(config, dict) or not isinstance(config.get("snapshot"), str)
                or not re.fullmatch("[0-9a-f]{64}", config["snapshot"]) or not isinstance(roots, dict)
                or type(roots.get("generation")) is not int or roots["generation"] < 0
                or not {"evidence", "membership", "learning"}.issubset(roots)
                or not private and isinstance(roots["evidence"], dict)):
            raise ValueError("missing recovery configuration or membership roots")

    def _marker(self, path):
        raw, stamp = read_marker(path)
        generation = int(path.stem[:16])
        if marker_name(generation, raw) != path.name:
            raise ValueError("commit digest")
        row = self._parse_marker(raw, generation)
        if observed(path) != stamp:
            raise ValueError("changed recovery marker")
        return row

    def _parse_marker(self, raw, generation):
        row = json.loads(raw)
        if type(row["format"]) is int and row["format"] > 1:
            raise RecoveryUnavailable("unsupported recovery format, use its producing revision")
        if (type(row["format"]) is not int or row["format"] != 1 or type(row["generation"]) is not int
                or row["generation"] <= 0 or row["generation"] != generation):
            raise ValueError("invalid recovery point")
        self._check_inputs(row["inputs"])
        if (("ranges" in row) != ("tail" in row)
                or "ranges" in row and not isinstance(row["ranges"], dict)):
            raise ValueError("invalid recovery ranges")
        for field in ("learner_replica", "work_replica"):
            if field in row and (row[field] is not True or field == "work_replica" and "ranges" in row):
                raise ValueError("invalid recovery replica slot")
        for name in ("work", "learner"):
            if not re.fullmatch("[0-9a-f]{64}", row[name]):
                raise ValueError(f"invalid {name} address")
        return row

    def history(self, dependencies=None):
        """Complete physical inventory in publication order, including repaired forks.

        Generation numbers are never reused. A fallback's child names its
        actual parent. Rejected markers and objects remain obligations until
        restored from backup. A selected profile alone has no deletion rights.
        """
        if self.profile_only():
            raise ValueError("incomplete profile clone cannot authorize retirement or portable export")
        markers = self._records(strict=True)
        if (not markers or int(markers[0].name[:16]) != len(markers)
                or (self._watermark() or 0) > len(markers)):
            raise ValueError("incomplete recovery inventory, repair missing or duplicate markers from backup")
        rows = []
        for n, marker in enumerate(reversed(markers), 1):
            if dependencies is not None:
                dependencies.setdefault(marker, observed(marker))
            row = self._marker(marker)
            parent = row.get("parent")
            if (row["generation"] != n or n == 1 and parent is not None
                    or n > 1 and (not parent or not 0 < parent[0] < n
                                 or rows[parent[0]-1][1]["work"] != parent[1])):
                raise ValueError("incomplete recovery ancestry")
            if "rejected" in row:
                skipped = row["rejected"]
                if (not self.forked(row) or not isinstance(skipped, list)
                        or len(skipped) != n-parent[0]-1
                        or any(g != ordinal or not isinstance(reason, str)
                               for ordinal, (g, reason) in enumerate(skipped, parent[0]+1))):
                    raise ValueError("incomplete recovery rejection history, repair from backup")
            rows.append((marker, row))
        return rows

    @staticmethod
    def forked(row):
        # Older writers kept the exact parent but did not persist a reason
        # for bypassing a generation. All skipped commits still have to pass
        # the complete history check before any retirement or export.
        return row.get("parent") is not None and row["parent"][0]+1 != row["generation"]

    def profile_only(self):
        flag = self.root.parent / ".profile-clone"
        return flag.exists() or flag.is_symlink()

    def _parent(self, row, markers):
        if row.get("parent") is None:
            return None
        generation, digest = row["parent"]
        if (type(generation) is not int or not 0 < generation < row["generation"]
                or not re.fullmatch("[0-9a-f]{64}", digest)):
            raise ValueError("invalid recovery parent")
        # A stopped profile may retain just its selected pair. A predecessor
        # that is also present must agree exactly, including its step prefix.
        prior = [p for p in markers if int(p.name[:16]) == generation]
        if not prior:
            return None
        if len(prior) != 1:
            raise ValueError("ambiguous recovery parent")
        try:
            parent = self._marker(prior[0])
        except ValueError:
            # Each image authenticates its entire history. Loss of its
            # fallback marker cannot make the independent head unreadable.
            # An intact but conflicting parent must still be rejected.
            if (not prior[0].is_symlink() and prior[0].is_file()
                    and self.digest(prior[0]) != prior[0].stem[17:]):
                return None
            raise
        if parent["work"] != digest:
            raise ValueError("changed recovery parent")
        self._independent(row, parent)
        return parent

    @staticmethod
    def _independent(row, parent):
        if not parent:
            return
        # A historical range cut can be followed by a standalone image.
        # Evidence still has to alternate from the actual fallback slot.
        if ("ranges" in parent and "ranges" in row and parent["ranges"]["slot"] == row["ranges"]["slot"]
                or "evidence" in parent and ("evidence" not in row
                    or parent["evidence"]["slot"] == row["evidence"]["slot"])):
            raise ValueError("recovery generations must use independent replicas")
