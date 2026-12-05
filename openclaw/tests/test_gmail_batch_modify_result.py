from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/gmail-batch-modify-result.py"
SPEC = importlib.util.spec_from_file_location("batch_result", SCRIPT)
result = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(result)


class BatchModifyResultTests(unittest.TestCase):
    def test_documented_empty_success(self):
        for output in (b"", b" \t\r\n\v\f", b"{}", b" \t{ \r\n}\t\n",
                       b" " * result.LIMIT, b"{}" + b" " * (result.LIMIT - 2)):
            with self.subTest(output=output):
                self.assertTrue(result.accepted(0, output))
                self.assertTrue(result.accepted(0, output.decode("ascii")))

    def test_errors_and_unknown_results_fail_closed(self):
        for output in (b'null', b'[]', b'{"error":"secret"}', b'{"ok":true}', b'not json', b'\xff', b' ' * (result.LIMIT + 1)):
            self.assertFalse(result.accepted(0, output))
        for code in (1, -1, 124):
            self.assertFalse(result.accepted(code, b""))
            self.assertFalse(result.accepted(code, b"{}"))

    def test_only_utf8_without_bom_is_accepted(self):
        for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be",
                         "utf-32", "utf-32-le", "utf-32-be"):
            for value in ("{}", " \t\r\n"):
                with self.subTest(encoding=encoding, value=value):
                    self.assertFalse(result.accepted(0, value.encode(encoding)))
        for output in (b"\xff", b"\xc0\xa0", b"{}\xff", b"\xe2\x80",
                       "\ufeff{}", "\ufeff", "\u00a0", "\u2003", "\ud800"):
            with self.subTest(output=output):
                self.assertFalse(result.accepted(0, output))

    def test_other_json_and_trailing_data_are_rejected(self):
        for output in ('null', 'true', 'false', '0', '""', '"{}"', '[]', '[{}]',
                       '{"value": {}}', '{}{}', '{} trailing', '{}\0', '\v{}',
                       '{\f}', '{}\f', '[' * 2000 + ']' * 2000):
            with self.subTest(output=output):
                self.assertFalse(result.accepted(0, output))
                self.assertFalse(result.accepted(0, output.encode("utf-8")))
        self.assertFalse(result.accepted(0, " " * (result.LIMIT + 1)))

    def test_cli_never_echoes_input_and_requires_readback(self):
        run = subprocess.run([sys.executable, str(SCRIPT), "--exit-code", "0"], input=b'{"error":"private"}', capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout), {"status": "unconfirmed", "readbackRequired": True})
        self.assertEqual(run.stderr, b"")

    def test_both_prompts_use_captured_output_and_no_retry(self):
        jobs = json.loads((ROOT / "cron/jobs.json").read_text())["jobs"]
        selected = [job for job in jobs if job["id"] in ("gws-julia-morning-triage-0001", "b7119197-b8e5-4f7d-9af2-edd268637cc8")]
        self.assertEqual(len(selected), 2)
        for job in selected:
            prompt = job["payload"]["message"]
            for clause in ("gmail-batch-modify-result.py", "actual terminal exit code", "Never rerun", "read back the exact affected IDs", "not to reads or draft creation"):
                self.assertIn(clause, prompt)


class ResultFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".gmail-result-test-", dir=ROOT.parent)
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.capture = self.directory / "private-captured-result"
        self.capture.write_bytes(b"{}")

    def assert_result(self, run, accepted):
        self.assertEqual(run.returncode, 0 if accepted else 1)
        expected = {"status": "accepted" if accepted else "unconfirmed", "readbackRequired": True}
        self.assertEqual(run.stdout, (json.dumps(expected) + "\n").encode())
        self.assertEqual(run.stderr, b"")

    def run_cli(self, path=None, *, code=0, stdin=b"private stdin must not be echoed"):
        args = [sys.executable, str(SCRIPT), "--exit-code", str(code)]
        if path is not None:
            args.extend(["--result-file", str(path)])
        return subprocess.run(args, input=stdin, capture_output=True, timeout=5, cwd=ROOT.parent)

    def test_file_overrides_stdin_and_preserves_captured_exit_code(self):
        self.assert_result(self.run_cli(self.capture), True)
        for code in (1, -1, 124):
            with self.subTest(code=code):
                self.assert_result(self.run_cli(self.capture, code=code), False)
        self.capture.write_bytes(b"private failure")
        self.assert_result(self.run_cli(self.capture, stdin=b"{}"), False)

    def test_file_mode_never_reads_stdin(self):
        with subprocess.Popen([sys.executable, str(SCRIPT), "--exit-code", "0",
                               "--result-file", str(self.capture)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                # Leave the pipe open and empty: a stdin read would block.
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                self.fail("file mode attempted to read stdin")
            stdout, stderr = child.communicate()
            self.assert_result(subprocess.CompletedProcess(child.args, child.returncode, stdout, stderr), True)

    def test_file_and_stdin_share_strict_data_rules(self):
        for data, accepted in ((b"", True), (b" \t\v\f\r\n", True),
                               (b"{}", True), (b" " * result.LIMIT, True),
                               (b" " * (result.LIMIT + 1), False),
                               (b"{}" + b" " * result.LIMIT, False),
                               (b"\xff", False), (b"\xef\xbb\xbf{}", False),
                               ("{}".encode("utf-16-le"), False),
                               ("{}".encode("utf-32-be"), False),
                               (b"null", False), (b"{} private trailing data", False)):
            with self.subTest(length=len(data), prefix=data[:20]):
                self.capture.write_bytes(data)
                self.assert_result(self.run_cli(self.capture, stdin=b"{}"), accepted)
                self.assert_result(self.run_cli(stdin=data), accepted)

    def test_missing_symlinks_directories_and_fifo_fail_without_blocking(self):
        missing = self.directory / "private-missing"
        link = self.directory / "private-symlink"
        link.symlink_to(self.capture)
        dangling = self.directory / "private-dangling"
        dangling.symlink_to(missing)
        fifo = self.directory / "private-fifo"
        os.mkfifo(fifo)
        for path in (missing, link, dangling, self.directory, fifo):
            with self.subTest(kind=path.name):
                self.assert_result(self.run_cli(path, stdin=b"{}"), False)

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 files")
    def test_unreadable_file_fails_closed(self):
        self.capture.chmod(0)
        try:
            self.assert_result(self.run_cli(self.capture, stdin=b"{}"), False)
        finally:
            self.capture.chmod(0o600)

    def test_reads_at_most_limit_plus_one_bytes(self):
        self.capture.write_bytes(b" " * (result.LIMIT * 4))
        with patch.object(result.os, "read", wraps=os.read) as read:
            self.assertEqual(len(result.read_result_file(self.capture)), result.LIMIT + 1)
        self.assertEqual(sum(call.args[1] for call in read.call_args_list), result.LIMIT + 1)
        stream = io.BytesIO(b" " * (result.LIMIT * 4))
        with patch.object(result.sys, "stdin") as stdin, \
             patch.object(sys, "argv", [str(SCRIPT), "--exit-code", "0"]), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            stdin.buffer = stream
            self.assertEqual(result.main(), 1)
        self.assertEqual(stream.tell(), result.LIMIT + 1)

    def test_short_file_reads_do_not_hide_trailing_data(self):
        self.capture.write_bytes(b"{} private trailing data")
        real_read = os.read
        with patch.object(result.os, "read", side_effect=lambda fd, size: real_read(fd, min(2, size))):
            self.assertFalse(result.accepted(0, result.read_result_file(self.capture)))

    def test_symlink_swap_at_open_is_refused(self):
        real_open = os.open
        target = self.directory / "replacement"
        target.write_bytes(b"{}")

        def swap_then_open(path, flags):
            self.capture.unlink()
            self.capture.symlink_to(target)
            return real_open(path, flags)

        with patch.object(result.os, "open", side_effect=swap_then_open):
            with self.assertRaises(OSError):
                result.read_result_file(self.capture)

    def test_other_nonregular_descriptors_are_rejected_and_closed(self):
        real_fstat = os.fstat
        for mode in (stat.S_IFCHR, stat.S_IFBLK, stat.S_IFSOCK):
            with self.subTest(mode=mode):
                descriptor = []

                def nonregular(fd):
                    descriptor.append(fd)
                    values = list(real_fstat(fd))
                    values[0] = mode
                    return os.stat_result(values)

                with patch.object(result.os, "fstat", side_effect=nonregular):
                    with self.assertRaises(ValueError):
                        result.read_result_file(self.capture)
                with self.assertRaises(OSError):
                    real_fstat(descriptor[0])

    def test_io_failures_never_leak_details(self):
        for operation in ("open", "fstat", "read"):
            with self.subTest(operation=operation), \
                 patch.object(result.os, operation, side_effect=OSError("private path and exception")), \
                 patch.object(sys, "argv", [str(SCRIPT), "--exit-code", "0", "--result-file", str(self.capture)]), \
                 redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(result.main(), 1)
                self.assertEqual(stdout.getvalue(), '{"status": "unconfirmed", "readbackRequired": true}\n')
                self.assertEqual(stderr.getvalue(), "")
