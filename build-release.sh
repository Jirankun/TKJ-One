#!/usr/bin/env bash
#
# Build APK release dengan signing dari environment pribadi.
#
# Kredensial TIDAK disimpan di repo. Script ini hanya memanggil
# ~/.environment_variable.sh (bisa diganti lewat TKJONE_ENV_FILE),
# lalu menjalankan `./gradlew assembleRelease` di folder tempat script ini
# berada — jadi otomatis benar baik di root project maupun di public/.
#
# Pakai:
#   ./build-release.sh
#   cd public && ./build-release.sh
#   ./build-release.sh -x lintVitalRelease
#
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${TKJONE_ENV_FILE:-$HOME/.environment_variable.sh}"

if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    . "$ENV_FILE"
fi

missing=()
for name in SIGN_KEY SIGN_STORE_PASS SIGN_ALIAS SIGN_KEY_PASS; do
    if [[ -z "${!name:-}" ]]; then
        missing+=("$name")
    fi
done

if (( ${#missing[@]} > 0 )); then
    printf 'Signing belum lengkap. Variabel kosong: %s\n' "${missing[*]}" >&2
    printf 'Sumber yang dibaca: %s\n' "$ENV_FILE" >&2
    printf 'Isi variabel itu di file tersebut (export ...), atau arahkan\n' >&2
    printf 'TKJONE_ENV_FILE ke file lain. Di CI, cukup sediakan sebagai secret.\n' >&2
    exit 1
fi

if [[ ! -f "$SIGN_KEY" ]]; then
    printf 'Keystore SIGN_KEY tidak ditemukan. Cek nilainya di %s.\n' "$ENV_FILE" >&2
    exit 1
fi

cd "$SCRIPT_DIR"
printf 'Build release (signed) di %s\n' "$SCRIPT_DIR"
exec ./gradlew assembleRelease "$@"
