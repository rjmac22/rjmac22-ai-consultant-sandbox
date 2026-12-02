import os
from pathlib import Path
import tempfile
import unittest
from scoped_credential import CREDENTIAL_NAME, CredentialUnavailable, load_scoped_credential


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.file = self.directory / CREDENTIAL_NAME
        self.secret = 'a' * 64
        self.file.write_text(self.secret)
        self.file.chmod(0o400)

    def read(self):
        return load_scoped_credential(str(self.directory))

    def rejected(self):
        with self.assertRaisesRegex(CredentialUnavailable, '^scoped provider credential unavailable$'):
            self.read()

    def test_exact_credential(self):
        self.assertEqual(self.read(), self.secret)

    def test_missing_no_environment_fallback(self):
        self.file.unlink()
        from unittest.mock import patch
        with patch.dict(os.environ, {'TASK_SECRET': self.secret}):
            self.rejected()

    def test_public_file_rejected(self):
        self.file.chmod(0o444)
        self.rejected()

    def test_group_writable_directory_rejected(self):
        self.directory.chmod(0o770)
        self.rejected()

    def test_symlink_file_rejected(self):
        target = self.directory / 'other'
        self.file.rename(target)
        self.file.symlink_to(target)
        self.rejected()

    def test_symlink_directory_rejected(self):
        link = self.directory / 'link'
        link.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(CredentialUnavailable):
            load_scoped_credential(str(link))

    def test_hardlink_rejected(self):
        os.link(self.file, self.directory / 'other')
        self.rejected()

    def test_fifo_rejected_without_blocking(self):
        self.file.unlink()
        os.mkfifo(self.file, 0o400)
        self.rejected()

    def test_invalid_format_and_length(self):
        self.file.chmod(0o600)
        for raw in (b'A' * 64, b'x' * 64, b'a' * 63, b'a' * 64 + b'\n', b'a' * 63 + b'\xff'):
            with self.subTest(length=len(raw)):
                self.file.write_bytes(raw)
                self.rejected()

    def test_relative_directory_rejected(self):
        with self.assertRaises(CredentialUnavailable):
            load_scoped_credential('.')

    @unittest.skipUnless(os.geteuid() == 0, 'foreign ownership fixture requires root')
    def test_foreign_owner_rejected(self):
        os.chown(self.file, 65534, 65534)
        self.rejected()
