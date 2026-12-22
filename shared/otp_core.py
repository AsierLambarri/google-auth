"""Core OTP, Google Authenticator migration protobuf, QR, and Secret Service storage.

Works identically on:
  - GNOME (Ubuntu / Fedora Workstation / Arch) via libsecret (Secret-1) or secretstorage
  - KDE Plasma 6 (Fedora KDE / Kubuntu / Arch) via KWallet's org.freedesktop.secrets API
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import random
import re
import struct
import sys
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Support optional vendored pure/wheel deps placed alongside this module or in helper/vendor
_THIS_DIR = Path(__file__).resolve().parent
for _cand in (_THIS_DIR / 'vendor', _THIS_DIR.parent / 'helper' / 'vendor'):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

VAULT_SCHEMA_NAME = 'org.gnome.shell.extensions.google-authenticator.vault'
VAULT_ATTRIBUTES = {'vault': 'accounts-v1'}
VAULT_DBUS_ATTRIBUTES = {
    'xdg:schema': VAULT_SCHEMA_NAME,
    'vault': 'accounts-v1',
}
VAULT_LABEL = 'Google Authenticator Accounts (Desktop Extension)'


def _get_user_data_dir() -> Path:
    xdg = os.environ.get('XDG_DATA_HOME')
    if xdg:
        return Path(xdg)
    return Path.home() / '.local' / 'share'


STATE_DIR = _get_user_data_dir() / 'google-authenticator-gnome'
REVISION_PATH = STATE_DIR / 'revision'

ALGO_FROM_ENUM = {0: 'SHA1', 1: 'SHA1', 2: 'SHA256', 3: 'SHA512', 4: 'MD5'}
ALGO_TO_ENUM = {'SHA1': 1, 'SHA256': 2, 'SHA512': 3, 'MD5': 4}
DIGITS_FROM_ENUM = {0: 6, 1: 6, 2: 8}
DIGITS_TO_ENUM = {6: 1, 8: 2}
TYPE_FROM_ENUM = {0: 'totp', 1: 'hotp', 2: 'totp'}
TYPE_TO_ENUM = {'hotp': 1, 'totp': 2}

HASH_FUNCS = {
    'SHA1': hashlib.sha1,
    'SHA256': hashlib.sha256,
    'SHA512': hashlib.sha512,
    'MD5': hashlib.md5,
}


def clean_base32(text: str) -> str:
    return re.sub(r'[\s\-_]+', '', str(text or '').upper()).rstrip('=')


def base32_decode(text: str) -> bytes:
    cleaned = clean_base32(text)
    if not cleaned:
        raise ValueError('Secret key is empty')
    pad = (-len(cleaned)) % 8
    try:
        decoded = base64.b32decode(cleaned + ('=' * pad), casefold=True)
    except Exception as exc:
        raise ValueError(f'Invalid Base32 secret key: {exc}') from exc
    if not decoded:
        raise ValueError('Decoded secret key is empty')
    return decoded


def base32_encode(raw: bytes) -> str:
    return base64.b32encode(raw).decode('ascii').rstrip('=')


def generate_hotp(secret: str | bytes, counter: int, digits: int = 6, algorithm: str = 'SHA1') -> str:
    key = secret if isinstance(secret, (bytes, bytearray)) else base32_decode(secret)
    msg = struct.pack('>Q', max(0, int(counter)))
    hash_fn = HASH_FUNCS.get((algorithm or 'SHA1').upper(), hashlib.sha1)
    digest = hmac.new(key, msg, hash_fn).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def generate_totp(
    secret: str | bytes,
    period: int = 30,
    digits: int = 6,
    algorithm: str = 'SHA1',
    now_sec: float | None = None,
) -> str:
    t = time.time() if now_sec is None else now_sec
    p = period if period > 0 else 30
    return generate_hotp(secret, int(t // p), digits, algorithm)


def generate_account_code(account: dict[str, Any], now_sec: float | None = None) -> str:
    if account.get('type') == 'hotp':
        return generate_hotp(
            account['secret'],
            int(account.get('counter', 0)),
            int(account.get('digits', 6)),
            account.get('algorithm', 'SHA1'),
        )
    return generate_totp(
        account['secret'],
        int(account.get('period', 30)),
        int(account.get('digits', 6)),
        account.get('algorithm', 'SHA1'),
        now_sec=now_sec,
    )


def format_code(code: str) -> str:
    if len(code) == 6:
        return f'{code[:3]} {code[3:]}'
    if len(code) == 8:
        return f'{code[:4]} {code[4:]}'
    return code


def normalize_account(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError('Invalid account object')

    sec_val = raw.get('secret', '')
    if isinstance(sec_val, (bytes, bytearray)):
        secret = base32_encode(bytes(sec_val))
    else:
        secret = clean_base32(str(sec_val))
    base32_decode(secret)

    acc_type = 'hotp' if str(raw.get('type', 'totp')).lower() == 'hotp' else 'totp'
    raw_algo = str(raw.get('algorithm', 'SHA1')).upper()
    algorithm = raw_algo if raw_algo in HASH_FUNCS else 'SHA1'
    digits = 8 if int(raw.get('digits', 6) or 6) == 8 else 6
    period = max(1, int(raw.get('period', 30) or 30))
    counter = max(0, int(raw.get('counter', 0) or 0))

    issuer = str(raw.get('issuer', '') or '').strip()
    name = str(raw.get('name', '') or '').strip()

    if not issuer and ':' in name:
        prefix, rest = name.split(':', 1)
        if prefix.strip() and rest.strip():
            issuer = prefix.strip()
            name = rest.strip()
    elif issuer and name.lower().startswith(f'{issuer.lower()}:'):
        stripped = name[len(issuer) + 1:].strip()
        if stripped:
            name = stripped

    if not name and issuer:
        name = issuer
        issuer = ''
    elif not name and not issuer:
        name = 'Account'

    return {
        'id': str(raw.get('id') or uuid.uuid4()),
        'issuer': issuer,
        'name': name,
        'secret': secret,
        'type': acc_type,
        'algorithm': algorithm,
        'digits': digits,
        'period': period,
        'counter': counter,
        'createdAt': int(raw.get('createdAt') or int(time.time() * 1000)),
    }


def account_fingerprint(account: dict[str, Any]) -> str:
    return '|'.join([
        clean_base32(account.get('secret', '')),
        str(account.get('type', 'totp')).lower(),
        str(account.get('issuer', '')).strip().lower(),
        str(account.get('name', '')).strip().lower(),
    ])


def parse_otpauth_uri(uri: str) -> dict[str, Any]:
    trimmed = str(uri or '').strip()
    match = re.match(r'^otpauth://(totp|hotp)/([^?]*)(?:\?(.*))?$', trimmed, re.IGNORECASE)
    if not match:
        raise ValueError('Not a valid otpauth:// URI')

    acc_type = match.group(1).lower()
    raw_label = urllib.parse.unquote(match.group(2) or '').strip()
    query_str = match.group(3) or ''
    params = {}
    for k, v in urllib.parse.parse_qsl(query_str, keep_blank_values=True):
        params[k.lower()] = v

    if 'secret' not in params or not params['secret']:
        raise ValueError('Missing secret parameter in otpauth:// URI')

    issuer = params.get('issuer', '').strip()
    name = raw_label
    if ':' in name:
        prefix, rest = name.split(':', 1)
        if not issuer and prefix.strip():
            issuer = prefix.strip()
        if rest.strip() and (not issuer or prefix.strip().lower() == issuer.lower()):
            name = rest.strip()

    return normalize_account({
        'issuer': issuer,
        'name': name,
        'secret': params['secret'],
        'type': acc_type,
        'algorithm': params.get('algorithm', 'SHA1'),
        'digits': int(params['digits']) if params.get('digits', '').isdigit() else 6,
        'period': int(params['period']) if params.get('period', '').isdigit() else 30,
        'counter': int(params['counter']) if params.get('counter', '').isdigit() else 0,
    })


def build_otpauth_uri(account: dict[str, Any]) -> str:
    acc = normalize_account(account)
    if acc['issuer']:
        label = f"{urllib.parse.quote(acc['issuer'], safe='')}:{urllib.parse.quote(acc['name'], safe='')}"
    else:
        label = urllib.parse.quote(acc['name'], safe='')

    parts = [f"secret={urllib.parse.quote(acc['secret'], safe='')}"]
    if acc['issuer']:
        parts.append(f"issuer={urllib.parse.quote(acc['issuer'], safe='')}")
    if acc['algorithm'] != 'SHA1':
        parts.append(f"algorithm={urllib.parse.quote(acc['algorithm'], safe='')}")
    if acc['digits'] != 6:
        parts.append(f"digits={acc['digits']}")
    if acc['type'] == 'totp' and acc['period'] != 30:
        parts.append(f"period={acc['period']}")
    if acc['type'] == 'hotp':
        parts.append(f"counter={acc['counter']}")
    return f"otpauth://{acc['type']}/{label}?{'&'.join(parts)}"


# ---------------------------------------------------------------------------
# Protobuf MigrationPayload Decoder / Encoder (Google Authenticator Transfer)
# ---------------------------------------------------------------------------

class _ProtoReader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    @property
    def eof(self) -> bool:
        return self.pos >= len(self.data)

    def read_varint(self) -> int:
        result = 0
        shift = 0
        while self.pos < len(self.data):
            b = self.data[self.pos]
            self.pos += 1
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                return result
            shift += 7
            if shift > 70:
                raise ValueError('Malformed protobuf varint')
        raise ValueError('Unexpected EOF in protobuf varint')

    def read_int32(self) -> int:
        v = self.read_varint() & 0xFFFFFFFF
        return v - 0x100000000 if v >= 0x80000000 else v

    def read_int64(self) -> int:
        v = self.read_varint() & 0xFFFFFFFFFFFFFFFF
        return v - 0x10000000000000000 if v >= 0x8000000000000000 else v

    def read_bytes(self) -> bytes:
        length = self.read_varint()
        if length < 0 or self.pos + length > len(self.data):
            raise ValueError('Protobuf field length out of bounds')
        chunk = self.data[self.pos:self.pos + length]
        self.pos += length
        return chunk

    def read_string(self) -> str:
        return self.read_bytes().decode('utf-8', errors='replace')

    def skip_field(self, wire_type: int) -> None:
        if wire_type == 0:
            self.read_varint()
        elif wire_type == 1:
            self.pos += 8
        elif wire_type == 2:
            self.read_bytes()
        elif wire_type == 5:
            self.pos += 4
        else:
            raise ValueError(f'Unsupported protobuf wire type: {wire_type}')
        if self.pos > len(self.data):
            raise ValueError('Protobuf skip out of bounds')


class _ProtoWriter:
    def __init__(self):
        self.buf = bytearray()

    def write_varint(self, value: int) -> None:
        v = value & 0xFFFFFFFFFFFFFFFF
        while v >= 0x80:
            self.buf.append((v & 0x7F) | 0x80)
            v >>= 7
        self.buf.append(v)

    def write_varint_field(self, field_num: int, value: int) -> None:
        self.write_varint((field_num << 3) | 0)
        self.write_varint(value)

    def write_bytes_field(self, field_num: int, raw: bytes) -> None:
        self.write_varint((field_num << 3) | 2)
        self.write_varint(len(raw))
        self.buf.extend(raw)

    def write_string_field(self, field_num: int, text: str) -> None:
        if text:
            self.write_bytes_field(field_num, text.encode('utf-8'))

    def to_bytes(self) -> bytes:
        return bytes(self.buf)


def _decode_otp_parameters(raw: bytes) -> dict[str, Any]:
    r = _ProtoReader(raw)
    secret_bytes = b''
    name = ''
    issuer = ''
    algorithm = 'SHA1'
    digits = 6
    acc_type = 'totp'
    counter = 0

    while not r.eof:
        tag = r.read_varint()
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 1:
            secret_bytes = r.read_bytes()
        elif field_num == 2:
            name = r.read_string()
        elif field_num == 3:
            issuer = r.read_string()
        elif field_num == 4:
            algorithm = ALGO_FROM_ENUM.get(r.read_int32(), 'SHA1')
        elif field_num == 5:
            digits = DIGITS_FROM_ENUM.get(r.read_int32(), 6)
        elif field_num == 6:
            acc_type = TYPE_FROM_ENUM.get(r.read_int32(), 'totp')
        elif field_num == 7:
            counter = max(0, r.read_int64())
        else:
            r.skip_field(wire_type)

    return normalize_account({
        'secret': base32_encode(secret_bytes),
        'name': name,
        'issuer': issuer,
        'algorithm': algorithm,
        'digits': digits,
        'type': acc_type,
        'period': 30,
        'counter': counter,
    })


def _encode_otp_parameters(account: dict[str, Any]) -> bytes:
    acc = normalize_account(account)
    w = _ProtoWriter()
    w.write_bytes_field(1, base32_decode(acc['secret']))
    full_name = (
        f"{acc['issuer']}:{acc['name']}"
        if acc['issuer'] and not acc['name'].lower().startswith(f"{acc['issuer'].lower()}:")
        else acc['name']
    )
    w.write_string_field(2, full_name)
    if acc['issuer']:
        w.write_string_field(3, acc['issuer'])
    w.write_varint_field(4, ALGO_TO_ENUM.get(acc['algorithm'], 1))
    w.write_varint_field(5, DIGITS_TO_ENUM.get(acc['digits'], 1))
    w.write_varint_field(6, TYPE_TO_ENUM.get(acc['type'], 2))
    if acc['type'] == 'hotp':
        w.write_varint_field(7, acc['counter'])
    return w.to_bytes()


def decode_migration_payload(data: bytes) -> dict[str, Any]:
    r = _ProtoReader(data)
    accounts: list[dict[str, Any]] = []
    version = 1
    batch_size = 1
    batch_index = 0
    batch_id = 0

    while not r.eof:
        tag = r.read_varint()
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 1:
            accounts.append(_decode_otp_parameters(r.read_bytes()))
        elif field_num == 2:
            version = r.read_int32()
        elif field_num == 3:
            batch_size = r.read_int32()
        elif field_num == 4:
            batch_index = r.read_int32()
        elif field_num == 5:
            batch_id = r.read_int32()
        else:
            r.skip_field(wire_type)

    return {
        'version': version,
        'batchSize': max(1, batch_size),
        'batchIndex': max(0, batch_index),
        'batchId': batch_id,
        'accounts': accounts,
    }


def decode_migration_uri(uri: str) -> dict[str, Any]:
    trimmed = str(uri or '').strip()
    if not re.match(r'^otpauth-migration://offline\?', trimmed, re.IGNORECASE):
        raise ValueError('Not a valid otpauth-migration://offline URI')

    query = trimmed.split('?', 1)[1]
    raw_data = None
    for pair in query.split('&'):
        if '=' in pair:
            k, v = pair.split('=', 1)
            if k.lower() == 'data':
                raw_data = v
                break
    if not raw_data:
        raise ValueError('Missing data parameter in migration URI')

    unquoted = urllib.parse.unquote(raw_data)
    b64 = re.sub(r'\s+', '+', unquoted.strip()).replace('-', '+').replace('_', '/')
    pad = (-len(b64)) % 4
    payload_bytes = base64.b64decode(b64 + ('=' * pad))
    return decode_migration_payload(payload_bytes)


def encode_migration_payload(
    accounts: list[dict[str, Any]],
    version: int = 1,
    batch_size: int = 1,
    batch_index: int = 0,
    batch_id: int = 0,
) -> bytes:
    w = _ProtoWriter()
    for acc in accounts:
        w.write_bytes_field(1, _encode_otp_parameters(acc))
    w.write_varint_field(2, version)
    w.write_varint_field(3, batch_size)
    w.write_varint_field(4, batch_index)
    w.write_varint_field(5, batch_id)
    return w.to_bytes()


def encode_migration_uris(accounts: list[dict[str, Any]], max_per_batch: int = 10) -> list[str]:
    if not accounts:
        return []
    chunks = [accounts[i:i + max_per_batch] for i in range(0, len(accounts), max_per_batch)]
    batch_id = random.randint(-2147483647, 2147483647)
    uris = []
    for idx, chunk in enumerate(chunks):
        raw = encode_migration_payload(
            chunk,
            version=1,
            batch_size=len(chunks),
            batch_index=idx,
            batch_id=batch_id,
        )
        b64 = base64.b64encode(raw).decode('ascii')
        uris.append(f"otpauth-migration://offline?data={urllib.parse.quote(b64, safe='')}")
    return uris


def parse_any_uri(uri: str) -> dict[str, Any]:
    """Parse either otpauth:// or otpauth-migration:// URI."""
    trimmed = str(uri or '').strip()
    low = trimmed.lower()
    if low.startswith('otpauth-migration://'):
        parsed = decode_migration_uri(trimmed)
        return {
            'kind': 'migration',
            'batchId': parsed['batchId'],
            'batchSize': parsed['batchSize'],
            'batchIndex': parsed['batchIndex'],
            'accounts': parsed['accounts'],
        }
    if low.startswith('otpauth://'):
        return {
            'kind': 'single',
            'batchId': None,
            'batchSize': 1,
            'batchIndex': 0,
            'accounts': [parse_otpauth_uri(trimmed)],
        }
    raise ValueError('QR code is not a Google Authenticator (otpauth:// or otpauth-migration://) code')


