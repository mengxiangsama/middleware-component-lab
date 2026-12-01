import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile
from typing import NamedTuple


MAIN_CLASS = "io.github.middlewarelab.jib.OrderStatus"
GSON = "app/libs/gson-2.13.2.jar"
CLASS_DIR = "app/classes/"


class ImageBuild(NamedTuple):
    digest: str
    layers: tuple[str, ...]
    classes: str
    dependencies: str


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def read_blob(archive, descriptor):
    digest = descriptor["digest"]
    content = archive.extractfile("blobs/" + digest.replace(":", "/", 1)).read()
    require(len(content) == descriptor["size"], f"Wrong OCI blob size: {digest}")
    require("sha256:" + hashlib.sha256(content).hexdigest() == digest, f"Wrong OCI blob digest: {digest}")
    return content


def run_payload(archive, classes, dependencies, status):
    # Extract just the app files needed for host Java, without starting a container.
    with tempfile.TemporaryDirectory(prefix="jib-payload-") as payload_dir:
        payload = Path(payload_dir)
        with tarfile.open(fileobj=io.BytesIO(read_blob(archive, classes)), mode="r:gz") as layer:
            for member in layer:
                name = member.name.lstrip("/")
                if member.isfile() and name.startswith(CLASS_DIR) and name.endswith(".class"):
                    require(".." not in PurePosixPath(name).parts, f"Invalid class path: {name}")
                    file = payload / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(layer.extractfile(member).read())

        jar = payload / "gson.jar"
        with tarfile.open(fileobj=io.BytesIO(read_blob(archive, dependencies)), mode="r:gz") as layer:
            member = next((item for item in layer if item.isfile() and item.name.lstrip("/") == GSON), None)
            require(member is not None, f"Missing dependency in OCI layer: {GSON}")
            jar.write_bytes(layer.extractfile(member).read())

        java_home = os.environ.get("JAVA_HOME")
        java = Path(java_home) / "bin/java" if java_home else "java"
        app = subprocess.check_output(
            [java, "-cp", os.pathsep.join((str(payload / CLASS_DIR), str(jar))), MAIN_CLASS],
            text=True,
            timeout=20,
        )
        require(json.loads(app) == {"orderId": "A-1001", "status": status}, f"Unexpected app output: {app}")
        print(f"Host Java ran the image app payload: {app.strip()}", flush=True)


def inspect_image(target, status):
    digest = (target / "jib-image.digest").read_text(encoding="utf-8").strip()
    with tarfile.open(target / "jib-image.tar", mode="r:") as archive:
        [descriptor] = json.load(archive.extractfile("index.json"))["manifests"]
        require(digest == descriptor["digest"], "Jib image digest did not match the OCI index")
        manifest = json.loads(read_blob(archive, descriptor))
        config = json.loads(read_blob(archive, manifest["config"]))
        require((config["os"], config["architecture"]) == ("linux", "arm64"), "Unexpected target platform")
        layers = manifest["layers"]
        history = [entry for entry in config["history"] if not entry.get("empty_layer", False)]
        require(len(history) == len(layers), "OCI history did not align with the image layers")
        app_layers = {
            entry["comment"]: layer for entry, layer in zip(history, layers) if entry.get("author") == "Jib"
        }
        classes = app_layers["classes"]
        dependencies = app_layers["dependencies"]
        run_payload(archive, classes, dependencies, status)
        return ImageBuild(digest, tuple(layer["digest"] for layer in layers), classes["digest"], dependencies["digest"])


def build(wrapper, project, caches, status, *, offline=False):
    command = [str(wrapper), "-B", "-ntp"]
    if offline:
        command.append("-o")
    command.extend((
        "-f", str(project / "pom.xml"),
        "-Djib.console=plain", f"-Djib.baseImageCache={caches / 'base'}",
        f"-Djib.applicationCache={caches / 'application'}", "clean", "compile", "jib:buildTar",
    ))
    build_result = subprocess.run(command, cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=420)
    if build_result.returncode:
        print(build_result.stdout, end="")
        build_result.check_returncode()
    return inspect_image(project / "target", status)


def main():
    lab = Path(__file__).resolve().parent
    wrapper = lab.parents[1] / "mvnw"
    with tempfile.TemporaryDirectory(prefix="jib-layer-lab-") as directory:
        work = Path(directory)
        project = work / "project"
        shutil.copytree(lab / "src", project / "src")
        shutil.copy2(lab / "pom.xml", project / "pom.xml")

        first = build(wrapper, project, work / "cache", "ready")
        repeat = build(wrapper, project, work / "cache", "ready", offline=True)
        require(first == repeat, "Identical inputs yielded different image or layer digests")
        print(f"Identical OCI image digest: {first.digest}", flush=True)

        source = project / "src/main/java/io/github/middlewarelab/jib/OrderStatus.java"
        text = source.read_text(encoding="utf-8")
        require(text.count('"ready"') == 1, "Could not locate the single fixture to change")
        source.write_text(text.replace('"ready"', '"shipped"'), encoding="utf-8")
        changed = build(wrapper, project, work / "cache", "shipped", offline=True)
        require(changed.digest != first.digest and changed.classes != first.classes,
                "Editing the Java class did not change the image and classes digests")
        require(changed.dependencies == first.dependencies, "A source edit changed the dependency layer")
        expected = tuple(changed.classes if layer == first.classes else layer for layer in first.layers)
        require(changed.layers == expected, "A source edit changed layers outside the classes layer")
        print(f"Changed OCI image digest:   {changed.digest}")
        print(f"Classes layer: {first.classes} -> {changed.classes}")
        print(f"Unchanged dependency layer: {first.dependencies}")


if __name__ == "__main__":
    main()
