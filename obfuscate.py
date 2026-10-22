#!/usr/bin/env python3
"""
Obfuscator resource Android — menyalin project ke folder `public/` lalu
mengacak nama resource di salinan itu (source asli tidak diubah).

Cara pakai:
    python3 obfuscate.py                 # hasil di ./public
    cd public && ./build-release.sh      # build signed (env dari ~/.environment_variable.sh)

Yang diubah:
  * ID layout/navigation (`@+id/...`, `R.id....`)  -> JIRANKUN_xxxxxx
  * Nama file resource (layout, drawable, mipmap, font, xml, anim, ...)
    beserta semua referensinya                      -> jirankun_xxxxxx
    (Android mewajibkan nama file resource huruf kecil a-z/0-9/_)
  * Nama resource di values (string, color, dimen, bool, integer, array)
    beserta referensinya. Khusus `string` memakai huruf Arab/Rusia/angka.
  * AndroidManifest.xml dan semua referensi `@tipe/nama`, `R.tipe.nama`.

Yang TIDAK diubah (sengaja):
  * Isi/nilai string (teks UI tetap sama) — hanya NAMA resource-nya.
  * `style` dan `attr`: nama style punya rantai parent implisit (mis.
    `AppTheme.Dark`) sehingga berisiko rusak kalau diganti.
  * Folder assets, kode selain referensi R, dan konfigurasi build.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

# ─── Konfigurasi ────────────────────────────────────────────────────────────

SCRIPT_DIR = Path(__file__).resolve().parent
APP_RES = Path("app/src/main/res")
MANIFEST = Path("app/src/main/AndroidManifest.xml")

# Folder yang tidak perlu ikut disalin (build lama, repo, output tool ini, web).
EXCLUDE_NAMES = {
    ".git", ".gradle", ".kotlin", ".idea", ".vscode", ".freebuff",
    "__pycache__", "node_modules", "build", "public", "Web-Ver", ".github",
}

# Tipe resource berbasis file: nama file = nama resource.
FILE_TYPES = (
    "layout", "drawable", "mipmap", "font", "raw", "xml",
    "anim", "animator", "menu", "navigation", "color",
    "interpolator", "transition",
)
FILE_DIR_RE = re.compile(r"^(%s)(-.*)?$" % "|".join(FILE_TYPES))

# Tipe resource berbasis values: nama ada di atribut name="...".
# Catatan: string-array/integer-array dipakai di kode sebagai R.array.*
# dan direferensikan sebagai @array/... .
DECL_TO_REF_TYPE = {
    "string": "string",
    "color": "color",
    "dimen": "dimen",
    "bool": "bool",
    "integer": "integer",
    "string-array": "array",
    "integer-array": "array",
    "array": "array",
    "plurals": "plurals",
}
# Urutkan dari tag terpanjang: `string-array` harus dicek sebelum `string`,
# kalau tidak, `\b` setelah `string` ikut cocok pada tanda '-'.
VALUE_TAGS = "|".join(sorted(DECL_TO_REF_TYPE, key=len, reverse=True))
VALUE_DIR_RE = re.compile(r"^values(-.*)?$")

ALL_REF_TYPES = tuple(sorted(set(FILE_TYPES) | set(DECL_TO_REF_TYPE.values()) | {"id"}))

DEF_RE = re.compile(r'(<(%s)\b[^>]*?\bname=")([^"]+)(")' % VALUE_TAGS)
ID_DEF_RE = re.compile(r"@\+id/([\w.\-]+)", re.UNICODE)
REF_XML_RE = re.compile(
    r"@(\+)?(%s)/([\w.\-]+)" % "|".join(sorted(ALL_REF_TYPES, key=len, reverse=True)),
    re.UNICODE,
)
REF_CODE_RE = re.compile(
    r"(?<![\w.])R\.(%s)\.([A-Za-z0-9_]+)" % "|".join(sorted(ALL_REF_TYPES, key=len, reverse=True)),
)

# Huruf yang aman sebagai identifier Java/Kotlin (tanpa harakat/tanda baca).
CYRILLIC = "абвгдежзиклмнопрстуфхцчшщыэюя"
ARABIC = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
LATIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"


# ─── Helper file ────────────────────────────────────────────────────────────

def read_text(path: Path) -> str:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def split_res_filename(name: str) -> tuple[str, str]:
    """Pisahkan nama resource dan ekstensi, termasuk 9-patch (.9.png)."""
    if name.lower().endswith(".9.png"):
        return name[:-6], ".9.png"
    p = Path(name)
    return p.stem, p.suffix


# ─── Penamaan ───────────────────────────────────────────────────────────────

class NameFactory:
    """Membuat nama baru yang unik dan valid."""

    def __init__(self, seed: int, prefix: str, string_style: str):
        self.rng = random.Random(seed)
        self.prefix = prefix
        self.string_style = string_style
        self.used: set[str] = set()

    def _unique(self, make) -> str:
        while True:
            name = make()
            if name not in self.used:
                self.used.add(name)
                return name

    def next_name(self, ref_type: str) -> str:
        if ref_type == "string" and self.string_style == "unicode":
            return self._unique(self._unicode)
        # Nama file resource hanya boleh a-z, 0-9, dan underscore.
        if ref_type in FILE_TYPES:
            return self._unique(self._prefixed_file)
        return self._unique(self._prefixed)

    def _prefixed(self) -> str:
        tail = "".join(self.rng.choice(LATIN + DIGITS) for _ in range(7))
        return f"{self.prefix}_{tail}"

    def _prefixed_file(self) -> str:
        tail = "".join(self.rng.choice(LATIN_LOWER + DIGITS) for _ in range(7))
        return f"{self.prefix.lower()}_{tail}"

    def _unicode(self) -> str:
        # Huruf Arab/Rusia kecil dan angka; karakter pertama wajib huruf.
        letters = CYRILLIC + ARABIC
        first = self.rng.choice(letters)
        rest = "".join(
            self.rng.choice(letters + DIGITS)
            for _ in range(self.rng.randint(7, 11))
        )
        return first + rest


# ─── Pemindaian resource ────────────────────────────────────────────────────

def collect_resources(res_dir: Path) -> dict[str, set[str]]:
    """Kumpulkan semua nama resource yang ada, dikelompokkan per tipe."""
    found: dict[str, set[str]] = {t: set() for t in ALL_REF_TYPES}
    files: dict[tuple[str, str], list[Path]] = {}

    for entry in sorted(res_dir.iterdir()):
        if not entry.is_dir():
            continue

        file_type = FILE_DIR_RE.match(entry.name)
        if file_type:
            typ = file_type.group(1)
            for f in sorted(entry.iterdir()):
                if not f.is_file() or f.name.startswith("."):
                    continue
                base, _ext = split_res_filename(f.name)
                if not base:
                    continue
                found[typ].add(base)
                files.setdefault((typ, base), []).append(f)
            continue

        if VALUE_DIR_RE.match(entry.name):
            for f in sorted(entry.iterdir()):
                if f.suffix != ".xml" or f.name == "public.xml":
                    continue
                for _match, tag, name, _quote in DEF_RE.findall(read_text(f)):
                    found[DECL_TO_REF_TYPE[tag]].add(name)

    # ID bisa didefinisikan di layout, menu, navigation, atau values.
    for f in sorted(res_dir.rglob("*.xml")):
        for name in ID_DEF_RE.findall(read_text(f)):
            found["id"].add(name)

    return found


# ─── Transformasi ───────────────────────────────────────────────────────────

def build_mapping(found: dict[str, set[str]], factory: NameFactory,
                  string_style: str) -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    for typ, names in found.items():
        if typ == "string" and string_style == "keep":
            continue
        for name in sorted(names):
            mapping[(typ, name)] = factory.next_name(typ)
    return mapping


def replace_code(text: str, mapping: dict[tuple[str, str], str]) -> str:
    def repl(m: re.Match) -> str:
        typ, old = m.group(1), m.group(2)
        new = mapping.get((typ, old))
        return f"R.{typ}.{new}" if new else m.group(0)

    return REF_CODE_RE.sub(repl, text)


def replace_xml(text: str, mapping: dict[tuple[str, str], str]) -> str:
    def ref_repl(m: re.Match) -> str:
        plus, typ, old = m.group(1) or "", m.group(2), m.group(3)
        new = mapping.get((typ, old))
        if not new:
            return m.group(0)
        return f"@{plus}{typ}/{new}"

    text = REF_XML_RE.sub(ref_repl, text)

    def def_repl(m: re.Match) -> str:
        head, tag, old, quote = m.group(1), m.group(2), m.group(3), m.group(4)
        new = mapping.get((DECL_TO_REF_TYPE[tag], old))
        if not new:
            return m.group(0)
        return f"{head}{new}{quote}"

    return DEF_RE.sub(def_repl, text)


def rename_files(res_dir: Path, mapping: dict[tuple[str, str], str]) -> int:
    renamed = 0
    for entry in sorted(res_dir.iterdir()):
        if not entry.is_dir():
            continue
        m = FILE_DIR_RE.match(entry.name)
        if not m:
            continue
        typ = m.group(1)
        for f in sorted(entry.iterdir()):
            if not f.is_file() or f.name.startswith("."):
                continue
            base, ext = split_res_filename(f.name)
            new_base = mapping.get((typ, base))
            if not new_base or new_base == base:
                continue
            target = f.with_name(new_base + ext)
            if target.exists():
                raise RuntimeError(f"Bentrok nama file: {target}")
            f.rename(target)
            renamed += 1
    return renamed


def check_leftovers(out_dir: Path, mapping: dict[tuple[str, str], str]) -> list[str]:
    """Pastikan tidak ada referensi lama yang tertinggal."""
    problems: list[str] = []
    code_files = [
        p for p in out_dir.glob("app/src/**/*")
        if p.suffix in {".kt", ".java"} and p.is_file()
    ]
    xml_files = list((out_dir / APP_RES).rglob("*.xml"))
    xml_files += [out_dir / MANIFEST]

    for p in code_files:
        for m in REF_CODE_RE.finditer(read_text(p)):
            key = (m.group(1), m.group(2))
            if key in mapping:
                problems.append(f"{p.relative_to(out_dir)}: {m.group(0)}")
    for p in xml_files:
        if not p.is_file():
            continue
        for m in REF_XML_RE.finditer(read_text(p)):
            key = (m.group(2), m.group(3))
            if key in mapping:
                problems.append(f"{p.relative_to(out_dir)}: {m.group(0)}")
    return problems


# ─── Salin project ──────────────────────────────────────────────────────────

def copy_project(src: Path, out_dir: Path) -> None:
    def ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in EXCLUDE_NAMES}

    shutil.copytree(src, out_dir, ignore=ignore, symlinks=False)


def patch_gradle_properties(out_dir: Path) -> None:
    """Matikan configuration cache hanya di folder hasil.

    Plugin google-services (task processReleaseGoogleServices) belum kompatibel
    dengan configuration cache Gradle; pada salinan baru task itu berjalan dan
    membuat build release gagal walau APK sudah terbentuk.
    """
    props = out_dir / "gradle.properties"
    if not props.is_file():
        return
    text = read_text(props)
    setting = re.compile(r"(?m)^\s*org\.gradle\.configuration-cache\s*=.*$")
    if setting.search(text):
        text = setting.sub("org.gradle.configuration-cache=false", text, count=1)
    else:
        text = text.rstrip("\n") + (
            "\n\n# Dimatikan oleh obfuscate.py: plugin google-services belum\n"
            "# kompatibel dengan configuration cache pada build release.\n"
            "org.gradle.configuration-cache=false\n"
        )
    write_text(props, text)


# ─── Main ───────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Obfuscate resource Android ke folder output (source asli aman).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--output", default="public",
                        help="folder hasil (default: public)")
    parser.add_argument("--prefix", default="JIRANKUN",
                        help="prefix nama resource baru (default: JIRANKUN)")
    parser.add_argument("--seed", type=int, default=None,
                        help="seed acak; pakai angka sama untuk hasil yang sama")
    parser.add_argument("--strings", choices=("unicode", "prefix", "keep"),
                        default="unicode",
                        help="gaya nama resource string: unicode (Arab/Rusia/angka), "
                             "prefix (JIRANKUN_...), atau keep (jangan diubah)")
    args = parser.parse_args()

    if not (SCRIPT_DIR / APP_RES).is_dir() or not (SCRIPT_DIR / "settings.gradle.kts").is_file():
        print("Jalankan script ini dari root project Android "
              "(harus ada app/src/main/res dan settings.gradle.kts).", file=sys.stderr)
        return 2

    out_dir = (SCRIPT_DIR / args.output).resolve()
    if out_dir == SCRIPT_DIR or SCRIPT_DIR not in out_dir.parents:
        print(f"Folder output tidak valid: {out_dir}", file=sys.stderr)
        return 2

    if out_dir.exists():
        if (out_dir / ".obfuscated-output").is_file():
            print(f"Menghapus hasil sebelumnya: {out_dir}")
            shutil.rmtree(out_dir)
        elif not any(out_dir.iterdir()):
            out_dir.rmdir()  # folder kosong, aman dipakai
        else:
            print(f"Folder {out_dir} sudah ada dan bukan hasil script ini.\n"
                  "Pindahkan/hapus manual atau pakai --output lain.", file=sys.stderr)
            return 2

    seed = args.seed if args.seed is not None else random.SystemRandom().randint(1, 2**31 - 1)
    print(f"Seed: {seed}")
    print(f"Menyalin project ke {out_dir} ...")
    copy_project(SCRIPT_DIR, out_dir)
    # Penanda ditulis lebih dulu supaya folder hasil selalu aman ditimpa
    # walaupun proses berhenti karena error di tengah jalan.
    write_text(out_dir / ".obfuscated-output",
               "Folder ini dibuat oleh obfuscate.py dan aman dihapus.\n")
    patch_gradle_properties(out_dir)

    res_dir = out_dir / APP_RES
    found = collect_resources(res_dir)
    if not any(found.values()):
        print("Tidak ada resource yang ditemukan.", file=sys.stderr)
        return 1

    factory = NameFactory(seed, args.prefix, args.strings)
    mapping = build_mapping(found, factory, args.strings)
    print("Mengganti nama resource: " + ", ".join(
        f"{typ}={len(names)}" for typ, names in sorted(found.items()) if names
    ))

    # Ganti referensi di kode sumber.
    code_files = [
        p for p in (out_dir / "app/src").rglob("*")
        if p.is_file() and p.suffix in {".kt", ".java"}
    ]
    for p in code_files:
        text = read_text(p)
        new = replace_code(text, mapping)
        if new != text:
            write_text(p, new)

    # Ganti referensi + definisi di XML resource dan manifest.
    xml_files = list(res_dir.rglob("*.xml"))
    manifest = out_dir / MANIFEST
    if manifest.is_file():
        xml_files.append(manifest)
    for p in xml_files:
        text = read_text(p)
        new = replace_xml(text, mapping)
        if new != text:
            write_text(p, new)

    renamed = rename_files(res_dir, mapping)

    # Simpan mapping untuk debugging (tidak ikut masuk APK).
    mapping_path = out_dir / "obfuscation-map.json"
    write_text(mapping_path, json.dumps(
        {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "seed": seed,
            "prefix": args.prefix,
            "string_style": args.strings,
            "resources": {f"{t}.{n}": v for (t, n), v in sorted(mapping.items())},
        },
        ensure_ascii=False,
        indent=2,
    ))

    problems = check_leftovers(out_dir, mapping)
    if problems:
        print(f"PERINGATAN: {len(problems)} referensi lama tertinggal:", file=sys.stderr)
        for p in problems[:20]:
            print("  " + p, file=sys.stderr)
        return 1

    print(f"Selesai: {len(mapping)} resource diobfuscate, {renamed} file diganti nama.")
    print(f"Mapping: {mapping_path.relative_to(SCRIPT_DIR)}")
    # build-release.sh menyalakan signing dari env pribadi (~/.environment_variable.sh)
    # tanpa menyimpan kredensial di folder hasil.
    print(f"Build:   cd {args.output} && ./build-release.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
