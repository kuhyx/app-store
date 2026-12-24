"""Export a Godot game's Android build for the shelf: kuhy's release key, a rising versionCode, one copy of the engine.

A game is a folder with a project.godot and an "Android" preset in export_presets.cfg. Godot has no option for the
versionCode, so the preset holds it during the export and gets its own text back afterwards.
"""

from __future__ import annotations

import contextlib
import os
import re
import struct
import subprocess
import zipfile
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

from . import config
from .errors import BuildError

PRESETS = "export_presets.cfg"
# The repo's own exporter, used when it can build Android: kado-no-akari stamps its version name there.
OWN_EXPORTER = "tools/export_build.sh"
PACKAGE = "package/unique_name"
EXTRACT_LIBS = "extractNativeLibs"
MAX_APK = 50 * 1024 * 1024
JDKS = ("/usr/lib/jvm/java-17-openjdk", "/usr/lib/jvm/default")


def android_presets(app_dir: Path) -> list[tuple[int, int]]:
    """Return where each Android preset (its section and its options) starts and ends in export_presets.cfg."""
    try:
        text = (app_dir / PRESETS).read_text(encoding="utf-8")
    except OSError:
        return []
    if not (app_dir / "project.godot").is_file():
        return []
    starts = [m.start() for m in re.finditer(r"^\[preset\.\d+\]$", text, re.MULTILINE)] + [len(text)]
    android = re.compile(r'^platform="Android"$', re.MULTILINE)
    return [(start, end) for start, end in pairwise(starts) if android.search(text[start:end])]


def is_game(app_dir: Path) -> bool:
    return bool(android_presets(app_dir))


def _preset(app_dir: Path, package: str) -> tuple[int, int]:
    """Return the span of the Android preset that builds `package`."""
    text = (app_dir / PRESETS).read_text(encoding="utf-8")
    for start, end in android_presets(app_dir):
        if _option(text[start:end], PACKAGE) == package:
            return start, end
    raise BuildError(f"no Android preset for {package} in {app_dir / PRESETS}")


def _preset_text(app_dir: Path, package: str) -> str:
    return (app_dir / PRESETS).read_text(encoding="utf-8")[slice(*_preset(app_dir, package))]


def _option(preset: str, key: str) -> str:
    match = re.search(rf'^{re.escape(key)}="([^"]*)"$', preset, re.MULTILINE)
    return match.group(1) if match else ""


def packages(app_dir: Path) -> list[str]:
    """Return the package of each Android preset: a repo may hold several games (codename-game: museum and chips)."""
    text = (app_dir / PRESETS).read_text(encoding="utf-8")
    names = [_option(text[start:end], PACKAGE) for start, end in android_presets(app_dir)]
    if not names or not all(re.fullmatch(r"\w+(\.\w+)+", name) for name in names):
        raise BuildError(f"an Android preset in {app_dir / PRESETS} has no {PACKAGE}")
    if len(set(names)) != len(names):
        raise BuildError(f"two Android presets in {app_dir / PRESETS} build the same package")
    return names


@contextlib.contextmanager
def stamped(app_dir: Path, package: str, name: str, code: int) -> Iterator[None]:
    """Hold the versionCode and version name in the Android preset, then put the file's own text back.

    Git does not look at the file meanwhile: kado-no-akari shows its commit in the game, and it read "-dirty".
    """
    path = app_dir / PRESETS
    before = path.read_text(encoding="utf-8")
    span = _preset(app_dir, package)
    preset = before[slice(*span)]
    head, sep, options = preset.partition(".options]\n")
    if not sep:
        raise BuildError(f"the Android preset in {path} has no options")
    options = re.sub(r"^version/(code|name)=.*\n", "", options, flags=re.MULTILINE)
    options = f'\nversion/code={code}\nversion/name="{name}"\n{options.lstrip()}'
    _git_looks_away(path, True)
    path.write_text(before[: span[0]] + head + sep + options + before[span[1] :], encoding="utf-8")
    try:
        yield
    finally:
        path.write_text(before, encoding="utf-8")
        _git_looks_away(path, False)


