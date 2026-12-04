"""Keep a private, verified copy of the attachment for a scheduled WhatsApp operation."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat


_FOLDER = "scheduled-media"
_OPERATION_ID = re.compile(r"[0-9a-f]{24}\Z")


def _check_operation_id(operation_id):
    if not isinstance(operation_id, str) or not _OPERATION_ID.fullmatch(operation_id):
        raise ValueError("Invalid scheduled operation ID.")


@contextmanager
def _directory(name, parent=None, *, create=False):
    if create:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != os.getuid():
            raise ValueError("Scheduled attachment storage must be owned by this user.")
        if create and stat.S_IMODE(info.st_mode) != 0o700:
            os.fchmod(descriptor, 0o700)
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _regular_file(name, directory=None):
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Select a regular attachment file.")
        yield handle


def _verify_snapshot(name, directory, expected_sha256):
    with _regular_file(name, directory) as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != expected_sha256:
            raise ValueError("The staged attachment changed after it was selected.")


def stage_attachment(root, operation_id, path, expected_sha256):
    _check_operation_id(operation_id)
    name = Path(path).name
    destination = Path(root) / _FOLDER / operation_id / name
    with _directory(root) as base, _directory(_FOLDER, base, create=True) as spool:
        try:
            with _directory(operation_id, spool) as operation:
                _verify_snapshot(name, operation, expected_sha256)
            return str(destination)
        except FileNotFoundError:
            pass

        temporary = ".stage-" + secrets.token_hex(16)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=spool)
        try:
            digest = hashlib.sha256()
            with os.fdopen(descriptor, "wb") as target, _regular_file(path) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
                    target.write(chunk)
                if digest.hexdigest() != expected_sha256:
                    raise ValueError("The attachment changed after it was selected.")
                target.flush()
                os.fsync(target.fileno())
            with _directory(operation_id, spool, create=True) as operation:
                try:
                    os.link(temporary, name, src_dir_fd=spool, dst_dir_fd=operation, follow_symlinks=False)
                except FileExistsError:
                    _verify_snapshot(name, operation, expected_sha256)
                os.fsync(operation)
            os.fsync(spool)
            os.fsync(base)
        finally:
            os.unlink(temporary, dir_fd=spool)
    return str(destination)


def remove_scheduled_attachment(root, operation_id):
    _check_operation_id(operation_id)
    try:
        with _directory(root) as base, _directory(_FOLDER, base) as spool:
            with _directory(operation_id, spool) as operation:
                for name in os.listdir(operation):
                    os.unlink(name, dir_fd=operation)
            os.rmdir(operation_id, dir_fd=spool)
            os.fsync(spool)
    except FileNotFoundError:
        pass
