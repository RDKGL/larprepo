#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Larp Linux [larp-nvidia] GitHub Release Builder (NVIDIA drivers & libs ONLY)
#
# Prepares a clean, NVIDIA-only pacman repository snapshot in:
#   larprepo/staging/release/
# containing ONLY:
#   1. Metapackages: nvidia580, nvidia470, nvidia390 (NO 340xx!)
#      (each auto-configures mkinitcpio MODULES, DRM modeset, Limine & pacman hook)
#   2. 21 verified prebuilt binary NVIDIA driver/library packages (580xx/470xx/390xx)
#   3. Pacman DB: larp-nvidia.db.tar.gz + real copy larp-nvidia.db,
#                 larp-nvidia.files.tar.gz + real copy larp-nvidia.files
#
# All regular Larp Linux packages stay in [larprepo] on main/$arch!
# ==============================================================================

if [[ "$EUID" -eq 0 ]]; then
    echo "Ошибка: запускайте от обычного пользователя (root не требуется)."
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
STAGE_DIR="$REPO_ROOT/staging/release"
CHAOTIC_CACHE="$REPO_ROOT/staging/chaotic-cache"
TAG="${1:-v1.0.0}"
REUSE_CACHE="${2:-}"

NVIDIA_METAPKGS=(nvidia580 nvidia470 nvidia390)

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

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR" "$CHAOTIC_CACHE"

echo "=== [1/4] Сборка метапакетов NVIDIA (nvidia580, nvidia470, nvidia390) ==="
for pkgname in "${NVIDIA_METAPKGS[@]}"; do
    pkgdir="$REPO_ROOT/pkgbuilds/$pkgname"
    echo "[larp-nvidia] Building $pkgname..."
    (
        cd "$pkgdir"
        rm -rf pkg src ./*.pkg.tar.*
        makepkg -df --noconfirm
        cp -f ./*.pkg.tar.* "$STAGE_DIR/"
        rm -rf pkg src ./*.pkg.tar.*
    )
done

echo ""
echo "=== [2/4] Подготовка 21 бинарного пакета NVIDIA (580xx/470xx/390xx) ==="
if [[ "$REUSE_CACHE" == "--reuse-cache" ]] && [[ "$(ls -1 "$CHAOTIC_CACHE"/*.pkg.tar.zst 2>/dev/null | wc -l)" -ge 21 ]]; then
    echo "[Chaotic-AUR] Использую уже скачанный кеш в $CHAOTIC_CACHE (--reuse-cache)."
else
    if ! pacman -Sl chaotic-aur >/dev/null 2>&1; then
        echo "Ошибка: на машине сопровождения не подключён [chaotic-aur] в /etc/pacman.conf."
        exit 1
    fi
    rm -rf "$CHAOTIC_CACHE"
    mkdir -p "$CHAOTIC_CACHE"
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
fi

cp -f "$CHAOTIC_CACHE"/*.pkg.tar.zst "$STAGE_DIR/"

REPO_ADD_ARGS=()
if [[ -n "${LARP_GPG_KEY:-}" ]]; then
    echo "[GPG] Подписываю пакеты ключом $LARP_GPG_KEY..."
    for pkg in "$STAGE_DIR"/*.pkg.tar.zst; do
        gpg --batch --yes --detach-sign --use-agent -u "$LARP_GPG_KEY" "$pkg"
    done
    REPO_ADD_ARGS+=(-s -k "$LARP_GPG_KEY")
fi

echo ""
echo "=== [3/4] Обновление единой базы x86_64/larprepo.db (обычные пакеты + 24 пакета NVIDIA) ==="
X86_DIR="$REPO_ROOT/x86_64"
rm -f "$X86_DIR"/larprepo.db* "$X86_DIR"/larprepo.files*
repo-add "${REPO_ADD_ARGS[@]}" "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR"/*.pkg.tar.zst "$STAGE_DIR"/*.pkg.tar.zst

rm -f "$X86_DIR/larprepo.db" "$X86_DIR/larprepo.files"
cp -f "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR/larprepo.db"
cp -f "$X86_DIR/larprepo.files.tar.gz" "$X86_DIR/larprepo.files"

echo ""
echo "=== [4/4] Проверка целостности снимка (единая larprepo.db <-> x86_64 + staging/release) ==="
python3 - "$X86_DIR" "$STAGE_DIR" <<'PY'
import sys, tarfile
from pathlib import Path

x86 = Path(sys.argv[1])
stage = Path(sys.argv[2])
db_path = x86 / "larprepo.db.tar.gz"
assert db_path.is_file(), "larprepo.db.tar.gz missing!"
assert (x86 / "larprepo.db").is_file() and not (x86 / "larprepo.db").is_symlink()

referenced = []
with tarfile.open(db_path, "r:gz") as tf:
    for m in tf.getmembers():
        if m.name.endswith("/desc"):
            lines = tf.extractfile(m).read().decode("utf-8").splitlines()
            for i, line in enumerate(lines):
                if line.strip() == "%FILENAME%" and i + 1 < len(lines):
                    referenced.append(lines[i + 1].strip())

missing = [f for f in referenced if not (x86 / f).is_file() and not (stage / f).is_file()]
assert not missing, f"Missing assets: {missing}"
assert len(referenced) == len(set(referenced)), "Duplicate filenames in DB!"
assert not [p.name for p in stage.iterdir() if p.is_symlink()], "Symlinks found in release dir!"
print(f"VERIFICATION PASSED: {len(referenced)} total packages in unified larprepo.db ({len(list(stage.glob('*.pkg.tar.zst')))} NVIDIA-only files in Release)!")
PY

NOTES_FILE="$REPO_ROOT/staging/RELEASE_NOTES.md"
cat > "$NOTES_FILE" <<'EOF'
# LarpRepo NVIDIA Drivers Release (`580xx`, `470xx`, `390xx`)

Этот GitHub Release содержит **только драйверы и библиотеки NVIDIA** (без `340xx`, без AUR и без Chaotic-AUR).
Все остальные пакеты Larp Linux и единая база `larprepo.db` находятся в ветке `main/x86_64`.

## Подключение единого `[larprepo]` (`/etc/pacman.conf`)

```ini
[larprepo]
SigLevel = Optional TrustAll
Server = https://raw.githubusercontent.com/RDKGL/larprepo/main/$arch
Server = https://github.com/RDKGL/larprepo/releases/latest/download
```

## Установка одной командой (модули `mkinitcpio` и `nvidia_drm.modeset=1` настраиваются сами)

- **Maxwell / Pascal / Volta (GTX 750 / 900 / 1000 / MX100-300):** `sudo pacman -S nvidia580`
- **Kepler (GeForce 600 / 700 / GTX 670MX / 800M):** `sudo pacman -S nvidia470`
- **Fermi (GeForce 400 / 500 / 600M / GT 820M):** `sudo pacman -S nvidia390`
EOF

echo ""
echo "Release-файлы (ТОЛЬКО NVIDIA) готовы в: $STAGE_DIR"
ls -lh "$STAGE_DIR"
