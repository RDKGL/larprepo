#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# LarpRepo GitHub Release Snapshot Builder (Maintainer-only script)
#
# Prepares a complete, self-consistent pacman repository snapshot in:
#   larprepo/staging/release/
# containing:
#   1. All native LarpRepo packages (larpinstaller, larp-drivers, larp-wallpapers,
#      larp-gaming, larp-update, larp-sddm-theme, all 6 WM configs, paru-bin)
#   2. LarpRepo NVIDIA metapackages: nvidia580, nvidia470, nvidia390 (NO 340xx!)
#   3. Verified prebuilt binary NVIDIA packages fetched from Chaotic-AUR
#      (maintainer host ONLY — end users NEVER need Chaotic-AUR or AUR!)
#   4. Full pacman database (larprepo.db.tar.gz + real copy larprepo.db,
#      larprepo.files.tar.gz + real copy larprepo.files)
#   5. Optional GPG signatures if LARP_GPG_KEY=<KEY_ID> is exported
#
# IMPORTANT: This script NEVER publishes a GitHub Release automatically.
# Review the output and run the printed `gh release create` command manually.
# ==============================================================================

if [[ "$EUID" -eq 0 ]]; then
    echo "Ошибка: запускайте от обычного пользователя (root не требуется)."
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
X86_DIR="$REPO_ROOT/x86_64"
STAGE_DIR="$REPO_ROOT/staging/release"
CHAOTIC_CACHE="$REPO_ROOT/staging/chaotic-cache"
TAG="${1:-v1.0.0}"
SKIP_BUILD="${2:-}"

# Verified Chaotic-AUR package names for 580xx, 470xx, 390xx (340xx intentionally excluded)
NVIDIA_CHAOTIC_PKGS=(
    # 580xx (Maxwell / Pascal / Volta)
    chaotic-aur/nvidia-580xx-dkms
    chaotic-aur/nvidia-580xx-utils
    chaotic-aur/opencl-nvidia-580xx
    chaotic-aur/lib32-nvidia-580xx-utils
    chaotic-aur/lib32-opencl-nvidia-580xx
    chaotic-aur/nvidia-580xx-settings
    chaotic-aur/libxnvctrl-580xx
    # 470xx (Kepler)
    chaotic-aur/nvidia-470xx-dkms
    chaotic-aur/nvidia-470xx-utils
    chaotic-aur/opencl-nvidia-470xx
    chaotic-aur/lib32-nvidia-470xx-utils
    chaotic-aur/lib32-opencl-nvidia-470xx
    chaotic-aur/nvidia-470xx-settings
    chaotic-aur/libxnvctrl-470xx
    # 390xx (Fermi)
    chaotic-aur/nvidia-390xx-dkms
    chaotic-aur/nvidia-390xx-utils
    chaotic-aur/opencl-nvidia-390xx
    chaotic-aur/lib32-nvidia-390xx-utils
    chaotic-aur/lib32-opencl-nvidia-390xx
    chaotic-aur/nvidia-390xx-settings
    chaotic-aur/libxnvctrl-390xx
)

if [[ "$SKIP_BUILD" != "--skip-build" ]]; then
    echo "=== [1/5] Сборка всех локальных пакетов LarpRepo (build-repo.sh) ==="
    "$REPO_ROOT/build-repo.sh"
else
    echo "=== [1/5] Использую уже собранные локальные пакеты из $X86_DIR (--skip-build) ==="
fi

echo ""
echo "=== [2/5] Скачивание готовых бинарных пакетов NVIDIA (580xx/470xx/390xx) из Chaotic-AUR ==="
if ! pacman -Sl chaotic-aur >/dev/null 2>&1; then
    echo "Ошибка: на машине сопровождения не подключён [chaotic-aur] в /etc/pacman.conf."
    exit 1
fi

rm -rf "$STAGE_DIR" "$CHAOTIC_CACHE"
mkdir -p "$STAGE_DIR" "$CHAOTIC_CACHE"

echo "[Chaotic-AUR] Получаю прямые ссылки на 21 пакет через pacman -Sp..."
mapfile -t PKG_URLS < <(pacman -Sp "${NVIDIA_CHAOTIC_PKGS[@]}")
if [[ "${#PKG_URLS[@]}" -ne "${#NVIDIA_CHAOTIC_PKGS[@]}" ]]; then
    echo "Ошибка: ожидалось ${#NVIDIA_CHAOTIC_PKGS[@]} URL, получено ${#PKG_URLS[@]}."
    exit 1
fi

for url in "${PKG_URLS[@]}"; do
    fname="$(basename "$url")"
    echo "  -> Скачиваю $fname..."
    curl -fL --retry 3 --retry-delay 2 -o "$CHAOTIC_CACHE/$fname" "$url"
done

