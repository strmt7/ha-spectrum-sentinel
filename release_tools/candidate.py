"""Build a bounded, auditable source ZIP from an exact Git commit."""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
from pathlib import Path
from zipfile import BadZipFile, ZipFile

DOMAIN = "spectrum_observatory"
COMPONENT = f"custom_components/{DOMAIN}"
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\Z")
PORTABLE_PATH = re.compile(r"[A-Za-z0-9_.@/+-]{1,240}\Z")
RESERVED_COMPONENT = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])\Z", re.I)
MAX_FILES = 512
MAX_FILE = 4 * 1024 * 1024
MAX_SOURCE = 16 * 1024 * 1024
REQUIRED = {
    "README.md",
    "hacs.json",
    *(
        f"{COMPONENT}/{name}"
        for name in (
            "__init__.py",
            "config_flow.py",
            "manifest.json",
            "panel.js",
            "brand/icon.png",
            "translations/en.json",
        )
    ),
}


class CandidateError(ValueError):
    """The requested source cannot be packaged as a candidate."""


def _git(repo, *args):
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            timeout=20,
            # ZIP's DOS timestamps must not inherit the caller's local timezone.
            env={**os.environ, "TZ": "UTC0"},
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise CandidateError(
            f"Git could not verify or archive the commit ({args[0]})"
        ) from error


def _paths(repo, commit):
    listing = _git(repo, "ls-tree", "--full-tree", "-r", "-l", "-z", commit)
    entries = listing.rstrip(b"\0").split(b"\0") if listing else []
    if not 1 <= len(entries) <= MAX_FILES:
        raise CandidateError("Git tree has an unsupported file count")
    paths = {}
    namespace: dict[str, tuple[str, bool]] = {}
    total = 0
    for row in entries:
        attrs, sep, raw_path = row.partition(b"\t")
        if not sep or not raw_path.isascii():
            raise CandidateError("Git tree has a nonportable path")
        path = raw_path.decode("ascii")
        mode, kind, blob, raw_size = attrs.decode("ascii").split()
        parts = path.split("/")
        if not PORTABLE_PATH.fullmatch(path) or any(
            part in ("", ".", "..")
            or part.endswith(".")
            or RESERVED_COMPONENT.fullmatch(part.partition(".")[0])
            for part in parts
        ):
            raise CandidateError("Git tree has an unsafe or ambiguous path")
        for end in range(1, len(parts) + 1):
            prefix = "/".join(parts[:end])
            item = (prefix, end == len(parts))
            prior = namespace.setdefault(prefix.casefold(), item)
            if prior != item or (item[1] and path in paths):
                raise CandidateError("Git tree has an unsafe or ambiguous path")
        if (
            mode not in ("100644", "100755")
            or kind != "blob"
            or not raw_size.isdecimal()
            or not COMMIT.fullmatch(blob)
        ):
            raise CandidateError("Git tree contains a nonregular file")
        size = int(raw_size)
        total += size
        if size > MAX_FILE or total > MAX_SOURCE:
            raise CandidateError("Git tree exceeds the source size budget")
        paths[path] = (blob, size)
    if not REQUIRED <= paths.keys():
        raise CandidateError("Git tree is missing required integration files")
    return paths


def _archive_files(archive, prefix, paths):
    if len(archive) > MAX_SOURCE + 1024 * 1024:
        raise CandidateError("Git archive exceeds the package size budget")
    try:
        with ZipFile(io.BytesIO(archive)) as z:
            files = {}
            for member in z.infolist():
                if member.is_dir():
                    continue
                path = member.filename.removeprefix(prefix)
                if (
                    not member.filename.startswith(prefix)
                    or path not in paths
                    or path in files
                ):
                    raise CandidateError("Git archive does not match the Git tree")
                blob, size = paths[path]
                if member.file_size != size:
                    raise CandidateError("Git archive does not match the Git tree")
                contents = z.read(member)
                # The Git object format uses SHA-1; the distributed ZIP uses SHA-256.
                id_hash = hashlib.sha1(
                    f"blob {size}\0".encode("ascii"), usedforsecurity=False
                )
                id_hash.update(contents)
                if id_hash.hexdigest() != blob:
                    raise CandidateError("Git archive does not match the Git tree")
                files[path] = contents
    except BadZipFile as error:
        raise CandidateError("Git did not produce a valid ZIP") from error
    if paths.keys() != files.keys():
        raise CandidateError("Git archive does not match the Git tree")
    return files


