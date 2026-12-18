#!/usr/bin/env bash
# Decrypt the QA bundle (phase 22, T-22-12/15). Key from env QA_KEY only; never echoed, never in argv.
# Usage: QA_KEY=... decrypt_qa_bundle.sh <dest_dir>
# CBC is unauthenticated, so the plaintext tar sha256 is verified before extraction.
# No `set -x` here or in callers: it would print the environment.
set -euo pipefail
set +x
DEST="${1:?usage: decrypt_qa_bundle.sh <dest_dir>}"
# Git Bash on Windows: D:\a\... breaks tar (reads "D:" as a remote host) and makes sha256sum
# escape its output; use the POSIX form of the path.
if command -v cygpath >/dev/null 2>&1; then DEST="$(cygpath -u "$DEST")"; fi
: "${QA_KEY:?QA_KEY not set}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ART="$HERE/../../../ci-artifacts/qa"
mkdir -p "$DEST"
TAR="$DEST/.bundle.tar"
trap 'rm -f "$TAR"' EXIT
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -md sha256 -pass env:QA_KEY \
  -in "$ART/qa_set.bundle.enc" -out "$TAR"
want="$(tr -d '[:space:]' < "$ART/qa_set.sha256")"
if command -v sha256sum >/dev/null 2>&1; then got="$(sha256sum < "$TAR" | cut -d' ' -f1)"
else got="$(shasum -a 256 < "$TAR" | cut -d' ' -f1)"; fi
if [ "$got" != "$want" ]; then echo "qa bundle sha256 mismatch" >&2; exit 1; fi
tar -xf "$TAR" -C "$DEST"
for f in qa.json law17.pdf soil20.pdf inject.pdf; do
  [ -f "$DEST/$f" ] || { echo "missing member $f" >&2; exit 1; }
done
echo "qa bundle decrypted ok"