@dataclass
class ImportCollector:
    """Collects single or multi-batch Google Authenticator QR scans."""

    accounts: list[dict[str, Any]] = field(default_factory=list)
    seen_fingerprints: set[str] = field(default_factory=set)
    seen_uris: set[str] = field(default_factory=set)
    active_batch_id: int | None = None
    active_batch_size: int = 1
    scanned_batch_indices: set[int] = field(default_factory=set)

    def add_uri(self, uri: str) -> dict[str, Any]:
        trimmed = uri.strip()
        if trimmed in self.seen_uris:
            return {'status': 'duplicate_qr', 'added': 0}

        parsed = parse_any_uri(trimmed)
        self.seen_uris.add(trimmed)

        added_now = 0
        for acc in parsed['accounts']:
            fp = account_fingerprint(acc)
            if fp not in self.seen_fingerprints:
                self.seen_fingerprints.add(fp)
                self.accounts.append(acc)
                added_now += 1

        if parsed['kind'] == 'migration':
            if self.active_batch_id != parsed['batchId']:
                self.active_batch_id = parsed['batchId']
                self.active_batch_size = parsed['batchSize']
                self.scanned_batch_indices = {parsed['batchIndex']}
            else:
                self.active_batch_size = max(self.active_batch_size, parsed['batchSize'])
                self.scanned_batch_indices.add(parsed['batchIndex'])

        return {
            'status': 'ok',
            'kind': parsed['kind'],
            'added': added_now,
            'batchSize': self.active_batch_size if parsed['kind'] == 'migration' else 1,
            'batchScannedCount': len(self.scanned_batch_indices) if parsed['kind'] == 'migration' else 1,
            'batchComplete': (
                len(self.scanned_batch_indices) >= self.active_batch_size
                if parsed['kind'] == 'migration'
                else True
            ),
        }

    def reset(self) -> None:
        self.accounts.clear()
        self.seen_fingerprints.clear()
        self.seen_uris.clear()
        self.active_batch_id = None
        self.active_batch_size = 1
        self.scanned_batch_indices.clear()


