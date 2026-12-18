"""Pack / verify the encrypted known-answer QA bundle (D5, T-22-12/13).

Key comes from env QA_KEY only (never argv). Ciphertext: AES-256-CBC, PBKDF2 600k.
CBC is unauthenticated, so the plaintext tar's SHA-256 is committed and checked after decrypt.

  pack_qa_bundle.py            # pack
  pack_qa_bundle.py --verify   # decrypt to temp dir, compare hash
  pack_qa_bundle.py --unpack DIR
  pack_qa_bundle.py --new-key   # print a fresh random key to stdout once, then exit
(QA_KEY exported in the environment for all modes)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import secrets
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DATA = HERE / "eval-data"
OUT = REPO / "ci-artifacts" / "qa"
ENC = OUT / "qa_set.bundle.enc"
SHA = OUT / "qa_set.sha256"
MEMBERS = ["law17.pdf", "soil20.pdf", "inject.pdf", "qa.json"]
PASS_ARG = "pass env:QA_KEY"  # key via environment, never argv
OPENSSL = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "600000", "-md", "sha256"]


def _env() -> dict:
    if not os.environ.get("QA_KEY"):
        sys.exit("QA_KEY not set")
    return dict(os.environ)


def make_tar() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name in MEMBERS:
            ti = tf.gettarinfo(str(DATA / name), arcname=name)
            ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = 0, 0, 0, "", ""
            with open(DATA / name, "rb") as fh:
                tf.addfile(ti, fh)
    return buf.getvalue()


def pack() -> None:
    tar = make_tar()
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(OPENSSL + ["-salt", "-" + PASS_ARG.split()[0], PASS_ARG.split()[1], "-out", str(ENC)],
                   input=tar, check=True, env=_env())
    SHA.write_text(hashlib.sha256(tar).hexdigest() + "\n")
    print(f"packed {ENC.name} ({ENC.stat().st_size} bytes), sha256 {SHA.read_text().strip()}")


def decrypt() -> bytes:
    r = subprocess.run(OPENSSL + ["-d", "-" + PASS_ARG.split()[0], PASS_ARG.split()[1], "-in", str(ENC)],
                       capture_output=True, check=True, env=_env())
    want = SHA.read_text().strip()
    got = hashlib.sha256(r.stdout).hexdigest()
    if got != want:
        sys.exit(f"sha256 mismatch: {got} != {want}")
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--unpack", default=None)
    ap.add_argument("--new-key", action="store_true")
    a = ap.parse_args()
    if a.new_key:
        print(secrets.token_urlsafe(48))
        return
    if a.verify or a.unpack:
        tar = decrypt()
        if a.unpack:
            dest = Path(a.unpack)
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest = Path(tempfile.mkdtemp())
        with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
            tf.extractall(dest, filter="data")
        missing = [m for m in MEMBERS if not (dest / m).is_file()]
        if missing:
            sys.exit(f"missing members: {missing}")
        print("verify ok")
        if a.verify:
            for m in MEMBERS:
                (dest / m).unlink()
            dest.rmdir()
        return
    pack()


if __name__ == "__main__":
    main()
