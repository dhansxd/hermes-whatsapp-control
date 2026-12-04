from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import unittest

from scheduled_media import remove_scheduled_attachment, stage_attachment


class ScheduledMediaTest(unittest.TestCase):
    operation_id = "0123456789abcdef01234567"
    other_id = "89abcdef0123456789abcdef"
    content = b"selected attachment"

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base / "plugin"
        self.root.mkdir()
        self.source = self.base / "name with spaces.pdf"
        self.source.write_bytes(self.content)
        self.digest = hashlib.sha256(self.content).hexdigest()

    def stage(self, *, operation_id=None, path=None, digest=None):
        return Path(stage_attachment(self.root, operation_id or self.operation_id, path or self.source,
                                     digest or self.digest))

    def test_private_snapshot_retains_name_and_bytes_when_original_disappears(self):
        staged = self.stage()
        self.source.unlink()
        self.assertEqual(self.stage(), staged)
        self.assertEqual(staged.name, "name with spaces.pdf")
        self.assertEqual(staged.read_bytes(), self.content)
        self.assertEqual(stat.S_IMODE(staged.stat().st_mode), 0o600)
        for directory in (staged.parent, staged.parent.parent):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_digest_mismatch_leaves_no_partial_copy(self):
        self.source.write_bytes(b"source replaced after prepare")
        with self.assertRaisesRegex(ValueError, "attachment changed"):
            self.stage()
        self.assertEqual(list((self.root / "scheduled-media").iterdir()), [])

    def test_refuses_symlink_and_nonregular_source(self):
        link = self.base / "alias.pdf"
        link.symlink_to(self.source)
        with self.assertRaises(OSError):
            self.stage(path=link)
        fifo = self.base / "pipe.pdf"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, "regular"):
            self.stage(path=fifo)

    def test_concurrent_identical_staging_reuses_one_file(self):
        with ThreadPoolExecutor(max_workers=6) as workers:
            paths = list(workers.map(lambda _: self.stage(), range(12)))
        self.assertEqual(set(paths), {paths[0]})
        self.assertEqual(paths[0].read_bytes(), self.content)
        self.assertEqual(list(paths[0].parent.parent.iterdir()), [paths[0].parent])
        self.assertEqual(list(paths[0].parent.iterdir()), paths[:1])

    def test_removal_only_removes_owned_operation_directory(self):
        first = self.stage()
        other = self.stage(operation_id=self.other_id)
        remove_scheduled_attachment(self.root, self.operation_id)
        remove_scheduled_attachment(self.root, self.operation_id)
        self.assertFalse(first.parent.exists())
        self.assertEqual(other.read_bytes(), self.content)
        self.assertTrue(self.source.exists())
        with self.assertRaises(ValueError):
            remove_scheduled_attachment(self.root, "../")

    def test_scheduled_directory_symlinks_do_not_redirect_writes_or_removal(self):
        spool = self.root / "scheduled-media"
        spool.mkdir()
        (spool / self.operation_id).symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(OSError):
            self.stage()
        with self.assertRaises(OSError):
            remove_scheduled_attachment(self.root, self.operation_id)
        self.assertEqual(self.source.read_bytes(), self.content)
