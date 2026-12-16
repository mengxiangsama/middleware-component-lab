"""Read-only exact-platform gate for the isolated registry lab."""
import argparse
import hashlib
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import (HTTPRedirectHandler, ProxyHandler, Request, build_opener)


OCI = "application/vnd.oci.image."
INDEXES = (OCI + "index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFESTS = (OCI + "manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json")
CONFIGS = (OCI + "config.v1+json", "application/vnd.docker.container.image.v1+json")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
NAME = re.compile(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*\Z")
TAG = re.compile(r"[\w][\w.-]{0,127}\Z", re.ASCII)
LIMIT = 4 * 1024 * 1024


class GateError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def digest(value):
    return "sha256:" + hashlib.sha256(value).hexdigest()


def get(opener, base, path, accept=None):
    headers = {"Accept": ", ".join(accept)} if accept else {}
    try:
        with opener.open(Request(base + path, headers=headers), timeout=6) as reply:
            data = reply.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise GateError("metadata exceeds lab limit")
            return data, reply.headers
    except HTTPError as e:
        raise GateError(f"registry request failed HTTP {e.code}") from e
    except (URLError, TimeoutError, OSError) as e:
        raise GateError("registry transport failed; no platform conclusion") from e


def descriptor(d):
    if not isinstance(d, dict) or not DIGEST.fullmatch(str(d.get("digest", ""))):
        raise GateError("unsupported descriptor digest")
    size = d.get("size")
    if type(size) is not int or not 0 <= size <= LIMIT:
        raise GateError("unsupported descriptor size")
    return d["digest"], size


def read_json(data):
    try:
        v = json.loads(data)
    except (UnicodeError, json.JSONDecodeError) as e:
        raise GateError("invalid registry JSON") from e
    if not isinstance(v, dict):
        raise GateError("expected JSON object")
    return v


def platform_token(value):
    # Lab policy for a concrete os/arch declaration, not a registry format rule.
    return (isinstance(value, str) and value != "unknown"
            and re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value) is not None)


def require_image_role(body, *, direct_path=()):
    """Pause deployment for review. A subject is a relationship, not an artifact classifier."""
    for field in ("artifactType", "subject"):
        if field in body:
            # Tree traversal already adds the root and child digests to errors.
            prefix = f"platform unresolved at {' -> '.join(direct_path)}: " if direct_path else ""
            raise GateError(f"{prefix}review {field} before deploying")


def select_direct(children, os_name, arch):
    """Only decide uniqueness or absence when all direct entries are classifiable."""
    if not isinstance(children, list):
        raise GateError("invalid image index")
    matches = []
    unresolved = set()
    for entry in children:
        descriptor(entry)
        if "artifactType" in entry:
            unresolved.add(f"artifactType on child descriptor {entry['digest']}")
            continue
        media = entry.get("mediaType")
        if media in INDEXES:
            unresolved.add("nested index")
            continue
        if media not in MANIFESTS:
            unresolved.add("unclassified child type")
            continue
        platform = entry.get("platform")
        if not isinstance(platform, dict) or not all(
                platform_token(platform.get(key)) for key in ("os", "architecture")):
            unresolved.add("incomplete platform")
            continue
        if (platform["os"], platform["architecture"]) == (os_name, arch):
            matches.append(entry)

    if len(matches) > 1:
        raise GateError("multiple matches; validate variant policy before deploying")
    if unresolved:
        reasons = ", ".join(sorted(unresolved))
        raise GateError(f"platform unresolved: {reasons}; inspect before deploying")
    if not matches:
        raise GateError("platform absent from direct index declarations")
    return matches[0]


def inspect_tree(root, mime, obj, target, manifest, read_config):
    """Audit every path. Repeated edges count, even when their digests are equal."""
    nodes = leaves = 0
    matches = []

    def walk(kind, body, path, labels):
        nonlocal nodes, leaves
        nodes += 1
        require_image_role(body)
        if kind in INDEXES:
            entries = body.get("manifests")
            if not isinstance(entries, list) or not entries:
                raise GateError("empty or invalid index")
            for entry in entries:
                if len(path) > 8 or nodes >= 64:
                    raise GateError("tree traversal limit exceeded")
                ref, _ = descriptor(entry)
                if "artifactType" in entry:
                    raise GateError(f"unclassified child {ref}: artifactType on child descriptor")
                if entry.get("mediaType") not in INDEXES + MANIFESTS:
                    raise GateError("unclassified child type")
                child_labels = labels
                if "platform" in entry:
                    child_labels += (entry["platform"],)
                try:
                    child, media, data = manifest(ref, entry)
                    walk(media, data, path + [child], child_labels)
                except GateError as error:
                    raise GateError(f"child {ref}: {error}") from error
            return

        config_digest, cfg = read_config(body)
        leaves += 1
        actual = cfg.get("os"), cfg.get("architecture")
        variants = set()
        for label in (*labels, cfg):
            if not isinstance(label, dict) or not all(
                    platform_token(label.get(key)) for key in ("os", "architecture")):
                raise GateError("incomplete platform")
            if (label["os"], label["architecture"]) != actual:
                raise GateError("path conflicts with image config")
            if "variant" in label:
                if not platform_token(label["variant"]):
                    raise GateError("incomplete variant")
                variants.add(label["variant"])
        if len(variants) > 1:
            raise GateError("conflicting variants along path")
        if actual == target:
            matches.append((path, config_digest))

    try:
        walk(mime, obj, [root], ())
    except GateError as error:
        raise GateError(f"platform unresolved at {root}: {error}") from error

    if not matches:
        raise GateError(f"platform absent after tree audit at {root}: leaves={leaves}")
    if len(matches) != 1:
        distinct = len({path[-1] for path, _ in matches})
        raise GateError(f"multiple matching paths at {root}: paths={len(matches)} manifests={distinct}")
    path, config_digest = matches[0]
    return {"audit": "metadata-only", "platform": "/".join(target), "root_digest": root,
            "path": path, "nodes": nodes, "leaves": leaves,
            "manifest_digest": path[-1], "config_digest": config_digest}


def verify(base, repo, reference, os_name, arch, *, tree=False):
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", base):
        raise GateError("lab only supports a trusted isolated loopback registry")
    if not NAME.fullmatch(repo) or not (TAG.fullmatch(reference) or DIGEST.fullmatch(reference)):
        raise GateError("invalid repository or reference")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    prefix = f"/v2/{repo}"

    def manifest(ref, expected=None):
        data, h = get(opener, base, prefix + "/manifests/" + ref, INDEXES + MANIFESTS)
        actual = digest(data)
        if h.get("Docker-Content-Digest") != actual or (DIGEST.fullmatch(ref) and ref != actual):
            raise GateError("registry manifest digest mismatch")
        mime = h.get_content_type()
        if mime not in INDEXES + MANIFESTS:
            raise GateError("unsupported manifest type")
        if expected and (len(data) != expected["size"] or mime != expected["mediaType"]):
            raise GateError("child descriptor length/type mismatch")
        obj = read_json(data)
        if obj.get("schemaVersion") != 2 or obj.get("mediaType", mime) != mime:
            raise GateError("invalid manifest header/schema")
        return actual, mime, obj

    def read_config(obj):
        config = obj.get("config")
        config_digest, config_size = descriptor(config)
        if config.get("mediaType") not in CONFIGS:
            raise GateError("not a supported image config")
        data, _ = get(opener, base, prefix + "/blobs/" + config_digest)
        if digest(data) != config_digest or len(data) != config_size:
            raise GateError("config digest/length mismatch")
        cfg = read_json(data)
        return config_digest, cfg

    if tree and not all(platform_token(token) for token in (os_name, arch)):
        raise GateError("invalid target platform")
    root, mime, obj = manifest(reference)
    if tree:
        return inspect_tree(root, mime, obj, (os_name, arch), manifest, read_config)
    require_image_role(obj, direct_path=(root,))
    if mime in INDEXES:
        entry = select_direct(obj.get("manifests"), os_name, arch)
        child, _, obj = manifest(entry["digest"], entry)
        require_image_role(obj, direct_path=(root, child))
    else:
        child = root
    config_digest, cfg = read_config(obj)
    if (cfg.get("os"), cfg.get("architecture")) != (os_name, arch):
        raise GateError("destination image config has different platform")
    if mime in INDEXES:
        variant = entry["platform"].get("variant")
        if variant and cfg.get("variant") and variant != cfg["variant"]:
            raise GateError("platform variant mismatch between descriptor and config")
    return {"platform": f"{os_name}/{arch}", "root_digest": root, "manifest_digest": child,
            "config_digest": config_digest}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("url", "repo", "reference", "platform"):
        parser.add_argument(arg)
    parser.add_argument("--tree", action="store_true", help="audit all metadata paths, not runtime selection")
    args = parser.parse_args()
    try:
        os_name, arch = args.platform.split("/")
        report = verify(args.url, args.repo, args.reference, os_name, arch, tree=args.tree)
        print(json.dumps(report, sort_keys=True))
    except (GateError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