# ---------------------------------------------------------------------------
# Cross-Desktop FreeDesktop Secret Service Storage (GNOME Keyring & KDE KWallet6)
# ---------------------------------------------------------------------------

def _try_load_libsecret():
    try:
        import gi

        gi.require_version('Secret', '1')
        from gi.repository import Secret

        return Secret
    except Exception:
        return None


def _get_libsecret_schema(Secret):
    return Secret.Schema.new(
        VAULT_SCHEMA_NAME,
        Secret.SchemaFlags.NONE,
        {'vault': Secret.SchemaAttributeType.STRING},
    )


def _secretstorage_get_collection():
    import secretstorage

    conn = secretstorage.dbus_init()
    collection = secretstorage.get_default_collection(conn)
    if collection.is_locked():
        collection.unlock()
    return conn, collection


def _secret_lookup_raw() -> str | None:
    Secret = _try_load_libsecret()
    if Secret is not None:
        schema = _get_libsecret_schema(Secret)
        return Secret.password_lookup_sync(schema, VAULT_ATTRIBUTES, None)

    conn, collection = _secretstorage_get_collection()
    try:
        items = list(collection.search_items(VAULT_DBUS_ATTRIBUTES))
        if not items:
            return None
        item = items[0]
        if item.is_locked():
            item.unlock()
        return item.get_secret().decode('utf-8')
    finally:
        conn.close()