def _git_looks_away(path: Path, away: bool) -> None:
    """Set or clear Git's assume-unchanged mark; a file Git does not track needs none."""
    flag = "--assume-unchanged" if away else "--no-assume-unchanged"
    subprocess.run(["git", "update-index", flag, path.name], cwd=path.parent, capture_output=True, check=False)


def environment(state: Path) -> dict[str, str]:
    """Return the environment Godot exports in: SDK, JDK and a throwaway key (the shelf signs the APK itself).

    Editor settings of its own, so kuhy's are never read or changed. `shutdown_adb_on_exit` is off: by default Godot
    kills the adb server when the export ends, with every other session's phone connection.
    """
    tools = config.build_tools()
    if tools is None:
        raise BuildError("no Android build-tools: set ANDROID_HOME")
    sdk = tools.parent.parent
    java = os.environ.get("JAVA_HOME") or next((j for j in JDKS if Path(j).is_dir()), "")
    key = config.HOME / ".android/debug.keystore"
    if not key.is_file():
        raise BuildError(f"Godot exports no APK without a debug keystore, and {key} is missing")
    settings = state / "godot-config/godot/editor_settings-4.7.tres"
    settings.parent.mkdir(parents=True, exist_ok=True)
    values = {
        "android_sdk_path": str(sdk), "java_sdk_path": java, "debug_keystore": str(key),
        "debug_keystore_user": "androiddebugkey", "debug_keystore_pass": "android",
    }  # fmt: skip
    lines = [f'export/android/{k} = "{v}"' for k, v in values.items()] + ["export/android/shutdown_adb_on_exit = false"]
    settings.write_text(
        '[gd_resource type="EditorSettings" format=3]\n\n[resource]\n' + "\n".join(lines) + "\n", encoding="utf-8"
    )
    keys = {
        f"GODOT_ANDROID_KEYSTORE_{kind}_{field}": value
        for kind in ("DEBUG", "RELEASE")
        for field, value in (("PATH", str(key)), ("USER", "androiddebugkey"), ("PASSWORD", "android"))
    }
    return dict(os.environ, ANDROID_HOME=str(sdk), JAVA_HOME=java, XDG_CONFIG_HOME=str(state / "godot-config"), **keys)


def commands(app_dir: Path, repo_root: Path, package: str, out: Path) -> list[list[str]]:
    """Return what exports the game: its repo's own exporter when that knows Android, else Godot itself.

    The exporter of a repo with several games gets the package as one more argument.
    """
    own = repo_root / OWN_EXPORTER
    if own.is_file() and re.search(r"^\s*--android\)", own.read_text(encoding="utf-8"), re.MULTILINE):
        which = [package] if len(android_presets(app_dir)) > 1 else []
        return [[str(own), "--android", str(out), *which]]
    preset = _option(_preset_text(app_dir, package), "name")
    godot = ["godot", "--headless", "--audio-driver", "Dummy", "--path", str(app_dir)]
    return [[*godot, "--import"], [*godot, "--export-release", preset, str(out / "game.apk")]]


def export(app_dir: Path, repo_root: Path, package: str, name: str, code: int, out: Path, log) -> Path:
    """Export the game into `out`, sign it with kuhy's release key and return the APK."""
    env = environment(config.state())
    out.mkdir(parents=True, exist_ok=True)
    with stamped(app_dir, package, name, code):
        for cmd in commands(app_dir, repo_root, package, out):
            log("$ " + " ".join(cmd))
            # The first import of a fresh checkout ends non-zero on a warning: the export decides.
            failed = subprocess.run(cmd, cwd=app_dir, env=env, check=False).returncode != 0
            if failed and cmd[-1] != "--import":
                raise BuildError(f"{' '.join(cmd[:1])} exported no APK from {app_dir}")
    built = sorted(out.glob("*.apk"))
    if len(built) != 1:
        raise BuildError(f"the export left {len(built)} APKs in {out}, not one")
    signed = out / "signed" / built[0].name
    signed.parent.mkdir()
    repack(built[0], signed)
    return signed


