"""Verify the exact release directory that will be uploaded."""
import argparse
import tarfile
import zipfile
from pathlib import Path
import os

if __package__:
    from .package_plugins import OPTIONAL_PLUGINS, sha256
else:
    from package_plugins import OPTIONAL_PLUGINS, sha256


def verify(output: Path, plugins: Path):
    roots = sorted(p for p in plugins.iterdir() if p.is_dir())
    expected = {"checksums.txt", "all-plugins.zip", "default-plugins.zip"}
    for root in roots:
        expected.update((root.name + ".zip", root.name + ".tar.gz"))
    actual = {p.name for p in output.iterdir()}
    if actual != expected:
        raise ValueError(f"release assets differ: missing {sorted(expected-actual)}, extra {sorted(actual-expected)}")

    checksums = []
    for name in sorted(expected - {"checksums.txt"}):
        checksums.append(f"{sha256(output / name)}  {name}")
    if sorted((output / "checksums.txt").read_text().splitlines()) != sorted(checksums):
        raise ValueError("checksum ledger disagrees with release files")

    def members(names, wanted, path):
        if sorted(names) != sorted(wanted):
            raise ValueError(f"{path.name}: archive member list differs from source")

    def verify_zip(path, wanted):
        with zipfile.ZipFile(path) as archive:
            members(archive.namelist(), wanted, path)
            for name, source in wanted.items():
                info = archive.getinfo(name)
                if os.name == "posix" and bool((info.external_attr >> 16) & 0o111) != bool(source.stat().st_mode & 0o111):
                    raise ValueError(f"{path.name}: executable flag differs at {name}")
                if archive.read(name) != source.read_bytes():
                    raise ValueError(f"{path.name}: content differs at {name}")

    combined = {}
    defaults = {}
    for root in roots:
        wanted = {p.relative_to(plugins).as_posix(): p for p in root.rglob("*")
                  if p.is_file() and not {".git", "__pycache__"}.intersection(p.relative_to(root).parts)}
        combined.update(wanted)
        if root.name not in OPTIONAL_PLUGINS:
            defaults.update(wanted)
        verify_zip(output / (root.name + ".zip"), wanted)
        path = output / (root.name + ".tar.gz")
        with tarfile.open(path) as archive:
            members(archive.getnames(), wanted, path)
            for entry in archive:
                if os.name == "posix" and bool(entry.mode & 0o111) != bool(wanted[entry.name].stat().st_mode & 0o111):
                    raise ValueError(f"{path.name}: executable flag differs at {entry.name}")
                if not entry.isfile() or archive.extractfile(entry).read() != wanted[entry.name].read_bytes():
                    raise ValueError(f"{path.name}: invalid member {entry.name}")
    verify_zip(output / "all-plugins.zip", combined)
    verify_zip(output / "default-plugins.zip", defaults)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="dist", type=Path)
    parser.add_argument("--plugins-root", default="plugins", type=Path)
    args = parser.parse_args()
    try:
        verify(args.output, args.plugins_root)
    except (ValueError, OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"{exc}\n")
    print("Release archives verified")
