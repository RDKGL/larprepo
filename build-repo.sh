#!/usr/bin/env bash
set -euo pipefail

# Build all packages in pkgbuilds/ and regenerate the x86_64 pacman repo for GitHub Raw hosting
if [[ "$EUID" -eq 0 ]]; then
    echo "Ошибка: makepkg нельзя запускать от root. Запустите от обычного пользователя."
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PROJECT_ROOT="$(dirname "$REPO_ROOT")"
X86_DIR="$REPO_ROOT/x86_64"
mkdir -p "$X86_DIR"

# Auto-sync latest larpinstaller & scripts into PKGBUILD files/ before building
if [[ -d "$PROJECT_ROOT/larpinstaller" && -d "$REPO_ROOT/pkgbuilds/larpinstaller/files" ]]; then
    rm -rf "$REPO_ROOT/pkgbuilds/larpinstaller/files/larpinstaller"
    cp -r "$PROJECT_ROOT/larpinstaller" "$REPO_ROOT/pkgbuilds/larpinstaller/files/larpinstaller"
    find "$REPO_ROOT/pkgbuilds/larpinstaller/files/larpinstaller" -type d -name "__pycache__" -exec rm -rf {} +
    cp -f "$PROJECT_ROOT/bin/larpinstaller" "$REPO_ROOT/pkgbuilds/larpinstaller/files/bin/larpinstaller"
    cp -f "$PROJECT_ROOT/bin/larp-live-menu" "$REPO_ROOT/pkgbuilds/larpinstaller/files/bin/larp-live-menu"
fi
if [[ -f "$PROJECT_ROOT/bin/larp-gaming" && -d "$REPO_ROOT/pkgbuilds/larp-gaming/files" ]]; then
    cp -f "$PROJECT_ROOT/bin/larp-gaming" "$REPO_ROOT/pkgbuilds/larp-gaming/files/larp-gaming"
fi
if [[ -f "$PROJECT_ROOT/bin/larp-drivers" && -d "$REPO_ROOT/pkgbuilds/larp-drivers" ]]; then
    mkdir -p "$REPO_ROOT/pkgbuilds/larp-drivers/files/bin" \
             "$REPO_ROOT/pkgbuilds/larp-drivers/files/larpinstaller/lib"
    chmod +x "$PROJECT_ROOT/bin/larp-drivers"
    cp -f "$PROJECT_ROOT/bin/larp-drivers" "$REPO_ROOT/pkgbuilds/larp-drivers/files/bin/larp-drivers"
    cp -f "$PROJECT_ROOT/larpinstaller/__init__.py" "$REPO_ROOT/pkgbuilds/larp-drivers/files/larpinstaller/__init__.py"
    cp -f "$PROJECT_ROOT/larpinstaller/lib/__init__.py" "$REPO_ROOT/pkgbuilds/larp-drivers/files/larpinstaller/lib/__init__.py"
    cp -f "$PROJECT_ROOT/larpinstaller/lib/sys_utils.py" "$REPO_ROOT/pkgbuilds/larp-drivers/files/larpinstaller/lib/sys_utils.py"
    cp -f "$PROJECT_ROOT/larpinstaller/lib/gpu.py" "$REPO_ROOT/pkgbuilds/larp-drivers/files/larpinstaller/lib/gpu.py"
fi

if [[ -d "$PROJECT_ROOT/wallpapers" && -d "$REPO_ROOT/pkgbuilds/larp-wallpapers" ]]; then
    rm -rf "$REPO_ROOT/pkgbuilds/larp-wallpapers/files"
    mkdir -p "$REPO_ROOT/pkgbuilds/larp-wallpapers/files"
    cp -f "$PROJECT_ROOT/wallpapers/"* "$REPO_ROOT/pkgbuilds/larp-wallpapers/files/" 2>/dev/null || true
fi

for pkgdir in "$REPO_ROOT"/pkgbuilds/*; do
    [[ -f "$pkgdir/PKGBUILD" ]] || continue
    pkgname="$(basename "$pkgdir")"
    echo "[larprepo] Building $pkgname..."
    rm -f "$X86_DIR/${pkgname}"-*.pkg.tar.*
    (
        cd "$pkgdir"
        rm -rf pkg src ./*.pkg.tar.*
        makepkg -df --noconfirm
        cp -f ./*.pkg.tar.* "$X86_DIR/"
        rm -rf pkg src ./*.pkg.tar.*
    )
done

echo "[larprepo] Updating pacman repository database..."
rm -f "$X86_DIR"/larprepo.db* "$X86_DIR"/larprepo.files*
repo-add "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR"/*.pkg.tar.*

# IMPORTANT for GitHub Raw hosting:
# raw.githubusercontent.com serves symlinks as plain text, so replace .db/.files symlinks with real copies!
rm -f "$X86_DIR/larprepo.db" "$X86_DIR/larprepo.files"
cp "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR/larprepo.db"
cp "$X86_DIR/larprepo.files.tar.gz" "$X86_DIR/larprepo.files"

echo ""
echo "[larprepo] Done! Ready to git commit & push:"
ls -lh "$X86_DIR"