def _string_pool(data: bytes) -> list[str]:
    """Return the strings of a binary manifest."""
    count, flags, start = (struct.unpack_from("<I", data, 8 + at)[0] for at in (8, 16, 20))
    names = []
    for offset in struct.unpack_from(f"<{count}I", data, 36):
        p = 8 + start + offset
        if flags & 0x100:  # UTF-8: the length in characters, then in bytes, each one or two bytes long
            p += 2 if data[p] & 0x80 else 1
            size, p = (((data[p] & 0x7F) << 8) | data[p + 1], p + 2) if data[p] & 0x80 else (data[p], p + 1)
            names.append(data[p : p + size].decode("utf-8", "replace"))
        else:
            size = struct.unpack_from("<H", data, p)[0]
            names.append(data[p + 2 : p + 2 + 2 * size].decode("utf-16le", "replace"))
    return names


def keep_libs_in_apk(manifest: bytes) -> bytes:
    """Set android:extractNativeLibs to false in a binary manifest (unchanged when it says nothing)."""
    data = bytearray(manifest)
    names = _string_pool(manifest)
    if EXTRACT_LIBS not in names:
        return manifest
    index = names.index(EXTRACT_LIBS)
    for at in range(len(data) - 19):  # an attribute: namespace, name, raw value, then size 8, 0, type 0x12 (bool), value
        name, _raw, size, _zero, kind = struct.unpack_from("<iiHBB", data, at + 4)
        if (name, size, kind) == (index, 8, 0x12):
            struct.pack_into("<I", data, at + 16, 0)
            return bytes(data)
    return manifest


def repack(src: Path, dst: Path) -> None:
    """Store the engine uncompressed, so the phone runs it from the APK, and sign with kuhy's release key.

    Godot's APK holds the 71 MB engine compressed and has Android unpack a second copy: 86 MB installed, not 47
    (kado-no-akari, 2026-12-20). A game that only fits MAX_APK with the engine compressed keeps it so (kuhy,
    2026-12-24, on codename-game: "it cannot be bigger than 50 MiB").
    """
    _repack(src, dst, stored_engine=True)
    if dst.stat().st_size > MAX_APK:
        small = dst.with_suffix(".small")
        _repack(src, small, stored_engine=False)
        if small.stat().st_size <= MAX_APK:
            small.replace(dst)
        small.unlink(missing_ok=True)


def _repack(src: Path, dst: Path, *, stored_engine: bool) -> None:
    raw, aligned = dst.with_suffix(".raw"), dst.with_suffix(".aligned")
    with zipfile.ZipFile(src) as old, zipfile.ZipFile(raw, "w") as new:
        for info in old.infolist():
            if info.filename.startswith("META-INF/"):
                continue
            data = old.read(info.filename)
            if info.filename == "AndroidManifest.xml" and stored_engine:
                data = keep_libs_in_apk(data)
            stored = (stored_engine and info.filename.endswith(".so")) or info.filename == "resources.arsc"
            entry = zipfile.ZipInfo(info.filename, (1981, 1, 1, 0, 0, 0))
            new.writestr(entry, data, zipfile.ZIP_STORED if stored else info.compress_type, 9)
    _tool([config.tool("zipalign"), "-P", "16", "-f", "4", str(raw), str(aligned)])
    sign(aligned, dst)
    raw.unlink()
    aligned.unlink()


def sign(src: Path, dst: Path) -> None:
    """Sign with the key key.properties names; its passwords go through the environment, never the command line."""
    try:
        lines = config.key_properties().read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise BuildError(f"no release key: {exc}") from exc
    props = dict(line.split("=", 1) for line in lines if "=" in line)
    env = dict(os.environ, STORE_KS=props["storePassword"], STORE_KEY=props["keyPassword"])
    _tool(
        [
            config.tool("apksigner"), "sign", "--ks", props["storeFile"], "--ks-key-alias", props["keyAlias"],
            "--ks-pass", "env:STORE_KS", "--key-pass", "env:STORE_KEY", "--v4-signing-enabled", "false",
            "--out", str(dst), str(src),
        ],
        env,
    )  # fmt: skip


def _tool(cmd: list[str], env: dict[str, str] | None = None) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    if done.returncode != 0:
        raise BuildError(f"{Path(cmd[0]).name} failed ({done.returncode}): {done.stderr.strip()[-400:]}")