echo ""
echo "=== [3/5] Формирование полного снимка Release assets в $STAGE_DIR ==="
cp -f "$X86_DIR"/*.pkg.tar.zst "$STAGE_DIR/"
cp -f "$CHAOTIC_CACHE"/*.pkg.tar.zst "$STAGE_DIR/"

# Optional GPG signing (set LARP_GPG_KEY=<fingerprint> to sign every package & DB)
REPO_ADD_ARGS=()
if [[ -n "${LARP_GPG_KEY:-}" ]]; then
    echo "[GPG] Подписываю пакеты ключом $LARP_GPG_KEY..."
    for pkg in "$STAGE_DIR"/*.pkg.tar.zst; do
        gpg --batch --yes --detach-sign --use-agent -u "$LARP_GPG_KEY" "$pkg"
    done
    REPO_ADD_ARGS+=(-s -k "$LARP_GPG_KEY")
else
    echo "[GPG] LARP_GPG_KEY не задан — пакеты собраны без GPG-подписи (SigLevel = Optional TrustAll)."
fi

echo ""
echo "=== [4/5] Генерация единой базы larprepo.db и larprepo.files ==="
repo-add "${REPO_ADD_ARGS[@]}" "$STAGE_DIR/larprepo.db.tar.gz" "$STAGE_DIR"/*.pkg.tar.zst

# Replace symlinks with real file copies (GitHub Releases requires real files!)
rm -f "$STAGE_DIR/larprepo.db" "$STAGE_DIR/larprepo.files"
cp -f "$STAGE_DIR/larprepo.db.tar.gz" "$STAGE_DIR/larprepo.db"
cp -f "$STAGE_DIR/larprepo.files.tar.gz" "$STAGE_DIR/larprepo.files"
if [[ -f "$STAGE_DIR/larprepo.db.tar.gz.sig" ]]; then
    cp -f "$STAGE_DIR/larprepo.db.tar.gz.sig" "$STAGE_DIR/larprepo.db.sig"
fi
if [[ -f "$STAGE_DIR/larprepo.files.tar.gz.sig" ]]; then
    cp -f "$STAGE_DIR/larprepo.files.tar.gz.sig" "$STAGE_DIR/larprepo.files.sig"
fi

echo ""
echo "=== [5/5] Проверка целостности снимка (DB <-> assets) ==="
python3 - "$STAGE_DIR" <<'PY'
import os, sys, tarfile
from pathlib import Path

stage = Path(sys.argv[1])
db_path = stage / "larprepo.db.tar.gz"
assert db_path.is_file(), "larprepo.db.tar.gz missing!"
assert (stage / "larprepo.db").is_file() and not (stage / "larprepo.db").is_symlink(), "larprepo.db must be a real file!"

referenced = []
with tarfile.open(db_path, "r:gz") as tf:
    for m in tf.getmembers():
        if m.name.endswith("/desc"):
            data = tf.extractfile(m).read().decode("utf-8")
            lines = data.splitlines()
            for i, line in enumerate(lines):
                if line.strip() == "%FILENAME%" and i + 1 < len(lines):
                    referenced.append(lines[i + 1].strip())

missing = [f for f in referenced if not (stage / f).is_file()]
dups = len(referenced) != len(set(referenced))
print(f"Packages in larprepo.db: {len(referenced)}")
if missing:
    print("ERROR: Missing assets referenced by DB:", missing)
    sys.exit(1)
if dups:
    print("ERROR: Duplicate filenames in DB!")
    sys.exit(1)

# Verify no symlinks remain in staging/release
symlinks = [p.name for p in stage.iterdir() if p.is_symlink()]
if symlinks:
    print("ERROR: Symlinks found in release dir:", symlinks)
    sys.exit(1)

print("VERIFICATION PASSED: Every package in larprepo.db exists as a real unique asset!")
PY

# Generate clean release notes file
NOTES_FILE="$REPO_ROOT/staging/RELEASE_NOTES.md"
cat > "$NOTES_FILE" <<EOF
# LarpRepo $TAG — Larp Linux Packages & NVIDIA Drivers

Полный снимок pacman-репозитория **LarpRepo** (`larprepo.db` + все пакеты).

## Подключение репозитория (`/etc/pacman.conf`)

\`\`\`ini
[larprepo]
SigLevel = Optional TrustAll
Server = https://github.com/RDKGL/larprepo/releases/latest/download
\`\`\`

## Установка драйверов NVIDIA (без AUR и Chaotic-AUR)

- **Maxwell / Pascal / Volta (GTX 750 / 900 / 1000 / MX100-300):** \`sudo pacman -S nvidia580\`
- **Kepler (GeForce 600 / 700 / 670MX / 800M):** \`sudo pacman -S nvidia470\`
- **Fermi (GeForce 400 / 500 / 600M / 820M):** \`sudo pacman -S nvidia390\`

## Обои и утилиты

- \`sudo pacman -S larp-wallpapers\` — коллекция обоев Larp Linux
- \`sudo pacman -S larp-drivers\` — автоопределение и настройка видеодрайверов
- \`sudo pacman -S larp-gaming\` — игровой набор (Steam, MangoHud, GameMode, Wine, Lutris)
- \`sudo pacman -S larp-update\` — проверка системы и обновлений
EOF

echo ""
echo "========================================================================"
echo "Снимок готов в: $STAGE_DIR"
ls -lh "$STAGE_DIR"
echo ""
echo "Чтобы опубликовать GitHub Release (запускай вручную, когда будешь готов):"
echo "  gh release create $TAG $STAGE_DIR/* \\"
echo "    --repo RDKGL/larprepo \\"
echo "    --title \"LarpRepo $TAG · NVIDIA Drivers & Wallpapers\" \\"
echo "    --notes-file \"$NOTES_FILE\" \\"
echo "    --latest"
echo "========================================================================"