def _secret_store_raw(payload: str) -> None:
    Secret = _try_load_libsecret()
    if Secret is not None:
        schema = _get_libsecret_schema(Secret)
        ok = Secret.password_store_sync(
            schema,
            VAULT_ATTRIBUTES,
            Secret.COLLECTION_DEFAULT,
            VAULT_LABEL,
            payload,
            None,
        )
        if not ok:
            raise RuntimeError('Failed to save accounts to Secret Service (libsecret)')
        return

    conn, collection = _secretstorage_get_collection()
    try:
        collection.create_item(
            VAULT_LABEL,
            VAULT_DBUS_ATTRIBUTES,
            payload.encode('utf-8'),
            replace=True,
            content_type='application/json',
        )
    finally:
        conn.close()


def clear_vault() -> None:
    Secret = _try_load_libsecret()
    if Secret is not None:
        schema = _get_libsecret_schema(Secret)
        Secret.password_clear_sync(schema, VAULT_ATTRIBUTES, None)
        return

    conn, collection = _secretstorage_get_collection()
    try:
        for item in collection.search_items(VAULT_DBUS_ATTRIBUTES):
            item.delete()
    finally:
        conn.close()


def read_revision_marker() -> str:
    try:
        return REVISION_PATH.read_text(encoding='utf-8').strip()
    except Exception:
        return ''


