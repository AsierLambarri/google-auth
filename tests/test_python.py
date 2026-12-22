#!/usr/bin/env python3
"""Tests for shared Python core, CLI bridge, KDE metadata/XML, and cross-language QR roundtrips."""

import io
import json
import py_compile
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_DIR / 'shared'))

# If running against installed GNOME vendor dir, expose it so zxingcpp/segno can be tested without extra installs
INSTALLED_VENDOR = Path.home() / '.local/share/gnome-shell/extensions/google-authenticator@asier/helper/vendor'
if INSTALLED_VENDOR.is_dir():
    sys.path.insert(0, str(INSTALLED_VENDOR))

import otp_core  # noqa: E402


def test_rfc_vectors():
    secret_sha1 = b'12345678901234567890'
    rfc4226 = [
        '755224', '287082', '359152', '969429', '338314',
        '254676', '287922', '162583', '399871', '520489',
    ]
    for counter, expected in enumerate(rfc4226):
        assert otp_core.generate_hotp(secret_sha1, counter, 6, 'SHA1') == expected

    secret_sha256 = b'12345678901234567890123456789012'
    secret_sha512 = b'1234567890123456789012345678901234567890123456789012345678901234'
    rfc6238 = [
        (59, '94287082', '46119246', '90693936'),
        (1111111109, '07081804', '68084774', '25091201'),
        (1111111111, '14050471', '67062674', '99943326'),
        (1234567890, '89005924', '91819424', '93441116'),
        (2000000000, '69279037', '90698825', '38618901'),
        (20000000000, '65353130', '77737706', '47863826'),
    ]
    for ts, e1, e256, e512 in rfc6238:
        assert otp_core.generate_totp(secret_sha1, 30, 8, 'SHA1', now_sec=ts) == e1
        assert otp_core.generate_totp(secret_sha256, 30, 8, 'SHA256', now_sec=ts) == e256
        assert otp_core.generate_totp(secret_sha512, 30, 8, 'SHA512', now_sec=ts) == e512
    print('PASS: Shared Python RFC 4226 & RFC 6238 vectors')


def test_cross_language_qr_roundtrip():
    from PIL import Image

    proc = subprocess.run(
        ['gjs', '-m', str(REPO_DIR / 'tests' / 'test_gjs.mjs'), '--emit-uris'],
        capture_output=True,
        text=True,
        check=True,
    )
    combined = (proc.stdout or '') + '\n' + (proc.stderr or '')
    uris_line = next(line for line in combined.splitlines() if 'URIS_JSON=' in line)
    gjs_uris = json.loads(uris_line.split('URIS_JSON=', 1)[1])
    assert len(gjs_uris) == 3

    collector = otp_core.ImportCollector()
    for idx, uri in enumerate(gjs_uris):
        png_bytes = otp_core.render_qr_png_bytes(uri, scale=6, border=4)
        with Image.open(io.BytesIO(png_bytes)) as img:
            decoded_texts = otp_core.decode_qr_from_pil(img.convert('RGB'))
        assert decoded_texts == [uri]
        info = collector.add_uri(decoded_texts[0])
        assert info['status'] == 'ok'
        assert info['batchComplete'] == (idx == 2)

    assert len(collector.accounts) == 23
    print('PASS: Cross-language GJS <-> QR PNG (segno/zxing-cpp) <-> Python multi-batch migration roundtrip')


def test_kde_plasmoid_packaging_and_python_compile():
    # Validate KDE Plasma 6 metadata.json
    meta = json.loads((REPO_DIR / 'kde/plasmoid/metadata.json').read_text(encoding='utf-8'))
    assert meta['KPackageStructure'] == 'Plasma/Applet'
    assert meta['X-Plasma-API-Minimum-Version'] == '6.0'
    assert meta['X-Plasma-NotificationArea'] == 'true'
    assert meta['KPlugin']['Id'] == 'org.asier.googleauthenticator'

    # Validate KConfigXT XML
    ET.parse(REPO_DIR / 'kde/plasmoid/contents/config/main.xml')

    # Validate GNOME GSettings XML
    ET.parse(REPO_DIR / 'gnome/schemas/org.gnome.shell.extensions.google-authenticator.gschema.xml')

    # Compile all Python scripts cleanly (syntax check across shared, GNOME, and KDE Qt6 helpers)
    for py_file in [
        REPO_DIR / 'shared/otp_core.py',
        REPO_DIR / 'shared/cli.py',
        REPO_DIR / 'gnome/helper/gauth_helper.py',
        REPO_DIR / 'kde/helper/gauth_helper_qt.py',
    ]:
        py_compile.compile(str(py_file), doraise=True)

    # Smoke-test shared/cli.py revision & load commands
    res = subprocess.run(
        [sys.executable, str(REPO_DIR / 'shared/cli.py'), 'revision'],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(res.stdout)
    assert payload['ok'] is True
    print('PASS: KDE metadata/KConfigXT XML, Python syntax (GNOME + Qt6 KDE), and shared CLI bridge')


if __name__ == '__main__':
    test_rfc_vectors()
    test_cross_language_qr_roundtrip()
    test_kde_plasmoid_packaging_and_python_compile()
    print('ALL PYTHON + CROSS-DESKTOP TESTS PASSED!')
