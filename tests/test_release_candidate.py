"""Exercise reproducible packaging at an immutable Git boundary."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from release_tools.candidate import CandidateError, _paths, prepare_candidate

COMPONENT = "custom_components/spectrum_observatory"
PANEL = f"{COMPONENT}/panel.js"


class ReleaseCandidateTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.repo = self.work / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet", "--template=")
        for name, data in {
            "hacs.json": b'{"name":"Spectrum Sentinel","homeassistant":"2026.12.2"}\n',
            "README.md": b"# Synthetic candidate\n",
            f"{COMPONENT}/manifest.json": (
                b'{"domain":"spectrum_observatory","version":"0.14.0",'
                b'"config_flow":true,"requirements":[]}\n'
            ),
            f"{COMPONENT}/__init__.py": b"# synthetic payload\n",
            f"{COMPONENT}/config_flow.py": b"# synthetic flow\n",
            PANEL: b"export const fixture = 42;\n",
            f"{COMPONENT}/brand/icon.png": b"test image placeholder",
            f"{COMPONENT}/translations/en.json": b"{}\n",
        }.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.commit = self.snapshot()

    def git(self, *args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()

    def snapshot(self):
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "Test source")
        return self.git("rev-parse", "HEAD")

    def test_exact_commit_bytes_and_repeatable_candidate(self):
        (self.repo / PANEL).write_bytes(b"uncommitted work\n")
        (self.repo / "do-not-package.txt").write_bytes(b"untracked fixture\n")
        first = self.work / "one"
        second = self.work / "two"
        # Restoring all of os.environ can drop empty Git settings on Windows.
        original_tz = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "UTC0"
            receipt = prepare_candidate(self.repo, self.commit, first, tag="v0.14.0")
            self.git("config", "core.autocrlf", "true")
            os.environ["TZ"] = "PST8PDT"
            self.assertEqual(receipt, prepare_candidate(self.repo, self.commit, second))
        finally:
            if original_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original_tz
        self.assertEqual(receipt["commit"], self.commit)
        self.assertEqual(receipt["tree"], self.git("rev-parse", "HEAD^{tree}"))
        self.assertEqual(receipt["tag"], "v0.14.0")
        archive = receipt["archive"]
        candidate = first / archive["name"]
        self.assertEqual(candidate.read_bytes(), (second / candidate.name).read_bytes())
        self.assertEqual(
            hashlib.sha256(candidate.read_bytes()).hexdigest(), archive["sha256"]
        )
        self.assertEqual(json.loads((first / "candidate.json").read_bytes()), receipt)
        self.assertEqual(
            (first / "SHA256SUMS").read_text(encoding="ascii"),
            f"{archive['sha256']}  {candidate.name}\n",
        )
        root = f"ha-spectrum-sentinel-{self.commit}/"
        with ZipFile(candidate) as package:
            self.assertEqual(
                package.read(root + PANEL), b"export const fixture = 42;\n"
            )
            self.assertNotIn(root + "do-not-package.txt", package.namelist())
            self.assertIsNone(package.testzip())
        self.assertEqual(
            receipt["component"]["panel_sha256"],
            hashlib.sha256(b"export const fixture = 42;\n").hexdigest(),
        )

    def test_requires_literal_commit_and_matching_tag_before_output(self):
        output = self.work / "bad"
        for commit, tag, error in (
            ("HEAD", None, "full commit SHA"),
            (self.commit.upper(), None, "full commit SHA"),
            (self.commit, "v0.14.1", "does not match"),
            (self.commit, "v0.14.0-rc.1", "does not match"),
        ):
            with (
                self.subTest(commit=commit, tag=tag),
                self.assertRaisesRegex(CandidateError, error),
            ):
                prepare_candidate(self.repo, commit, output, tag=tag)
            self.assertFalse(output.exists())

    def test_portable_tree_rejects_directory_aliases_and_reserved_components(self):
        # A native Windows checkout cannot materialize these valid Git names.
        for paths in (
            ("Notes", "notes/item.md"),
            ("Notes/a.md", "notes/b.md"),
            ("notes/AUX.txt",),
            ("LPT1/item.md",),
        ):
            with self.subTest(paths=paths):
                base = self.git("ls-tree", "--full-tree", "-r", "-l", "-z", self.commit)
                extra = "".join(f"100644 blob {'a' * 40} 1\t{path}\0" for path in paths)
                listing = (base.rstrip("\0") + "\0" + extra).encode("ascii")
                with (
                    patch("release_tools.candidate._git", return_value=listing),
                    self.assertRaisesRegex(CandidateError, "unsafe or ambiguous path"),
                ):
                    _paths(self.repo, self.commit)

    def test_refuses_an_archive_that_omits_canonical_files(self):
        (self.repo / ".gitattributes").write_text(
            f"{PANEL} export-ignore\n", encoding="ascii"
        )
        commit = self.snapshot()
        output = self.work / "omitted"
        with self.assertRaisesRegex(CandidateError, "does not match the Git tree"):
            prepare_candidate(self.repo, commit, output)
        self.assertFalse(output.exists())

    def test_refuses_export_substitution_of_canonical_bytes(self):
        (self.repo / "README.md").write_bytes(b"Source $Format:%s$\n")
        (self.repo / ".gitattributes").write_text(
            "README.md export-subst\n", encoding="ascii"
        )
        commit = self.snapshot()
        self.assertEqual(
            len("$Format:%s$"), len(self.git("show", "-s", "--format=%s", commit))
        )
        output = self.work / "substituted"
        with self.assertRaisesRegex(CandidateError, "does not match the Git tree"):
            prepare_candidate(self.repo, commit, output)
        self.assertFalse(output.exists())

    def test_rejects_nested_repository_scope(self):
        nested = self.repo / "nested"
        shutil.copytree(self.repo, nested, ignore=shutil.ignore_patterns(".git"))
        commit = self.snapshot()
        output = self.work / "wrong-root"
        with self.assertRaisesRegex(CandidateError, "repository root"):
            prepare_candidate(nested, commit, output)
        self.assertFalse(output.exists())

    def test_rejects_object_ids_that_are_not_commits(self):
        blob = self.git("rev-parse", f"{self.commit}:README.md")
        output = self.work / "blob"
        with self.assertRaisesRegex(CandidateError, "not a commit"):
            prepare_candidate(self.repo, blob, output)
        self.assertFalse(output.exists())

    def test_does_not_overwrite_an_existing_candidate_directory(self):
        output = self.work / "existing"
        output.mkdir()
        marker = output / "candidate.json"
        marker.write_bytes(b"existing evidence")
        with self.assertRaisesRegex(CandidateError, "already exists"):
            prepare_candidate(self.repo, self.commit, output)
        self.assertEqual(marker.read_bytes(), b"existing evidence")
