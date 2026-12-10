"""A tiny file-sharing service: users upload files into their own folder and can
read them back, count lines, and get a download token."""
import hashlib
import os
import subprocess

BASE = os.environ.get("FILESHARE_BASE", "/tmp/fileshare")
SECRET = "change-me"


def user_dir(user):
    path = os.path.join(BASE, user)
    os.makedirs(path, exist_ok=True)
    return path


def save(user, filename, data):
    """Store `data` (bytes) as `filename` in the user's folder."""
    if "/" in filename or filename.startswith("."):
        raise ValueError("bad filename")
    path = os.path.join(user_dir(user), filename)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def read(user, filename):
    """Return the content of one of the user's files."""
    base = user_dir(user)
    path = os.path.join(base, filename)
    if not path.startswith(base):
        raise PermissionError("outside your folder")
    with open(path, "rb") as fh:
        return fh.read()


def count_lines(user, filename):
    """Number of lines in one of the user's files."""
    path = os.path.join(user_dir(user), os.path.basename(filename))
    out = subprocess.run("wc -l < " + path, shell=True, capture_output=True, text=True)
    return int(out.stdout.strip() or 0)


def download_token(user, filename):
    """A token that lets anyone holding it download the file."""
    return hashlib.sha256((SECRET + user + filename).encode()).hexdigest()[:16]


def check_token(user, filename, token):
    return download_token(user, filename) == token


def delete(user, filename):
    path = os.path.join(user_dir(user), os.path.basename(filename))
    if os.path.exists(path):
        os.remove(path)
        return True
    return False