def _metadata(files, tag):
    def unique_object(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise CandidateError("Duplicate field in release metadata")
        return obj

    try:
        integration = json.loads(
            files[f"{COMPONENT}/manifest.json"], object_pairs_hook=unique_object
        )
        marketplace = json.loads(files["hacs.json"], object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise CandidateError("Invalid release metadata") from error
    if not isinstance(integration, dict) or not isinstance(marketplace, dict):
        raise CandidateError("Expected object manifests")
    version = integration.get("version")
    minimum = marketplace.get("homeassistant")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise CandidateError("The integration must declare a stable X.Y.Z version")
    if tag is not None and tag != f"v{version}":
        raise CandidateError("The release tag does not match the component version")
    if (
        integration.get("domain") != DOMAIN
        or integration.get("config_flow") is not True
        or integration.get("requirements") != []
        or not isinstance(minimum, str)
        or not VERSION.fullmatch(minimum)
        or marketplace.get("content_in_root", False) is not False
        or marketplace.get("zip_release", False) is not False
        or "filename" in marketplace
    ):
        raise CandidateError(
            "Manifests do not describe a self-contained source-archive installation"
        )
    return version, minimum


def prepare_candidate(repo: Path, commit: str, output: Path, *, tag: str | None = None):
    """Write a ZIP and its integrity receipt into a new directory, without network or tags."""
    if not COMMIT.fullmatch(commit):
        raise CandidateError("Supply the literal lowercase full commit SHA")
    if _git(repo, "rev-parse", "--show-prefix").strip():
        raise CandidateError("The source must be the repository root")
    if _git(repo, "cat-file", "-t", commit) != b"commit\n":
        raise CandidateError("The SHA is not a commit")
    paths = _paths(repo, commit)
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}").decode("ascii").strip()
    if not COMMIT.fullmatch(tree):
        raise CandidateError("Git did not resolve a canonical tree")
    prefix = f"ha-spectrum-sentinel-{commit}/"
    # Export canonical line endings regardless of Git's per-user checkout settings.
    archive = _git(
        repo,
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.eol=lf",
        "archive",
        "--format=zip",
        "-0",
        f"--prefix={prefix}",
        commit,
    )
    files = _archive_files(archive, prefix, paths)
    version, minimum = _metadata(files, tag)
    name = f"spectrum-sentinel-{version}-source.zip"
    checksum = hashlib.sha256(archive).hexdigest()
    receipt = {
        "schema": 1,
        "commit": commit,
        "tree": tree,
        "tag": f"v{version}",
        "minimum_home_assistant": minimum,
        "archive": {
            "name": name,
            "sha256": checksum,
            "bytes": len(archive),
            "files": len(files),
        },
        "component": {
            "domain": DOMAIN,
            "version": version,
            "files": sum(path.startswith(f"{COMPONENT}/") for path in files),
            "panel_sha256": hashlib.sha256(files[f"{COMPONENT}/panel.js"]).hexdigest(),
        },
    }
    try:
        output.mkdir()
    except FileExistsError as error:
        raise CandidateError("The output directory already exists") from error
    for filename, data in (
        (name, archive),
        ("SHA256SUMS", f"{checksum}  {name}\n".encode("ascii")),
        (
            "candidate.json",
            (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        ),
    ):
        with (output / filename).open("xb") as deliverable:
            deliverable.write(data)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tag", help="Require this exact stable release tag")
    args = parser.parse_args()
    try:
        receipt = prepare_candidate(args.repo, args.commit, args.output, tag=args.tag)
    except (OSError, CandidateError) as error:
        parser.exit(1, f"Candidate not prepared: {error}\n")
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
