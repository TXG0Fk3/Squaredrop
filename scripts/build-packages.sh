#!/usr/bin/env bash
set -euo pipefail

VERSION="${VERSION:?VERSION env var required (e.g. v2026.1225.1)}"
CLEAN_VERSION="${CLEAN_VERSION:?CLEAN_VERSION env var required (e.g. 2026.1225.1)}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST="$ROOT/dist"
rm -rf "$DIST"
mkdir -p "$DIST"

# 1. Standalone executable (with stamped release version)
sed "s/^__version__ = \".*\"/__version__ = \"${CLEAN_VERSION}\"/" \
  "$ROOT/src/squaredrop.py" > "$DIST/squaredrop"
chmod +x "$DIST/squaredrop"

# 2. Tarball archive
TAR_DIR="$DIST/squaredrop-${VERSION}-linux"
mkdir -p "$TAR_DIR"
cp "$DIST/squaredrop" "$TAR_DIR/squaredrop"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.desktop" "$TAR_DIR/"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.svg" "$TAR_DIR/"
cp "$ROOT/LICENSE" "$ROOT/README.md" "$TAR_DIR/"
cat > "$TAR_DIR/install.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
install -Dm755 squaredrop /usr/local/bin/squaredrop
install -Dm644 dev.txg0fk3.Squaredrop.desktop /usr/local/share/applications/dev.txg0fk3.Squaredrop.desktop
install -Dm644 dev.txg0fk3.Squaredrop.svg /usr/local/share/icons/hicolor/scalable/apps/dev.txg0fk3.Squaredrop.svg
EOF
chmod +x "$TAR_DIR/install.sh"
tar -C "$DIST" -czf "$DIST/squaredrop-${VERSION}-linux.tar.gz" "squaredrop-${VERSION}-linux"
rm -rf "$TAR_DIR"

# 3. Debian package (.deb)
DEB_DIR="$DIST/deb-build"
mkdir -p "$DEB_DIR/DEBIAN" \
  "$DEB_DIR/usr/bin" \
  "$DEB_DIR/usr/share/applications" \
  "$DEB_DIR/usr/share/icons/hicolor/scalable/apps"
cp "$DIST/squaredrop" "$DEB_DIR/usr/bin/squaredrop"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.desktop" "$DEB_DIR/usr/share/applications/"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.svg" "$DEB_DIR/usr/share/icons/hicolor/scalable/apps/"
cat > "$DEB_DIR/DEBIAN/control" <<EOF
Package: squaredrop
Version: ${CLEAN_VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-4.0, wl-clipboard, xdg-utils
Recommends: ffmpegthumbnailer, libnotify-bin
Maintainer: TXG0Fk3 <txg0fk3@proton.me>
Homepage: https://github.com/TXG0Fk3/Squaredrop
Description: Monosquare floating drag-and-drop staging shelf for Wayland
 Squaredrop is a GTK4 floating staging shelf for dragging files, clipboard
 items, and browser images across Wayland workspaces.
EOF
dpkg-deb --build --root-owner-group "$DEB_DIR" "$DIST/squaredrop_${CLEAN_VERSION}_all.deb"
rm -rf "$DEB_DIR"

# 4. Arch Linux package (.pkg.tar.zst)
ARCH_DIR="$DIST/arch-build"
mkdir -p "$ARCH_DIR"
cp "$DIST/squaredrop" "$ARCH_DIR/squaredrop"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.desktop" "$ARCH_DIR/"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.svg" "$ARCH_DIR/"
cp "$ROOT/LICENSE" "$ARCH_DIR/"
cat > "$ARCH_DIR/PKGBUILD" <<EOF
pkgname=squaredrop
pkgver=${CLEAN_VERSION}
pkgrel=1
pkgdesc="Monosquare floating drag-and-drop staging shelf for Wayland"
arch=('any')
url="https://github.com/TXG0Fk3/Squaredrop"
license=('MIT')
depends=('python' 'python-gobject' 'gtk4' 'wl-clipboard' 'xdg-utils')
optdepends=('ffmpegthumbnailer: video thumbnails' 'libnotify: desktop notifications')
source=('squaredrop' 'dev.txg0fk3.Squaredrop.desktop' 'dev.txg0fk3.Squaredrop.svg' 'LICENSE')
sha256sums=('SKIP' 'SKIP' 'SKIP' 'SKIP')

package() {
  install -Dm755 "\$srcdir/squaredrop" "\$pkgdir/usr/bin/squaredrop"
  install -Dm644 "\$srcdir/dev.txg0fk3.Squaredrop.desktop" "\$pkgdir/usr/share/applications/dev.txg0fk3.Squaredrop.desktop"
  install -Dm644 "\$srcdir/dev.txg0fk3.Squaredrop.svg" "\$pkgdir/usr/share/icons/hicolor/scalable/apps/dev.txg0fk3.Squaredrop.svg"
  install -Dm644 "\$srcdir/LICENSE" "\$pkgdir/usr/share/licenses/squaredrop/LICENSE"
}
EOF
chown -R user:wheel "$ARCH_DIR"
su -s /bin/bash user -c "cd '$ARCH_DIR' && makepkg -f -d --noconfirm"
cp "$ARCH_DIR"/squaredrop-*.pkg.tar.zst "$DIST/"
rm -rf "$ARCH_DIR"

# 5. RPM package (.rpm)
RPM_TOP="$DIST/rpm-build"
mkdir -p "$RPM_TOP"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
cp "$DIST/squaredrop" "$RPM_TOP/SOURCES/"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.desktop" "$RPM_TOP/SOURCES/"
cp "$ROOT/assets/dev.txg0fk3.Squaredrop.svg" "$RPM_TOP/SOURCES/"
cp "$ROOT/LICENSE" "$RPM_TOP/SOURCES/"
cat > "$RPM_TOP/SPECS/squaredrop.spec" <<EOF
Name:           squaredrop
Version:        ${CLEAN_VERSION}
Release:        1
Summary:        Monosquare floating drag-and-drop staging shelf for Wayland
License:        MIT
URL:            https://github.com/TXG0Fk3/Squaredrop
BuildArch:      noarch
Requires:       python3, python3-gobject, gtk4, wl-clipboard, xdg-utils
Source0:        squaredrop
Source1:        dev.txg0fk3.Squaredrop.desktop
Source2:        dev.txg0fk3.Squaredrop.svg
Source3:        LICENSE

%description
Monosquare floating drag-and-drop staging shelf for Wayland.

%install
install -Dm755 %{SOURCE0} %{buildroot}%{_bindir}/squaredrop
install -Dm644 %{SOURCE1} %{buildroot}%{_datadir}/applications/dev.txg0fk3.Squaredrop.desktop
install -Dm644 %{SOURCE2} %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/dev.txg0fk3.Squaredrop.svg
install -Dm644 %{SOURCE3} %{buildroot}%{_licensedir}/squaredrop/LICENSE

%files
%{_bindir}/squaredrop
%{_datadir}/applications/dev.txg0fk3.Squaredrop.desktop
%{_datadir}/icons/hicolor/scalable/apps/dev.txg0fk3.Squaredrop.svg
%{_licensedir}/squaredrop/LICENSE
EOF
rpmbuild --define "_topdir $RPM_TOP" -bb "$RPM_TOP/SPECS/squaredrop.spec"
cp "$RPM_TOP"/RPMS/noarch/squaredrop-*.rpm "$DIST/"
rm -rf "$RPM_TOP"

# 6. Checksums
(cd "$DIST" && sha256sum squaredrop squaredrop-* squaredrop_* > SHA256SUMS.txt)
ls -la "$DIST"
