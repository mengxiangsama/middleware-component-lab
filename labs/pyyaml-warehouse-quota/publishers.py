"""Cooperating publishers sharing one trusted, append-only local release directory."""
import errno
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from admission import Blocked, approval_identity, approve, register
from release import Quotas, publish, validate_bundle


def bundle_dir(root, approval):
    # Both the business revision and the two named digests select the directory.
    identity = json.dumps(approval, sort_keys=True, separators=(",", ":")).encode()
    return root / sha256(identity).hexdigest()


def stage(root, candidate, frozen):
    """Deliver a private, validated snapshot without changing the active approval."""
    target = bundle_dir(root, approval_identity(candidate))

    # Publish never writes to an existing release. A concurrent identical submission
    # may already own this path. Reuse only after reading back the complete bundle.
    with TemporaryDirectory(dir=root, prefix=".incoming-") as tmp:
        staged = Path(tmp) / "bundle"
        staged.mkdir()
        publish(staged, candidate.revision, frozen)
        if Quotas(staged).reload() != candidate:
            raise Blocked("staged bundle differs from candidate")
        try:
            staged.rename(target)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                raise
    if Quotas(target).reload() != candidate:
        raise Blocked("stored bundle differs from candidate")


def deploy(db, root, revision, files, *, expected, expected_mod):
    """Content-based approval when the caller only needs the current value."""
    if type(expected_mod) is not int or expected_mod < 0:
        raise ValueError("pass the approval key revision observed while editing")
    frozen = dict(files)
    stage(root, validate_bundle(revision, frozen), frozen)
    return approve(db, revision, frozen, expected=expected, expected_mod=expected_mod)


def plan(db, root, attempt, outstanding):
    return register(db, root, attempt, outstanding, directory=bundle_dir)
