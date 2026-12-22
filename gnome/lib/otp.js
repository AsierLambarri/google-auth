import GLib from 'gi://GLib';

const BASE32_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
const BASE32_LOOKUP = new Int8Array(128).fill(-1);
for (let i = 0; i < BASE32_ALPHABET.length; i++) {
    BASE32_LOOKUP[BASE32_ALPHABET.charCodeAt(i)] = i;
}

export function cleanBase32(input) {
    if (typeof input !== 'string')
        return '';
    return input.toUpperCase().replace(/[\s\-_]+/g, '').replace(/=+$/, '');
}

export function base32Decode(input) {
    const cleaned = cleanBase32(input);
    if (cleaned.length === 0)
        throw new Error('Secret key is empty');

    const out = [];
    let bits = 0;
    let value = 0;

    for (let i = 0; i < cleaned.length; i++) {
        const code = cleaned.charCodeAt(i);
        if (code >= 128 || BASE32_LOOKUP[code] === -1)
            throw new Error(`Invalid Base32 character '${cleaned[i]}'`);
        value = (value << 5) | BASE32_LOOKUP[code];
        bits += 5;
        if (bits >= 8) {
            bits -= 8;
            out.push((value >>> bits) & 0xff);
        }
    }

    if (out.length === 0)
        throw new Error('Decoded secret key is empty');

    return new Uint8Array(out);
}

export function base32Encode(bytes) {
    if (!(bytes instanceof Uint8Array))
        bytes = new Uint8Array(bytes);

    let output = '';
    let bits = 0;
    let value = 0;

    for (let i = 0; i < bytes.length; i++) {
        value = (value << 8) | bytes[i];
        bits += 8;
        while (bits >= 5) {
            bits -= 5;
            output += BASE32_ALPHABET[(value >>> bits) & 0x1f];
        }
    }

    if (bits > 0)
        output += BASE32_ALPHABET[(value << (5 - bits)) & 0x1f];

    return output;
}

