#!/usr/bin/env python3
"""Focused offline tests for short-lived OpenClaw Nest camera images."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = REPO_ROOT / "openclaw" / "bin" / "nest-camera-image"
SKILL = REPO_ROOT / "openclaw" / "skills" / "nest-camera" / "SKILL.md"
THERMOSTAT_SKILL = (
    REPO_ROOT / "openclaw" / "skills" / "nest-thermostat" / "SKILL.md"
)
JPEG = bytes.fromhex(
    "ffd8"
    "ffe000104a46494600010100000100010000"
    "ffc0000b080001000101011100"
    "ffda0008010100003f00"
    "00"
    "ffd9"
)
MP4 = (
    b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    b"\x00\x00\x00\x0cmdatdata"
    b"\x00\x00\x00\x0cmoovmeta"
)


def load_helper():
    loader = importlib.machinery.SourceFileLoader(
        "nest_camera_image_for_test", str(HELPER)
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class NestCameraImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.helper = load_helper()

    def make_fake_nest(
        self,
        root: Path,
        *,
        payload: bytes = JPEG,
        output_mode: int = 0o600,
        stale: bool = False,
        oversized: bool = False,
    ) -> Path:
        fake = root / "fake-nest"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            f"payload = bytes.fromhex({payload.hex()!r})\n"
            f"oversized = {oversized!r}\n"
            "pathlib.Path(__file__).with_suffix('.log').write_text("
            "json.dumps(sys.argv[1:]), encoding='utf-8')\n"
            "destination = pathlib.Path(sys.argv[-1])\n"
            "if oversized:\n"
            "    payload += b'x' * (16 * 1024 * 1024 + 1)\n"
            "destination.write_bytes(payload)\n"
            f"destination.chmod({output_mode:#o})\n"
            f"if {stale!r}:\n"
            "    os.utime(destination, (1, 1))\n",
            encoding="utf-8",
        )
        fake.chmod(0o700)
        return fake

    def test_projector_handoff_retires_one_protected_kitchen_still(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir, mock.patch.dict(os.environ, {"HOME": tempdir}):
            root = Path(tempdir)
            binary = root / ".openclaw/bin/nest-agent"
            binary.parent.mkdir(parents=True, mode=0o700)
            self.make_fake_nest(root).rename(binary)
            with mock.patch.object(self.helper, "_routed_nest_binary", return_value=binary), \
                    mock.patch.object(self.helper, "spawn_cleanup_reaper") as reaper, \
                    mock.patch.object(self.helper, "cleanup_image", wraps=self.helper.cleanup_image) as cleanup:
                self.assertEqual(self.helper.capture_projector_frame(), JPEG)
            reaper.assert_called_once()
            token, directory = reaper.call_args.args
            cleanup.assert_called_once_with(token)
            self.assertEqual(json.loads(binary.with_suffix(".log").read_text()),
                             ["camera", "snap-config", "Kitchen", str(directory / (token + ".jpg"))])
            self.assertEqual(list(directory.iterdir()), [])

    def test_projector_rejects_conventional_routing_before_capture(self) -> None:
        with mock.patch.object(self.helper, "_nest_binary", return_value=Path("/bin/nest")), \
                mock.patch.object(self.helper, "_capture_still") as capture:
            with self.assertRaises(self.helper.PublicError):
                self.helper.capture_projector_frame()
            capture.assert_not_called()

    def test_interrupted_still_is_removed_before_reaper_is_armed(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            media = root / "media"
            reaper = mock.Mock(side_effect=KeyboardInterrupt)
            with self.assertRaises(KeyboardInterrupt):
                self.helper.capture_image("Kitchen", media_directory=media,
                                          nest_binary=self.make_fake_nest(root), reaper=reaper)
            reaper.assert_called_once()
            self.assertEqual(list(media.iterdir()), [])

    def test_projector_withholds_frame_when_cleanup_fails(self) -> None:
        binary = Path.home() / ".openclaw/bin/nest-agent"
        receipt = {"cleanupToken": "a" * 48}
        with mock.patch.object(self.helper, "_nest_binary", return_value=binary), \
                mock.patch.object(self.helper, "_capture_still", return_value=(receipt, JPEG)) as capture, \
                mock.patch.object(self.helper, "cleanup_image", side_effect=self.helper.PublicError) as cleanup:
            with self.assertRaises(self.helper.PublicError):
                self.helper.capture_projector_frame()
            capture.assert_called_once_with("Kitchen", None, binary, self.helper.spawn_cleanup_reaper)
            cleanup.assert_called_once_with(receipt["cleanupToken"])

    def test_projector_checks_that_cleanup_really_removed_the_file(self) -> None:
        binary = Path.home() / ".openclaw/bin/nest-agent"
        with tempfile.TemporaryDirectory() as tempdir:
            image = Path(tempdir) / "test.jpg"
            image.write_bytes(JPEG)
            receipt = {"cleanupToken": "a" * 48, "mediaPath": str(image)}
            with mock.patch.object(self.helper, "_nest_binary", return_value=binary), \
                    mock.patch.object(self.helper, "_capture_still", return_value=(receipt, JPEG)), \
                    mock.patch.object(self.helper, "cleanup_image"):
                with self.assertRaises(self.helper.PublicError):
                    self.helper.capture_projector_frame()

    def test_capture_uses_exact_alias_and_returns_only_safe_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root)
            media = root / "media"
            reaper_calls: list[tuple[str, Path]] = []

            for alias in ("Kitchen", "Living Room", "Living Room Wired"):
                with self.subTest(alias=alias):
                    result = self.helper.capture_image(
                        alias,
                        media_directory=media,
                        nest_binary=fake,
                        reaper=lambda token, path: reaper_calls.append(
                            (token, path)
                        ),
                    )
                    self.assertEqual(
                        set(result), {"alias", "mediaPath", "cleanupToken"}
                    )
                    self.assertEqual(result["alias"], alias)
                    token = result["cleanupToken"]
                    self.assertRegex(token, r"^[0-9a-f]{48}$")
                    image = Path(result["mediaPath"])
                    self.assertEqual(image, media / f"{token}.jpg")
                    self.assertEqual(image.read_bytes(), JPEG)
                    self.assertEqual(stat.S_IMODE(image.stat().st_mode), 0o600)
                    self.assertEqual(
                        stat.S_IMODE(media.stat().st_mode), 0o700
                    )
                    argv = json.loads(fake.with_suffix(".log").read_text())
                    self.assertEqual(
                        argv,
                        ["camera", "snap-config", alias, str(image)],
                    )
                    self.assertEqual(reaper_calls[-1], (token, media))
                    self.helper.cleanup_image(token, media_directory=media)
                    self.assertFalse(image.exists())

    def test_unknown_or_noncanonical_alias_never_invokes_nest(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root)
            for alias in ("kitchen", "Cabin Kitchen", "Laundry", ""):
                with self.subTest(alias=alias):
                    with self.assertRaisesRegex(
                        self.helper.PublicError, "^Unknown camera alias$"
                    ):
                        self.helper.capture_image(
                            alias,
                            media_directory=root / "media",
                            nest_binary=fake,
                            reaper=lambda _token, _path: None,
                        )
            self.assertFalse(fake.with_suffix(".log").exists())

    def test_video_capture_is_bounded_private_and_returns_safe_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root, payload=MP4)
            media = root / "media"
            reaper_calls = []

            result = self.helper.capture_video(
                "Kitchen",
                5,
                media_directory=media,
                nest_binary=fake,
                reaper=lambda token, path: reaper_calls.append((token, path)),
            )

            self.assertEqual(
                set(result),
                {"alias", "durationSeconds", "mediaPath", "cleanupToken"},
            )
            self.assertEqual(result["durationSeconds"], 5)
            token = result["cleanupToken"]
            video = Path(result["mediaPath"])
            self.assertEqual(video, media / f"{token}.mp4")
            self.assertEqual(video.read_bytes(), MP4)
            self.assertEqual(stat.S_IMODE(video.stat().st_mode), 0o600)
            argv = json.loads(fake.with_suffix(".log").read_text())
            self.assertEqual(
                argv,
                ["camera", "clip-config", "Kitchen", "5", str(video)],
            )
            self.assertEqual(reaper_calls, [(token, media)])
            self.helper.cleanup_image(token, media_directory=media)
            self.assertFalse(video.exists())

    def test_video_duration_is_strictly_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root, payload=MP4)
            for duration in (0, 31, True, 5.0, "5"):
                with self.subTest(duration=duration):
                    with self.assertRaisesRegex(
                        self.helper.PublicError,
                        "^Invalid camera video duration$",
                    ):
                        self.helper.capture_video(
                            "Kitchen",
                            duration,
                            media_directory=root / "media",
                            nest_binary=fake,
                            reaper=lambda _token, _path: None,
                        )

    def test_media_directory_must_be_real_owner_only_and_mode_0700(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root)
            permissive = root / "permissive"
            permissive.mkdir(mode=0o755)
            permissive.chmod(0o755)
            real = root / "real"
            real.mkdir(mode=0o700)
            link = root / "linked"
            link.symlink_to(real, target_is_directory=True)
            real_parent = root / "real-parent"
            real_parent.mkdir(mode=0o700)
            linked_parent = root / "linked-parent"
            linked_parent.symlink_to(real_parent, target_is_directory=True)

            for media in (permissive, link, linked_parent / "media"):
                with self.subTest(media=media):
                    with self.assertRaisesRegex(
                        self.helper.PublicError,
                        "^Camera image directory is unavailable$",
                    ):
                        self.helper.capture_image(
                            "Kitchen",
                            media_directory=media,
                            nest_binary=fake,
                            reaper=lambda _token, _path: None,
                        )

    def test_invalid_capture_is_deleted_and_error_is_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir)
            fake = self.make_fake_nest(root, payload=b"private-device-id")
            media = root / "media"
            with self.assertRaisesRegex(
                self.helper.PublicError, "^Captured camera image is invalid$"
            ) as context:
                self.helper.capture_image(
                    "Kitchen",
                    media_directory=media,
                    nest_binary=fake,
                    reaper=lambda _token, _path: None,
                )
            self.assertNotIn("private-device-id", str(context.exception))
            self.assertEqual(list(media.iterdir()), [])

    def test_capture_rejects_stale_permissive_and_oversized_files(self) -> None:
        scenarios = (
            {"stale": True},
            {"output_mode": 0o644},
            {"oversized": True},
        )
        for options in scenarios:
            with self.subTest(options=options):
                with tempfile.TemporaryDirectory() as tempdir:
                    root = Path(tempdir)
                    fake = self.make_fake_nest(root, **options)
                    media = root / "media"
                    with self.assertRaisesRegex(
                        self.helper.PublicError,
                        "^Captured camera image is invalid$",
                    ):
                        self.helper.capture_image(
                            "Kitchen",
                            media_directory=media,
                            nest_binary=fake,
                            reaper=lambda _token, _path: None,
                        )
                    self.assertEqual(list(media.iterdir()), [])

    def test_cleanup_accepts_only_opaque_tokens_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            media = Path(tempdir) / "media"
            media.mkdir(mode=0o700)
            token = "a" * 48
            image = media / f"{token}.jpg"
            image.write_bytes(JPEG)
            image.chmod(0o600)
            protected = Path(tempdir) / "protected.jpg"
            protected.write_bytes(b"keep")

            for invalid in ("../protected", str(protected), token + ".jpg", "A" * 48):
                with self.subTest(invalid=invalid):
                    with self.assertRaisesRegex(
                        self.helper.PublicError,
                        "^Invalid camera image cleanup token$",
                    ):
                        self.helper.cleanup_image(
                            invalid, media_directory=media
                        )
            self.assertEqual(protected.read_bytes(), b"keep")
            self.helper.cleanup_image(token, media_directory=media)
            self.helper.cleanup_image(token, media_directory=media)
            self.assertFalse(image.exists())

    def test_sweep_removes_only_old_owned_filename_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            media = Path(tempdir) / "media"
            media.mkdir(mode=0o700)
            now = time.time()
            old_image = media / (("b" * 48) + ".jpg")
            old_temp = media / ("." + ("c" * 48) + ".jpg.partial.tmp")
            fresh_image = media / (("d" * 48) + ".jpg")
            old_video = media / (("e" * 48) + ".mp4")
            unrelated = media / "notes.txt"
            for path in (old_image, old_temp, fresh_image, old_video, unrelated):
                path.write_bytes(b"data")
                path.chmod(0o600)
            os.utime(old_image, (now - 1000, now - 1000))
            os.utime(old_temp, (now - 1000, now - 1000))
            os.utime(old_video, (now - 1000, now - 1000))

            removed = self.helper.sweep_images(
                media_directory=media, now=now, ttl_seconds=900
            )

            self.assertEqual(removed, 3)
            self.assertFalse(old_image.exists())
            self.assertFalse(old_temp.exists())
            self.assertFalse(old_video.exists())
            self.assertTrue(fresh_image.exists())
            self.assertTrue(unrelated.exists())

    def test_reaper_is_detached_sanitized_and_uses_fixed_default_ttl(self) -> None:
        calls = []

        def fake_popen(argv, **kwargs):
            calls.append((argv, kwargs))
            return object()

        token = "e" * 48
        media = self.helper._media_directory()
        self.helper.spawn_cleanup_reaper(
            token, media, popen_factory=fake_popen
        )

        self.assertEqual(len(calls), 1)
        argv, kwargs = calls[0]
        self.assertEqual(argv[0:3], ["/bin/sh", "-c", argv[2]])
        self.assertIn(str(self.helper.DEFAULT_TTL_SECONDS), argv)
        self.assertIn("cleanup", argv[2])
        self.assertIn(token, argv)
        self.assertTrue(kwargs["start_new_session"])
        self.assertTrue(kwargs["close_fds"])
        self.assertEqual(kwargs["cwd"], "/")
        self.assertEqual(
            set(kwargs["env"]),
            {"HOME", "PATH"},
        )

    def test_cli_capture_json_has_exact_contract(self) -> None:
        result = {
            "alias": "Kitchen",
            "mediaPath": "/safe/image.jpg",
            "cleanupToken": "f" * 48,
        }
        stdout = io.StringIO()
        with mock.patch.object(self.helper, "capture_image", return_value=result):
            with mock.patch("sys.stdout", stdout):
                status = self.helper.main(["capture", "Kitchen"])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(stdout.getvalue()), result)
        self.assertEqual(
            set(json.loads(stdout.getvalue())),
            {"alias", "mediaPath", "cleanupToken"},
        )

    def test_skill_requires_private_source_routed_delivery_and_cleanup(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        for required in (
            "one-to-one conversation",
            "Refuse group",
            "explicit channel and target fields",
            'message(action="send"',
            "nest-camera-image cleanup '<cleanupToken>'",
            "Treat cleanup as a `finally` step",
            "return only `NO_REPLY`",
            "monitoring frames are deliberately not",
            "retained and offer a fresh snapshot or live clip",
            "nest-camera-image capture-video '<exact alias>' '<seconds>'",
            "whole-second durations from 1 through 30",
            "historical Nest Aware recordings",
        ):
            with self.subTest(required=required):
                self.assertIn(required, text)
        self.assertIn(
            "allowed-tools: Bash(nest-camera-image:*), message", text
        )

    def test_camera_requests_have_one_unambiguous_skill_owner(self) -> None:
        camera_text = SKILL.read_text(encoding="utf-8")
        thermostat_text = THERMOSTAT_SKILL.read_text(encoding="utf-8")
        for alias in ("`Kitchen`", "`Living Room`", "`Living Room Wired`"):
            self.assertIn(alias, camera_text)
        thermostat_description = thermostat_text.split("---", 2)[1]
        self.assertNotIn("camera", thermostat_description.casefold())


if __name__ == "__main__":
    unittest.main()
