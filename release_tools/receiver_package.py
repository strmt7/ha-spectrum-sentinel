"""Verify a local Docker save and record offline receiver package evidence."""

import argparse
import base64
import hashlib
import json
import re
import subprocess
import tarfile
from pathlib import Path

HEX = re.compile("[0-9a-f]{64}")
MAX_JSON = 1024 * 1024


def verify_archive(stream, image, arch, *, revision, base_layers):
    """Follow a single local OCI manifest to its configuration and all layers."""
    with tarfile.open(fileobj=stream, mode="r:") as archive:
        members = {}
        for entry in archive:
            if len(members) >= 512 or entry.name in members:
                raise ValueError("Oversized or ambiguous image archive")
            members[entry.name] = entry

        def read(name, limit, descriptor=None):
            entry = members.get(name)
            if not entry or not entry.isfile() or not 0 < entry.size <= limit:
                raise ValueError("Missing or invalid image member")
            with archive.extractfile(entry) as source:
                if limit == MAX_JSON:
                    raw = source.read()
                    digest = hashlib.sha256(raw)
                else:
                    raw = None
                    digest = hashlib.file_digest(source, "sha256")
            if descriptor and (
                descriptor["size"] != entry.size
                or descriptor["digest"] != "sha256:" + digest.hexdigest()
            ):
                raise ValueError("Archive content mismatch")
            return raw

        def blob(descriptor, *, layer=False):
            algorithm, _, digest = descriptor["digest"].partition(":")
            if algorithm != "sha256" or not HEX.fullmatch(digest):
                raise ValueError("Unexpected content digest")
            return read(
                "blobs/sha256/" + digest,
                512 * MAX_JSON if layer else MAX_JSON,
                descriptor,
            )

        index = json.loads(read("index.json", MAX_JSON))
        [descriptor] = index["manifests"]
        manifest = json.loads(blob(descriptor))
        if (
            index["schemaVersion"] != 2
            or manifest["schemaVersion"] != 2
            or manifest["config"]["digest"] != image
            or not manifest["layers"]
        ):
            raise ValueError("Unexpected manifest or image identity")
        config = json.loads(blob(manifest["config"]))
        if (config["os"], config["architecture"], config["config"]["User"]) != (
            "linux",
            arch,
            "65534:65534",
        ):
            raise ValueError("Wrong target or runtime user")
        labels = config["config"].get("Labels") or {}
        if labels.get("org.opencontainers.image.revision") != revision:
            raise ValueError("Unexpected source revision")
        if (
            not base_layers
            or config["rootfs"]["diff_ids"][: len(base_layers)] != base_layers
        ):
            raise ValueError("Unexpected base filesystem")
        for layer in manifest["layers"]:
            blob(layer, layer=True)
        return descriptor["digest"]


def packages(text, notices, arch):
    """Join the exact installed source and binary versions to license evidence."""
    rows = []
    seen = set()
    for line in text.splitlines():
        status, binary, target, source, source_version, version = line.split("\t")
        name, _, _ = binary.partition(":")
        if (
            status != "installed"
            or target not in (arch, "all")
            or binary not in (name, name + ":" + target)
            or not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name)
            or name in seen
            or not source
            or not source_version
            or not version
            or not HEX.fullmatch(notices.get(name, ""))
        ):
            raise ValueError("Invalid package identity or missing notice")
        seen.add(name)
        rows.append(
            dict(
                binary=binary,
                architecture=target,
                version=version,
                source=source,
                source_version=source_version,
                notice_sha256=notices[name],
            )
        )
    if not rows:
        raise ValueError("Empty inventory")
    return rows


# Retain the distribution copyright files separately from the receiver.
NOTICES = """import base64, json
from pathlib import Path
out={}
total=0
for path in Path('/usr/share/doc').glob('*/copyright'):
    size=path.stat().st_size
    total+=size
    if not size or total>32*1024*1024 or len(out)>=512:
        raise ValueError('Unexpected notice volume')
    out[path.parent.name]=base64.b64encode(path.read_bytes()).decode('ascii')
print(json.dumps(out))
"""