function hexToBytes(hex) {
    const bytes = new Uint8Array(hex.length / 2);
    for (let i = 0; i < bytes.length; i++)
        bytes[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    return bytes;
}

function checksumTypeForAlgorithm(algorithm) {
    switch ((algorithm || 'SHA1').toUpperCase()) {
    case 'SHA1':
        return GLib.ChecksumType.SHA1;
    case 'SHA256':
        return GLib.ChecksumType.SHA256;
    case 'SHA512':
        return GLib.ChecksumType.SHA512;
    case 'MD5':
        return GLib.ChecksumType.MD5;
    default:
        return GLib.ChecksumType.SHA1;
    }
}

export function generateHOTP(secret, counter, digits = 6, algorithm = 'SHA1') {
    const keyBytes = secret instanceof Uint8Array ? secret : base32Decode(secret);
    const counterBuf = new Uint8Array(8);
    let c = BigInt(counter);
    for (let i = 7; i >= 0; i--) {
        counterBuf[i] = Number(c & 0xffn);
        c >>= 8n;
    }

    const digestHex = GLib.compute_hmac_for_bytes(
        checksumTypeForAlgorithm(algorithm),
        new GLib.Bytes(keyBytes),
        new GLib.Bytes(counterBuf)
    );
    const digest = hexToBytes(digestHex);
    const offset = digest[digest.length - 1] & 0x0f;
    const binCode =
        ((digest[offset] & 0x7f) << 24) |
        ((digest[offset + 1] & 0xff) << 16) |
        ((digest[offset + 2] & 0xff) << 8) |
        (digest[offset + 3] & 0xff);

    const mod = 10 ** digits;
    return String(binCode % mod).padStart(digits, '0');
}

export function generateTOTP(secret, period = 30, digits = 6, algorithm = 'SHA1', nowMs = Date.now()) {
    const p = period > 0 ? period : 30;
    const counter = Math.floor(nowMs / 1000 / p);
    return generateHOTP(secret, counter, digits, algorithm);
}

export function generateAccountCode(account, nowMs = Date.now()) {
    if (account.type === 'hotp') {
        return generateHOTP(
            account.secret,
            account.counter ?? 0,
            account.digits ?? 6,
            account.algorithm ?? 'SHA1'
        );
    }
    return generateTOTP(
        account.secret,
        account.period ?? 30,
        account.digits ?? 6,
        account.algorithm ?? 'SHA1',
        nowMs
    );
}

export function getTotpTiming(period = 30, nowMs = Date.now()) {
    const p = period > 0 ? period : 30;
    const periodMs = p * 1000;
    const elapsedMs = ((nowMs % periodMs) + periodMs) % periodMs;
    const remainingMs = periodMs - elapsedMs;
    return {
        period: p,
        remainingMs,
        remainingSec: Math.ceil(remainingMs / 1000),
        fractionRemaining: remainingMs / periodMs,
        counter: Math.floor(nowMs / periodMs),
    };
}

export function formatCode(code) {
    if (!code)
        return '';
    if (code.length === 6)
        return `${code.slice(0, 3)} ${code.slice(3)}`;
    if (code.length === 8)
        return `${code.slice(0, 4)} ${code.slice(4)}`;
    return code;
}

export function generateId() {
    return GLib.uuid_string_random();
}

export function normalizeAccount(raw) {
    if (!raw || typeof raw !== 'object')
        throw new Error('Invalid account object');

    let secret = '';
    if (raw.secret instanceof Uint8Array)
        secret = base32Encode(raw.secret);
    else
        secret = cleanBase32(String(raw.secret ?? ''));

    // Validate secret decodes cleanly
    base32Decode(secret);

    const type = String(raw.type || 'totp').toLowerCase() === 'hotp' ? 'hotp' : 'totp';
    const rawAlgo = String(raw.algorithm || 'SHA1').toUpperCase();
    const algorithm = ['SHA1', 'SHA256', 'SHA512', 'MD5'].includes(rawAlgo) ? rawAlgo : 'SHA1';
    const digits = Number(raw.digits) === 8 ? 8 : 6;
    const period = Math.max(1, parseInt(raw.period ?? 30, 10) || 30);
    const counter = Math.max(0, parseInt(raw.counter ?? 0, 10) || 0);

    let issuer = String(raw.issuer ?? '').trim();
    let name = String(raw.name ?? '').trim();

    if (!issuer && name.includes(':')) {
        const idx = name.indexOf(':');
        const maybeIssuer = name.slice(0, idx).trim();
        const rest = name.slice(idx + 1).trim();
        if (maybeIssuer && rest) {
            issuer = maybeIssuer;
            name = rest;
        }
    } else if (issuer && name.toLowerCase().startsWith(`${issuer.toLowerCase()}:`)) {
        const stripped = name.slice(issuer.length + 1).trim();
        if (stripped)
            name = stripped;
    }

    if (!name && issuer) {
        name = issuer;
        issuer = '';
    } else if (!name && !issuer) {
        name = 'Account';
    }

    return {
        id: raw.id ? String(raw.id) : generateId(),
        issuer,
        name,
        secret,
        type,
        algorithm,
        digits,
        period,
        counter,
        createdAt: raw.createdAt ? Number(raw.createdAt) : Date.now(),
    };
}

export function accountFingerprint(account) {
    return [
        cleanBase32(account.secret),
        account.type || 'totp',
        (account.issuer || '').trim().toLowerCase(),
        (account.name || '').trim().toLowerCase(),
    ].join('|');
}

function safeDecodeURIComponent(str) {
    try {
        return decodeURIComponent(str.replace(/\+/g, ' '));
    } catch {
        return str;
    }
}

export function parseOtpAuthUri(uri) {
    const trimmed = String(uri || '').trim();
    const match = /^otpauth:\/\/(totp|hotp)\/([^?]*)(?:\?(.*))?$/i.exec(trimmed);
    if (!match)
        throw new Error('Not a valid otpauth:// URI');

    const type = match[1].toLowerCase();
    const rawLabel = safeDecodeURIComponent(match[2] || '');
    const queryStr = match[3] || '';

    const params = {};
    for (const pair of queryStr.split('&')) {
        if (!pair)
            continue;
        const eqIdx = pair.indexOf('=');
        if (eqIdx === -1)
            continue;
        const k = safeDecodeURIComponent(pair.slice(0, eqIdx)).toLowerCase();
        const v = safeDecodeURIComponent(pair.slice(eqIdx + 1));
        params[k] = v;
    }

    if (!params.secret)
        throw new Error('Missing secret parameter in otpauth:// URI');

    let issuer = (params.issuer || '').trim();
    let name = rawLabel.trim();

    if (name.includes(':')) {
        const colonIdx = name.indexOf(':');
        const prefix = name.slice(0, colonIdx).trim();
        const accountPart = name.slice(colonIdx + 1).trim();
        if (!issuer && prefix)
            issuer = prefix;
        if (accountPart && (!issuer || prefix.toLowerCase() === issuer.toLowerCase()))
            name = accountPart;
    }

    return normalizeAccount({
        issuer,
        name,
        secret: params.secret,
        type,
        algorithm: params.algorithm || 'SHA1',
        digits: params.digits ? parseInt(params.digits, 10) : 6,
        period: params.period ? parseInt(params.period, 10) : 30,
        counter: params.counter ? parseInt(params.counter, 10) : 0,
    });
}

export function buildOtpAuthUri(account) {
    const acc = normalizeAccount(account);
    const label = acc.issuer
        ? `${encodeURIComponent(acc.issuer)}:${encodeURIComponent(acc.name)}`
        : encodeURIComponent(acc.name);

    const queryParts = [`secret=${encodeURIComponent(acc.secret)}`];
    if (acc.issuer)
        queryParts.push(`issuer=${encodeURIComponent(acc.issuer)}`);
    if (acc.algorithm && acc.algorithm !== 'SHA1')
        queryParts.push(`algorithm=${encodeURIComponent(acc.algorithm)}`);
    if (acc.digits && acc.digits !== 6)
        queryParts.push(`digits=${acc.digits}`);
    if (acc.type === 'totp' && acc.period && acc.period !== 30)
        queryParts.push(`period=${acc.period}`);
    if (acc.type === 'hotp')
        queryParts.push(`counter=${acc.counter ?? 0}`);

    return `otpauth://${acc.type}/${label}?${queryParts.join('&')}`;
}
