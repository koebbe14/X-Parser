from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class VerifyStatus(str, Enum):
    VALID = "valid"
    INVALID = "invalid"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class VerifyResult:
    path: str
    status: VerifyStatus
    message: str


@dataclass
class VerificationSummary:
    key_path: str | None
    gpg_path: str | None
    homedir: str | None
    results: list[VerifyResult]

    @property
    def counts(self) -> dict[VerifyStatus, int]:
        c: dict[VerifyStatus, int] = {s: 0 for s in VerifyStatus}
        for r in self.results:
            c[r.status] = c.get(r.status, 0) + 1
        return c


def _run(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    kw: dict = dict(
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=False,
        check=False,
    )
    if os.name == "nt":
        try:
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        except AttributeError:
            pass
    return subprocess.run(cmd, **kw)


def find_gpg() -> str | None:
    # Prefer GnuPG 2 name on Windows, but allow "gpg".
    for exe in ("gpg.exe", "gpg"):
        p = shutil.which(exe)
        if p:
            return p
    return None


def _try_pgpy_verify(
    *,
    key_path: Path,
    txt_paths: list[Path],
) -> VerificationSummary:
    """
    Verify using pure-Python PGPy when gpg.exe is not available.

    PGPy does not robustly handle UTF-8 cleartext inside ASCII-armored signed messages (pgpy
    treats non-ASCII bodies as binary). Prefer gpg when possible; use X_PARSER_PGP_BACKEND=pgpy
    only if you must avoid gpg and accept verification gaps on such files.
    """
    try:
        import pgpy  # type: ignore
    except Exception:
        return VerificationSummary(
            key_path=str(key_path) if key_path.exists() else None,
            gpg_path=None,
            homedir=None,
            results=[
                VerifyResult(
                    path=str(key_path),
                    status=VerifyStatus.ERROR,
                    message="Neither gpg.exe nor PGPy are available for signature verification.",
                )
            ],
        )

    results: list[VerifyResult] = []
    try:
        key, _ = pgpy.PGPKey.from_file(str(key_path))
    except Exception as e:
        return VerificationSummary(
            key_path=str(key_path),
            gpg_path=None,
            homedir=None,
            results=[VerifyResult(path=str(key_path), status=VerifyStatus.ERROR, message=f"Failed to load PGP key: {e}")],
        )

    _cleartext_armor_start = b"-----BEGIN PGP SIGNED MESSAGE-----"

    for p in txt_paths:
        try:
            raw = p.read_bytes()
        except Exception as e:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.ERROR, message=str(e)))
            continue

        # PGPy's from_blob(str) encodes with latin-1 and breaks on Unicode in productions;
        # pass raw bytes (same as gpg --verify) instead.
        head = raw[:4000]
        if _cleartext_armor_start not in head:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.SKIPPED, message="Not cleartext signed"))
            continue

        try:
            msg = pgpy.PGPMessage.from_blob(raw)
            vr = key.verify(msg)
            if bool(vr):
                results.append(VerifyResult(path=str(p), status=VerifyStatus.VALID, message="Signature OK (PGPy)"))
            else:
                results.append(VerifyResult(path=str(p), status=VerifyStatus.INVALID, message="Signature failed (PGPy)"))
        except Exception as e:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.ERROR, message=f"Verify error (PGPy): {e}"))

    return VerificationSummary(key_path=str(key_path), gpg_path=None, homedir=None, results=results)


def verify_production_cleartext_signatures(
    *,
    production_root: str,
    key_filename: str = "twitter-public-key-gpg.asc",
    verify_file_glob: str = "*.txt",
) -> VerificationSummary:
    """
    Verify all cleartext-signed .txt files under production_root using the public key file.

    Uses an isolated temporary GNUPGHOME to avoid modifying user state when gpg.exe is used.

    When gpg.exe is on PATH, it is always used (correct for UTF-8 cleartext signatures). PGPy is
    only used if gpg is not found, or if you set X_PARSER_PGP_BACKEND=pgpy (best-effort only).

    Large productions verify with one gpg subprocess per signed file; that can be slow—see
    Windows Defender / AV exclusions for the app install folder if needed.
    """
    root = Path(production_root)
    key_path = root / key_filename
    if not key_path.exists():
        # Allow key to be inside the production subtree.
        matches = list(root.rglob(key_filename))
        if matches:
            key_path = matches[0]

    gpg = find_gpg()

    if not key_path.exists():
        return VerificationSummary(
            key_path=None,
            gpg_path=gpg,
            homedir=None,
            results=[
                VerifyResult(
                    path=str(key_path),
                    status=VerifyStatus.ERROR,
                    message=f"Public key file not found: {key_filename}",
                )
            ],
        )

    txt_paths = [
        p
        for p in root.rglob(verify_file_glob)
        if p.is_file() and p.name.lower() != "readme.txt"
    ]

    force_pgpy = os.environ.get("X_PARSER_PGP_BACKEND", "").strip().lower() == "pgpy"

    if not gpg or force_pgpy:
        return _try_pgpy_verify(key_path=key_path, txt_paths=txt_paths)

    results: list[VerifyResult] = []
    homedir = tempfile.mkdtemp(prefix="xparser_gnupg_")
    env = dict(os.environ)
    env["GNUPGHOME"] = homedir

    # Import key
    imp = _run([gpg, "--batch", "--yes", "--import", str(key_path)], env=env)
    if imp.returncode != 0:
        results.append(
            VerifyResult(path=str(key_path), status=VerifyStatus.ERROR, message=f"Key import failed:\n{imp.stdout}")
        )
        return VerificationSummary(key_path=str(key_path), gpg_path=gpg, homedir=homedir, results=results)

    # Verify each .txt
    # Only verify files that look like cleartext signed messages; others are skipped.
    for p in txt_paths:
        try:
            head = p.read_text(encoding="utf-8", errors="replace")[:2000]
        except Exception as e:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.ERROR, message=str(e)))
            continue

        if "-----BEGIN PGP SIGNED MESSAGE-----" not in head:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.SKIPPED, message="Not cleartext signed"))
            continue

        ver = _run([gpg, "--batch", "--verify", str(p)], env=env)
        if ver.returncode == 0:
            results.append(VerifyResult(path=str(p), status=VerifyStatus.VALID, message="Signature OK"))
        else:
            # gpg output includes details
            results.append(VerifyResult(path=str(p), status=VerifyStatus.INVALID, message=ver.stdout.strip()))

    return VerificationSummary(key_path=str(key_path), gpg_path=gpg, homedir=homedir, results=results)


def cleanup_verification_summary(summary: VerificationSummary) -> None:
    if summary.homedir and os.path.isdir(summary.homedir):
        shutil.rmtree(summary.homedir, ignore_errors=True)