def collect_notices(image, folder):
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--read-only",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory=256m",
            "--cpus=1",
            "--pids-limit=32",
            "--entrypoint",
            "/usr/bin/python3",
            image,
            "-B",
            "-c",
            NOTICES,
        ],
        check=True,
        stdout=subprocess.PIPE,
        timeout=45,
    )
    folder.mkdir()
    notices = {}
    for name, value in json.loads(result.stdout).items():
        raw = base64.b64decode(value, validate=True)
        digest = hashlib.sha256(raw).hexdigest()
        (folder / digest).write_bytes(raw)
        notices[name] = digest
    return notices


def registry_json(base, digest):
    raw = subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", "--raw", base + "@" + digest],
        timeout=45,
    )
    if len(raw) > MAX_JSON or "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Unexpected base descriptor bytes")
    return json.loads(raw)


def provenance(metadata, arch):
    first = Path("deploy/soapy/Dockerfile").read_text().splitlines()[0]
    base, index = first.removeprefix("FROM ").split("@sha256:")
    proof = metadata["buildx.build.provenance"]
    [material] = proof["materials"]
    selected = material["digest"]["sha256"]
    if (
        not HEX.fullmatch(index)
        or not HEX.fullmatch(selected)
        or not material["uri"].startswith("pkg:docker/" + base.replace(":", "@") + "?")
        or "digest=sha256:" + index not in material["uri"]
        or proof["invocation"]["environment"]["platform"] != "linux/" + arch
    ):
        raise ValueError("Unexpected BuildKit base material")
    listing = registry_json(base, "sha256:" + index)
    [native] = [
        m
        for m in listing["manifests"]
        if m["platform"]["os"] == "linux" and m["platform"]["architecture"] == arch
    ]
    manifest = registry_json(base, native["digest"])
    config = manifest["config"]
    raw = base64.b64decode(config["data"], validate=True)
    if "sha256:" + hashlib.sha256(raw).hexdigest() != config["digest"]:
        raise ValueError("Invalid base configuration")
    layers = json.loads(raw)["rootfs"]["diff_ids"]
    if not layers:
        raise ValueError("Missing base filesystem")
    return dict(
        base=base,
        base_index="sha256:" + index,
        base_manifest=native["digest"],
        base_config=config["digest"],
        base_layers=layers,
        buildkit_material="sha256:" + selected,
        builder=proof["buildType"],
        dockerfile_sha256=hashlib.sha256(
            Path("deploy/soapy/Dockerfile").read_bytes()
        ).hexdigest(),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--rollback", required=True)
    args = parser.parse_args()
    folder = args.evidence
    image, system, arch = (folder / "image.txt").read_text().split()
    metadata = json.loads(args.metadata.read_bytes())
    if (
        system != "linux"
        or arch not in ("amd64", "arm64")
        or metadata["containerimage.config.digest"] != image
        or args.rollback == image
        or not re.fullmatch("sha256:[0-9a-f]{64}", args.rollback)
    ):
        raise ValueError("Build and inventory identities disagree")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    proof = provenance(metadata, arch)
    with args.archive.open("rb") as stream:
        manifest = verify_archive(
            stream, image, arch, revision=revision, base_layers=proof["base_layers"]
        )
    notices = collect_notices(image, folder / "copyright")
    rows = packages((folder / "debian-packages.tsv").read_text(), notices, arch)
    report = dict(
        schema=1,
        revision=revision,
        platform="linux/" + arch,
        config=image,
        archive_manifest=manifest,
        rollback_config=args.rollback,
        advisory_review="pending",
        packages=rows,
        **proof,
    )
    (folder / "receiver-bom.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"{arch} verified {manifest} with {len(rows)} installed packages")


if __name__ == "__main__":
    main()
