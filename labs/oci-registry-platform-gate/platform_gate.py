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


def select_direct(children, os_name, arch):
    """Only decide uniqueness or absence when all direct entries are classifiable."""
    if not isinstance(children, list):
        raise GateError("invalid image index")
    matches = []
    unresolved = set()
    for entry in children:
        descriptor(entry)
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


def verify(base, repo, reference, os_name, arch):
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

    root, mime, obj = manifest(reference)
    if mime in INDEXES:
        entry = select_direct(obj.get("manifests"), os_name, arch)
        child, _, obj = manifest(entry["digest"], entry)
    else:
        child = root
    config = obj.get("config")
    config_digest, config_size = descriptor(config)
    if config.get("mediaType") not in CONFIGS:
        raise GateError("not a supported image config")
    data, _ = get(opener, base, prefix + "/blobs/" + config_digest)
    if digest(data) != config_digest or len(data) != config_size:
        raise GateError("config digest/length mismatch")
    cfg = read_json(data)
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
    args = parser.parse_args()
    try:
        os_name, arch = args.platform.split("/")
        print(json.dumps(verify(args.url, args.repo, args.reference, os_name, arch), sort_keys=True))
    except (GateError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
