"""Exercise package evidence verification without Docker or external downloads."""

import hashlib
import io
import json
import tarfile
import unittest
from unittest.mock import patch

from release_tools.receiver_package import packages, registry_json, verify_archive

REVISION = "1" * 40
LAYERS = ["sha256:" + hashlib.sha256(b"example").hexdigest()]


def archive(*, corrupt=False, duplicate=False, revision=REVISION, user="65534:65534"):

    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:

        def add(name, raw):
            entry = tarfile.TarInfo(name)
            entry.size = len(raw)
            tar.addfile(entry, io.BytesIO(raw))

        def blob(raw):
            digest = hashlib.sha256(raw).hexdigest()
            add("blobs/sha256/" + digest, raw)
            return {"digest": "sha256:" + digest, "size": len(raw)}

        config = blob(
            json.dumps(
                {
                    "architecture": "amd64",
                    "os": "linux",
                    "config": {
                        "User": user,
                        "Labels": {"org.opencontainers.image.revision": revision},
                    },
                    "rootfs": {"diff_ids": LAYERS},
                }
            ).encode()
        )
        layer = blob(b"example")
        if corrupt:
            layer["digest"] = config["digest"]
        manifest = blob(
            json.dumps(
                {"schemaVersion": 2, "config": config, "layers": [layer]}
            ).encode()
        )
        index = json.dumps({"schemaVersion": 2, "manifests": [manifest]}).encode()
        add("index.json", index)
        if duplicate:
            add("index.json", index)
    data.seek(0)
    return data, config["digest"], manifest["digest"]


class ReceiverPackageTests(unittest.TestCase):
    def test_registry_bytes_must_match_requested_digest(self):
        raw = b'{"schemaVersion":2}'
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        with patch(
            "release_tools.receiver_package.subprocess.check_output", return_value=raw
        ):
            self.assertEqual(registry_json("base", digest), {"schemaVersion": 2})
            with self.assertRaises(ValueError):
                registry_json("base", "sha256:" + "f" * 64)

    def test_exact_native_manifest(self):
        data, image, manifest = archive()
        self.assertEqual(
            verify_archive(data, image, "amd64", revision=REVISION, base_layers=LAYERS),
            manifest,
        )

    def test_wrong_platform_identity_duplicate_and_corrupt_layer(self):
        for options, arch, wrong in (
            ({}, "arm64", False),
            ({}, "amd64", True),
            ({"duplicate": True}, "amd64", False),
            ({"revision": "2" * 40}, "amd64", False),
            ({"user": "0:0"}, "amd64", False),
            ({"corrupt": True}, "amd64", False),
        ):
            data, image, _ = archive(**options)
            with (
                self.subTest(options=options, arch=arch, wrong=wrong),
                self.assertRaises(ValueError),
            ):
                verify_archive(
                    data,
                    "sha256:" + "0" * 64 if wrong else image,
                    arch,
                    revision=REVISION,
                    base_layers=LAYERS,
                )

    def test_wrong_base_layer_fails(self):
        data, image, _ = archive()
        with self.assertRaisesRegex(ValueError, "base filesystem"):
            verify_archive(
                data,
                image,
                "amd64",
                revision=REVISION,
                base_layers=["sha256:" + "0" * 64],
            )

    def test_package_identity_and_notices_must_match(self):
        line = "installed\tliba:arm64\tarm64\tsource-a\t1.0\t1.0+b1\n"
        notices = {"liba": "a" * 64}
        rows = packages(line, notices, "arm64")
        self.assertEqual(rows[0]["source_version"], "1.0")
        self.assertEqual(rows[0]["version"], "1.0+b1")
        for text, records in (
            (line, {}),
            (line, {"liba": "bad"}),
            (line * 2, notices),
            (line.replace("arm64", "amd64"), notices),
            ("", {}),
        ):
            with self.assertRaises(ValueError):
                packages(text, records, "arm64")
