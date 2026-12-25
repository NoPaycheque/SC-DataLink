#!/usr/bin/env bash
# UNSUPPORTED: an experimental native Linux build, for people who want to try. See docs/linux.md.
#
# Star Citizen itself isn't a Linux game: it runs inside a Wine / Proton prefix. SC DataLink publishes no Linux build
# and doesn't install anything into your prefix. This script builds dist/SCDataLink-x86_64.AppImage from the source
# code; nobody checks that it still builds, so it may not.
#
#   ./build.sh
#
# Needs: python3 (3.10+) with venv and tkinter (Debian/Ubuntu: sudo apt install python3-venv python3-tk),
#        curl, and either FUSE or APPIMAGE_EXTRACT_AND_RUN=1 for appimagetool.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
PY="${PYTHON:-python3}"
VERSION="$("$PY" -c 'import re; print(re.search(r"__version__ = \"([^\"]+)\"", open("app/__init__.py").read()).group(1))')"
echo "== SC DataLink $VERSION"

"$PY" -m venv .venv-linux
# shellcheck disable=SC1091
. .venv-linux/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt pyinstaller

echo "== tests"
python -m unittest discover -s tests -t . -q

echo "== PyInstaller"
rm -rf build/linux dist/SCDataLink dist/SCDataLink-x86_64.AppImage
python -m PyInstaller --noconfirm --clean --onedir --windowed --name SCDataLink \
  --workpath build/linux --distpath build/linux/dist --specpath build/linux \
  --add-data "$ROOT/app/static:app/static" \
  --add-data "$ROOT/app/data:app/data" \
  --add-data "$ROOT/app/sctelemetry:app/sctelemetry" \
  --add-data "$ROOT/LICENSE:." --add-data "$ROOT/NOTICE:." --add-data "$ROOT/THIRD-PARTY-NOTICES.md:." \
  --hidden-import psutil --hidden-import mss --hidden-import websocket --hidden-import grpc --hidden-import segno --hidden-import app.sctelemetry.api_pb2 \
  run.py

echo "== AppDir"
APPDIR=build/linux/AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$APPDIR/usr/share/applications"
cp -a build/linux/dist/SCDataLink/. "$APPDIR/usr/bin/"
cp branding/sc-datalink-256.png "$APPDIR/sc-datalink.png"
cp branding/sc-datalink-256.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/sc-datalink.png"
cp packaging/linux/sc-datalink.desktop "$APPDIR/sc-datalink.desktop"
cp packaging/linux/sc-datalink.desktop "$APPDIR/usr/share/applications/sc-datalink.desktop"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/SCDataLink" "$@"
EOF
chmod +x "$APPDIR/AppRun"

echo "== appimagetool"
TOOL=build/linux/appimagetool-x86_64.AppImage
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
mkdir -p dist
ARCH=x86_64 VERSION="$VERSION" "$TOOL" --no-appstream "$APPDIR" dist/SCDataLink-x86_64.AppImage
echo "== built dist/SCDataLink-x86_64.AppImage"