def touch_revision_marker() -> str:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE_DIR, 0o700)
    marker = f"{int(time.time() * 1000)}-{uuid.uuid4()}"
    REVISION_PATH.write_text(marker + '\n', encoding='utf-8')
    return marker


def load_accounts() -> list[dict[str, Any]]:
    raw = _secret_lookup_raw()
    if not raw:
        return []
    parsed = json.loads(raw)
    items = parsed if isinstance(parsed, list) else parsed.get('accounts', [])
    accounts = []
    for item in items:
        try:
            accounts.append(normalize_account(item))
        except Exception:
            continue
    return accounts


def save_accounts(accounts: list[dict[str, Any]], touch_marker: bool = True) -> list[dict[str, Any]]:
    normalized = [normalize_account(a) for a in accounts]
    payload = json.dumps({
        'version': 1,
        'updatedAt': int(time.time() * 1000),
        'accounts': normalized,
    })
    _secret_store_raw(payload)
    if touch_marker:
        touch_revision_marker()
    return normalized


def merge_accounts(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> dict[str, Any]:
    result = [normalize_account(a) for a in existing]
    seen = {account_fingerprint(a) for a in result}
    added = 0
    skipped = 0
    for raw in incoming:
        acc = normalize_account(raw)
        fp = account_fingerprint(acc)
        if fp in seen:
            skipped += 1
        else:
            seen.add(fp)
            result.append(acc)
            added += 1
    return {'accounts': result, 'added': added, 'skipped': skipped}


# ---------------------------------------------------------------------------
# QR Code Decoding (zxing-cpp) & Rendering (segno)
# ---------------------------------------------------------------------------

def decode_qr_from_pil(image) -> list[str]:
    import zxingcpp

    results = zxingcpp.read_barcodes(
        image,
        formats=zxingcpp.BarcodeFormat.QRCode,
        try_rotate=True,
        try_downscale=True,
        try_invert=True,
    )
    texts = []
    for r in results:
        if r.text and r.text not in texts:
            texts.append(r.text)
    return texts


def decode_qr_from_rgb_bytes(rgb_bytes: bytes, width: int, height: int) -> list[str]:
    from PIL import Image

    img = Image.frombytes('RGB', (width, height), rgb_bytes)
    return decode_qr_from_pil(img)


def decode_qr_from_file(path: str | Path) -> list[str]:
    from PIL import Image

    with Image.open(path) as img:
        return decode_qr_from_pil(img.convert('RGB'))


def render_qr_png_bytes(data: str, scale: int = 8, border: int = 4) -> bytes:
    import segno

    qr = segno.make(data, error='m')
    buf = io.BytesIO()
    qr.save(buf, kind='png', scale=scale, border=border, dark='#000000', light='#ffffff')
    return buf.getvalue()
