"""Read the fixed Workers AI credential delivered by a trusted service manager.

No storage provisioning, vault access, subprocess, environment secret, or launch
permission. The supervisor supplies its trusted systemd credential directory;
its ancestors and process identity must be protected by the deployment. The
broker must independently commit the exact task and quota reservation first.
"""
import os
import re
import stat

CREDENTIAL_NAME = 'workers-ai-task'
RECEIPT_CREDENTIAL_NAME = 'workers-ai-receipt'


class CredentialUnavailable(RuntimeError):
    """Sanitised failure; never include credential content or path."""


def load_scoped_credential(directory):
    """Return a 64-hex credential from the fixed file, or fail closed.

    Only for use inside the trusted broker. Do not log or persist the value.
    Python strings cannot be reliably erased; process isolation is required.
    """
    return _load_fixed(directory, CREDENTIAL_NAME)


def load_receipt_credential(directory):
    """Read only the dedicated receipt credential; no inference fallback."""
    return _load_fixed(directory, RECEIPT_CREDENTIAL_NAME)


def _load_fixed(directory, name):
    dfd = fd = None
    try:
        if not isinstance(directory, str) or not os.path.isabs(directory):
            raise ValueError
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        d = os.fstat(dfd)
        uid = os.geteuid()
        if d.st_uid not in (0, uid) or d.st_mode & 0o022:
            raise ValueError
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
        f = os.fstat(fd)
        if (not stat.S_ISREG(f.st_mode) or f.st_uid not in (0, uid)
                or f.st_mode & 0o077 or f.st_nlink != 1 or f.st_size != 64):
            raise ValueError
        raw = bytearray()
        while len(raw) < 65:
            part = os.read(fd, 65 - len(raw))
            if not part:
                break
            raw.extend(part)
        if not re.fullmatch(rb'[a-f0-9]{64}', raw):
            raise ValueError
        return raw.decode('ascii')
    except (OSError, ValueError, TypeError):
        raise CredentialUnavailable('scoped provider credential unavailable') from None
    finally:
        if fd is not None:
            os.close(fd)
        if dfd is not None:
            os.close(dfd)
