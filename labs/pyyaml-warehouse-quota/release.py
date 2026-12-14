"""Publish one complete picking plan for a process serving two required warehouses."""
from hashlib import sha256
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from types import MappingProxyType
from typing import Mapping, NamedTuple, Optional

import yaml

from quota import StrictConfigLoader, parse_limits


# Independent business requirements. Never derive this list from the incoming files.
REQUIRED = ("east", "west")


class Snapshot(NamedTuple):
    revision: int
    limits: Mapping[str, int]
    digests: Mapping[str, str]

    def pick(self, warehouse: str, outstanding: int) -> int:
        if type(outstanding) is not int or outstanding < 0:
            raise ValueError("expected non-negative outstanding units")
        return min(outstanding, self.limits[warehouse])


def _check_revision(revision):
    if type(revision) is not int or revision <= 0:
        raise ValueError("expected a positive revision")


def _header(root):
    text = (root / "release.yaml").read_text(encoding="utf-8")
    manifest = yaml.load(text, Loader=StrictConfigLoader)
    if type(manifest) is not dict or set(manifest) != {"revision", "sha256"}:
        raise ValueError("invalid release header")
    _check_revision(manifest["revision"])
    hashes = manifest["sha256"]
    if type(hashes) is not dict or set(hashes) != set(REQUIRED):
        raise ValueError("incomplete release")
    if any(type(h) is not str or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values()):
        raise ValueError("invalid digest")
    return manifest["revision"], hashes


def _check_order(candidate, previous_revision, previous_digests):
    if candidate.revision < previous_revision:
        raise ValueError("stale release")
    if candidate.revision == previous_revision and candidate.digests != previous_digests:
        raise ValueError("conflicting release")


def validate_bundle(revision, files: Mapping[str, bytes]) -> Snapshot:
    _check_revision(revision)
    if set(files) != set(REQUIRED):
        raise ValueError("expected exactly the required warehouses")
    limits, digests = {}, {}
    for name in REQUIRED:
        data = files[name]
        if type(data) is not bytes:
            raise ValueError("expected immutable file bytes")
        values = parse_limits(data.decode("utf-8"))
        if set(values) != {name} or values[name] > 100:
            raise ValueError(f"{name}: expected only this warehouse and a limit of 1..100")
        limits[name] = values[name]
        digests[name] = sha256(data).hexdigest()
    # Both dictionaries are private and have no remaining mutable aliases.
    return Snapshot(revision, MappingProxyType(limits), MappingProxyType(digests))


def _replace(path: Path, data: bytes) -> None:
    out = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with out:
            out.write(data)
        os.replace(out.name, path)
    except BaseException:
        Path(out.name).unlink(missing_ok=True)
        raise


def publish(root: Path, revision: int, files: Mapping[str, bytes]) -> None:
    """One trusted, serialized publisher supplies the whole release, not a live directory."""
    frozen = dict(files)
    plan = validate_bundle(revision, frozen)
    try:
        previous = _header(root)
    except FileNotFoundError:
        pass  # Initial deployment. The caller must serialize publishers.
    else:
        _check_order(plan, *previous)
    # Rewrite even on an exact replay: it can repair an interrupted file delivery.
    manifest = yaml.safe_dump({"revision": revision, "sha256": dict(plan.digests)})
    for name in REQUIRED:
        _replace(root / f"{name}.yaml", frozen[name])
    _replace(root / "release.yaml", manifest.encode("utf-8"))


class Quotas:
    def __init__(self, root: Path):
        self._root = root
        self._lock = Lock()
        self._active: Optional[Snapshot] = None

    def _read_candidate(self) -> Snapshot:
        revision, expected = _header(self._root)
        files = {}
        for name in REQUIRED:
            data = (self._root / f"{name}.yaml").read_bytes()
            if sha256(data).hexdigest() != expected[name]:
                raise ValueError(f"{name}: digest mismatch")
            files[name] = data  # Parse these exact bytes. Never reopen the path after checking.
        return validate_bundle(revision, files)

    def reload(self) -> Snapshot:
        candidate = self._read_candidate()
        with self._lock:
            old = self._active
            if old is not None:
                _check_order(candidate, old.revision, old.digests)
                if candidate.revision == old.revision:
                    return old
            self._active = candidate
            return candidate

    def snapshot(self) -> Snapshot:
        """Call once at request admission, then reuse the returned object for all picks."""
        with self._lock:
            if self._active is None:
                raise RuntimeError("no usable picking plan")
            return self._active
