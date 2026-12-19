"""Read-only exact-platform gate for the isolated registry lab."""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import selectors
import subprocess
import tempfile
import time
import zlib
from http.client import HTTPException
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
                raise GateError("response exceeds lab limit")
            return data, reply.headers
    except HTTPError as e:
        raise GateError(f"registry request failed HTTP {e.code}") from e
    except (URLError, TimeoutError, OSError, HTTPException) as e:
        raise GateError("registry transport failed; no platform conclusion") from e


def descriptor(d):
    if not isinstance(d, dict) or not DIGEST.fullmatch(str(d.get("digest", ""))):
        raise GateError("unsupported descriptor digest")
    size = d.get("size")
    if type(size) is not int or not 0 <= size <= LIMIT:
        raise GateError("unsupported descriptor size")
    return d["digest"], size


def read_json(data):
    def unique_fields(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise GateError("duplicate JSON key")
        return obj

    def invalid_constant(_):
        raise GateError("non-finite JSON constant")

    try:
        v = json.loads(data, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as e:
        raise GateError("invalid registry JSON") from e
    if not isinstance(v, dict):
        raise GateError("expected JSON object")
    return v


def platform_token(value):
    # Lab policy for a concrete os/arch declaration, not a registry format rule.
    return (isinstance(value, str) and value != "unknown"
            and re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value) is not None)


REFERENCE = "vnd.docker.reference."
IN_TOTO = "application/vnd.in-toto+json"
PREDICATE = "in-toto.io/predicate-type"


def annotations(obj):
    values = obj.get("annotations", {})
    if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
        raise GateError("invalid annotations")
    return values


def has_reference(obj):
    return any(key.startswith(REFERENCE) for key in annotations(obj))


def has_statement(body):
    layers = body.get("layers")
    return isinstance(layers, list) and any(
        isinstance(layer, dict) and layer.get("mediaType") == IN_TOTO for layer in layers)


def require_image_role(body, *, direct_path=()):
    """Pause deployment for review. A subject is a relationship, not an artifact classifier."""
    # Tree traversal already adds the root and child digests to errors.
    prefix = f"platform unresolved at {' -> '.join(direct_path)}: " if direct_path else ""
    for field in ("artifactType", "subject"):
        if field in body:
            raise GateError(f"{prefix}review {field} before deploying")
    if has_reference(body) or has_statement(body):
        raise GateError(prefix + "review Docker reference or in-toto layers before deploying")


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
        if has_reference(entry):
            unresolved.add("Docker reference on child descriptor " + entry["digest"])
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


def zstd_diff_id(compressed):
    """Decode a small layer through a bounded pipe; require successful stream completion."""
    with tempfile.TemporaryFile() as source:
        source.write(compressed)
        source.seek(0)
        try:
            child = subprocess.Popen(["zstd", "-q", "-d", "-c", "-M16MiB"], stdin=source,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except FileNotFoundError as error:
            raise GateError("zstd executable required for this layer type") from error
        try:
            digestor = hashlib.sha256()
            size = 0
            deadline = time.monotonic() + 5
            with selectors.DefaultSelector() as ready:
                ready.register(child.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not ready.select(remaining):
                        raise GateError("zstd decode timed out")
                    chunk = os.read(child.stdout.fileno(), min(65536, LIMIT + 1 - size))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > LIMIT:
                        raise GateError("oversized uncompressed zstd layer")
                    digestor.update(chunk)
            try:
                status = child.wait(timeout=max(0, deadline-time.monotonic()))
            except subprocess.TimeoutExpired as error:
                raise GateError("zstd decode timed out") from error
            if status or not size:
                raise GateError("invalid or empty zstd layer")
            return "sha256:" + digestor.hexdigest()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdout.close()


def layer_metadata(image, cfg):
    """Match the ordered layer declarations to config before any blob downloads."""
    entries = image.get("layers")
    rootfs = cfg.get("rootfs")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 16:
        raise GateError("lab requires 1 to 16 layers")
    if not isinstance(rootfs, dict) or rootfs.get("type") != "layers":
        raise GateError("unsupported rootfs")
    ids = rootfs.get("diff_ids")
    if not isinstance(ids, list) or len(ids) != len(entries):
        raise GateError("layer count differs from rootfs.diff_ids")

    metadata = []
    for number, (entry, expected) in enumerate(zip(entries, ids), 1):
        try:
            key, size = descriptor(entry)
            media = entry.get("mediaType")
            if media not in (OCI + "layer.v1.tar", OCI + "layer.v1.tar+gzip", OCI + "layer.v1.tar+zstd"):
                raise GateError("unsupported layer type")
            if not isinstance(expected, str) or not DIGEST.fullmatch(expected):
                raise GateError("invalid DiffID")
        except GateError as error:
            raise GateError(f"layer {number}: {error}") from error
        metadata.append((key, size, media, expected))
    return metadata


def verify_layers(image, cfg, read_blob):
    """Read small OCI layers in manifest order. No extraction or execution."""
    checked = []
    for number, (key, size, media, expected) in enumerate(layer_metadata(image, cfg), 1):
        try:
            data = read_blob(key)
            if len(data) != size or digest(data) != key:
                raise GateError("blob digest/length mismatch")
            if media.endswith("+gzip"):
                try:
                    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                        data = stream.read(LIMIT + 1)
                except (OSError, EOFError, zlib.error) as error:
                    raise GateError("invalid gzip layer") from error
            if media.endswith("+zstd"):
                actual_diff_id = zstd_diff_id(data)
            else:
                if not data or len(data) > LIMIT:
                    raise GateError("empty or oversized uncompressed layer")
                actual_diff_id = digest(data)
            if actual_diff_id != expected:
                raise GateError("DiffID mismatch")
        except GateError as error:
            raise GateError(f"layer {number} {key}: {error}") from error
        checked.append({"digest": key, "size": size, "diff_id": expected})
    return checked


def inspect_tree(root, mime, obj, target, manifest, read_config, *, finish=None):
    """Audit every path. Repeated edges count, even when their digests are equal."""
    nodes = leaves = 0
    matches = []
    selected = None

    def walk(kind, body, path, labels):
        nonlocal nodes, leaves, selected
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
                if has_reference(entry):
                    raise GateError(f"unclassified child {ref}: Docker reference")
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
            # Keep one leaf for optional layer reads only after uniqueness is known.
            selected = body, cfg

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
    report = {"audit": "metadata-only", "platform": "/".join(target), "root_digest": root,
              "path": path, "nodes": nodes, "leaves": leaves,
              "manifest_digest": path[-1], "config_digest": config_digest}
    return finish(report, *selected) if finish else report


def check_statement(layer, target, read_blob):
    key, size = descriptor(layer)
    if layer.get("mediaType") != IN_TOTO:
        raise GateError("unsupported statement type")
    data = read_blob(key)
    if len(data) != size or digest(data) != key:
        raise GateError("statement length/digest mismatch")
    statement = read_json(data)
    kind = statement.get("predicateType")
    if (statement.get("_type") != "https://in-toto.io/Statement/v0.1"
            or not isinstance(kind, str) or not kind.strip()
            or not isinstance(statement.get("predicate"), dict)
            or annotations(layer).get(PREDICATE, kind) != kind):
        raise GateError("unsupported statement or predicate mismatch")
    subjects = statement.get("subject")
    if not isinstance(subjects, list) or not subjects:
        raise GateError("missing statement subjects")
    for item in subjects:
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                or item.get("digest") != {"sha256": target[7:]}):
            raise GateError("statement subject differs from referenced image")


def inspect_pairs(root, mime, obj, target, manifest, read_config, read_blob, finish):
    """Strict flat BuildKit lab profile. Structural correspondence only."""
    require_image_role(obj)
    entries = obj.get("manifests")
    if mime != INDEXES[0] or not isinstance(entries, list) or not 2 <= len(entries) <= 16:
        raise GateError("expected a flat OCI index with 2 to 16 entries")
    images, reports = {}, {}
    seen, platforms = set(), set()
    for entry in entries:
        ref, _ = descriptor(entry)
        if ref in seen or entry.get("mediaType") != MANIFESTS[0] or "artifactType" in entry:
            raise GateError("duplicate digest or unsupported child " + ref)
        seen.add(ref)
        label = entry.get("platform")
        if not isinstance(label, dict):
            raise GateError("missing child platform")
        if has_reference(entry):
            marks = annotations(entry)
            image = marks.get(REFERENCE + "digest", "")
            if (marks.get(REFERENCE + "type") != "attestation-manifest"
                    or not DIGEST.fullmatch(image) or image in reports
                    or label != {"os": "unknown", "architecture": "unknown"}):
                raise GateError("incomplete or conflicting attestation descriptor " + ref)
            reports[image] = entry
        else:
            platform = label.get("os"), label.get("architecture")
            if not all(map(platform_token, platform)) or platform in platforms:
                raise GateError("unresolved or duplicate image platform")
            platforms.add(platform)
            images[ref] = entry
    if images.keys() != reports.keys():
        raise GateError("require one attestation manifest per image")

    pairs = []
    for image, entry in reports.items():
        ref = entry["digest"]
        try:
            _, _, report = manifest(ref, entry)
            if "artifactType" in report or "subject" in report or has_reference(report):
                raise GateError("unsupported attestation manifest markers")
            _, config = read_config(report)
            layers = report.get("layers")
            if not isinstance(layers, list) or not 1 <= len(layers) <= 8:
                raise GateError("expected 1 to 8 statement layers")
            keys = [descriptor(layer)[0] for layer in layers]
            fs = config.get("rootfs")
            if (report["config"]["mediaType"] != CONFIGS[0]
                    or (config.get("os"), config.get("architecture")) != ("unknown", "unknown")
                    or not isinstance(fs, dict) or fs.get("type") != "layers"
                    or fs.get("diff_ids") != keys):
                raise GateError("attestation config mismatch")
            for layer in layers:
                check_statement(layer, image, read_blob)
        except GateError as error:
            raise GateError(f"attestation {ref} for {image}: {error}") from error
        pairs.append(dict(image=image, attestation=ref, statements=len(layers)))

    def image_config(body):
        key, cfg = read_config(body)
        if body["config"]["mediaType"] != CONFIGS[0]:
            raise GateError("expected OCI image config")
        layer_metadata(body, cfg)
        return key, cfg

    # All sidecars accounted for. Reuse the full image path/config checks,
    # preserving the digest of the original root and never resolving its tag again.
    image_index = dict(obj, manifests=list(images.values()))
    result = inspect_tree(root, mime, image_index, target, manifest, image_config, finish=finish)
    result["nodes"] += len(reports)
    result["leaves"] += len(reports)
    result["audit"] = ("metadata+selected-layers" if "layers" in result else "image-metadata") + "+buildkit-pairs"
    result["pairs"] = pairs
    return result


def verify(base, repo, reference, os_name, arch, *, tree=False, check_layers=False,
           buildkit_pairs=False):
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

    def read_blob(key):
        return get(opener, base, prefix + "/blobs/" + key)[0]

    def finish(report, image, cfg):
        if check_layers:
            try:
                report["layers"] = verify_layers(image, cfg, read_blob)
            except GateError as error:
                raise GateError(f"layer check failed at {report['root_digest']} "
                                f"manifest {report['manifest_digest']}: {error}") from error
            report["audit"] = "metadata+selected-layers"
        return report

    if buildkit_pairs and tree:
        raise GateError("choose one of --tree or --buildkit-pairs")
    if not all(platform_token(token) for token in (os_name, arch)):
        raise GateError("invalid target platform")
    root, mime, obj = manifest(reference)
    if buildkit_pairs:
        try:
            return inspect_pairs(root, mime, obj, (os_name, arch), manifest, read_config, read_blob, finish)
        except GateError as error:
            raise GateError(f"BuildKit pair audit at {root}: {error}") from error
    if tree:
        return inspect_tree(root, mime, obj, (os_name, arch), manifest, read_config, finish=finish)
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
    report = {"platform": f"{os_name}/{arch}", "root_digest": root, "manifest_digest": child,
              "config_digest": config_digest}
    return finish(report, obj, cfg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("url", "repo", "reference", "platform"):
        parser.add_argument(arg)
    parser.add_argument("--tree", action="store_true", help="audit all metadata paths, not runtime selection")
    parser.add_argument("--buildkit-pairs", action="store_true",
                        help="check flat OCI image/attestation pairs, without authenticating provenance")
    parser.add_argument("--check-layers", action="store_true",
                        help="check the selected image's small OCI tar/gzip/zstd blobs and ordered DiffIDs")
    args = parser.parse_args()
    try:
        os_name, arch = args.platform.split("/")
        report = verify(args.url, args.repo, args.reference, os_name, arch,
                        tree=args.tree, check_layers=args.check_layers,
                        buildkit_pairs=args.buildkit_pairs)
        print(json.dumps(report, sort_keys=True))
    except (GateError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
