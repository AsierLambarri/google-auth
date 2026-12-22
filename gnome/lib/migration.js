import GLib from 'gi://GLib';
import { base32Decode, base32Encode, normalizeAccount } from './otp.js';

const ALGO_FROM_ENUM = {
    0: 'SHA1',
    1: 'SHA1',
    2: 'SHA256',
    3: 'SHA512',
    4: 'MD5',
};

const ALGO_TO_ENUM = {
    SHA1: 1,
    SHA256: 2,
    SHA512: 3,
    MD5: 4,
};

const DIGITS_FROM_ENUM = {
    0: 6,
    1: 6,
    2: 8,
};

const DIGITS_TO_ENUM = {
    6: 1,
    8: 2,
};

const TYPE_FROM_ENUM = {
    0: 'totp',
    1: 'hotp',
    2: 'totp',
};

const TYPE_TO_ENUM = {
    hotp: 1,
    totp: 2,
};

const textDecoder = new TextDecoder('utf-8');
const textEncoder = new TextEncoder();

class ProtoReader {
    constructor(bytes) {
        this.bytes = bytes;
        this.pos = 0;
    }

    get eof() {
        return this.pos >= this.bytes.length;
    }

    readVarint() {
        let result = 0n;
        let shift = 0n;
        while (this.pos < this.bytes.length) {
            const b = BigInt(this.bytes[this.pos++]);
            result |= (b & 0x7fn) << shift;
            if ((b & 0x80n) === 0n)
                return result;
            shift += 7n;
            if (shift > 70n)
                throw new Error('Malformed protobuf varint');
        }
        throw new Error('Unexpected EOF reading protobuf varint');
    }

    readInt32() {
        const val = this.readVarint();
        return Number(BigInt.asIntN(32, val));
    }

    readInt64() {
        const val = this.readVarint();
        return Number(BigInt.asIntN(64, val));
    }

    readBytes() {
        const len = Number(this.readVarint());
        if (len < 0 || this.pos + len > this.bytes.length)
            throw new Error('Protobuf length-delimited field out of bounds');
        const slice = this.bytes.subarray(this.pos, this.pos + len);
        this.pos += len;
        return slice;
    }

    readString() {
        return textDecoder.decode(this.readBytes());
    }

    skipField(wireType) {
        switch (wireType) {
        case 0:
            this.readVarint();
            break;
        case 1:
            this.pos += 8;
            break;
        case 2:
            this.readBytes();
            break;
        case 5:
            this.pos += 4;
            break;
        default:
            throw new Error(`Unsupported protobuf wire type: ${wireType}`);
        }
        if (this.pos > this.bytes.length)
            throw new Error('Protobuf skip out of bounds');
    }
}

class ProtoWriter {
    constructor() {
        this.out = [];
    }

    writeVarint(value) {
        let v = BigInt.asUintN(64, BigInt(value));
        while (v >= 0x80n) {
            this.out.push(Number((v & 0x7fn) | 0x80n));
            v >>= 7n;
        }
        this.out.push(Number(v));
    }

    writeTag(fieldNumber, wireType) {
        this.writeVarint((fieldNumber << 3) | wireType);
    }

    writeVarintField(fieldNumber, value) {
        this.writeTag(fieldNumber, 0);
        this.writeVarint(value);
    }

    writeBytesField(fieldNumber, bytes) {
        this.writeTag(fieldNumber, 2);
        this.writeVarint(bytes.length);
        for (let i = 0; i < bytes.length; i++)
            this.out.push(bytes[i]);
    }

    writeStringField(fieldNumber, str) {
        if (!str)
            return;
        this.writeBytesField(fieldNumber, textEncoder.encode(str));
    }

    toUint8Array() {
        return new Uint8Array(this.out);
    }
}

function decodeOtpParameters(bytes) {
    const reader = new ProtoReader(bytes);
    let secretBytes = new Uint8Array(0);
    let name = '';
    let issuer = '';
    let algorithm = 'SHA1';
    let digits = 6;
    let type = 'totp';
    let counter = 0;

    while (!reader.eof) {
        const tag = Number(reader.readVarint());
        const fieldNumber = tag >>> 3;
        const wireType = tag & 0x07;

        switch (fieldNumber) {
        case 1: // secret
            secretBytes = reader.readBytes();
            break;
        case 2: // name
            name = reader.readString();
            break;
        case 3: // issuer
            issuer = reader.readString();
            break;
        case 4: // algorithm
            algorithm = ALGO_FROM_ENUM[reader.readInt32()] || 'SHA1';
            break;
        case 5: // digits
            digits = DIGITS_FROM_ENUM[reader.readInt32()] || 6;
            break;
        case 6: // type
            type = TYPE_FROM_ENUM[reader.readInt32()] || 'totp';
            break;
        case 7: // counter
            counter = Math.max(0, reader.readInt64());
            break;
        default:
            reader.skipField(wireType);
            break;
        }
    }

    return normalizeAccount({
        secret: base32Encode(secretBytes),
        name,
        issuer,
        algorithm,
        digits,
        type,
        period: 30,
        counter,
    });
}

function encodeOtpParameters(account) {
    const acc = normalizeAccount(account);
    const writer = new ProtoWriter();
    writer.writeBytesField(1, base32Decode(acc.secret));

    // Match Google Authenticator's convention: name often includes "Issuer:account" or account
    const fullName = acc.issuer && !acc.name.toLowerCase().startsWith(`${acc.issuer.toLowerCase()}:`)
        ? `${acc.issuer}:${acc.name}`
        : acc.name;
    writer.writeStringField(2, fullName);
    if (acc.issuer)
        writer.writeStringField(3, acc.issuer);
    writer.writeVarintField(4, ALGO_TO_ENUM[acc.algorithm] || 1);
    writer.writeVarintField(5, DIGITS_TO_ENUM[acc.digits] || 1);
    writer.writeVarintField(6, TYPE_TO_ENUM[acc.type] || 2);
    if (acc.type === 'hotp')
        writer.writeVarintField(7, acc.counter ?? 0);

    return writer.toUint8Array();
}

function normalizeBase64(str) {
    let b64 = str.trim().replace(/\s+/g, '+').replace(/-/g, '+').replace(/_/g, '/');
    const mod = b64.length % 4;
    if (mod === 2)
        b64 += '==';
    else if (mod === 3)
        b64 += '=';
    return b64;
}

export function decodeMigrationPayload(bytes) {
    const reader = new ProtoReader(bytes);
    const accounts = [];
    let version = 1;
    let batchSize = 1;
    let batchIndex = 0;
    let batchId = 0;

    while (!reader.eof) {
        const tag = Number(reader.readVarint());
        const fieldNumber = tag >>> 3;
        const wireType = tag & 0x07;

        switch (fieldNumber) {
        case 1:
            accounts.push(decodeOtpParameters(reader.readBytes()));
            break;
        case 2:
            version = reader.readInt32();
            break;
        case 3:
            batchSize = reader.readInt32();
            break;
        case 4:
            batchIndex = reader.readInt32();
            break;
        case 5:
            batchId = reader.readInt32();
            break;
        default:
            reader.skipField(wireType);
            break;
        }
    }

    return {
        version,
        batchSize: Math.max(1, batchSize),
        batchIndex: Math.max(0, batchIndex),
        batchId,
        accounts,
    };
}

export function decodeMigrationUri(uri) {
    const trimmed = String(uri || '').trim();
    if (!/^otpauth-migration:\/\/offline\?/i.test(trimmed))
        throw new Error('Not a valid otpauth-migration://offline URI');

    const queryPart = trimmed.slice(trimmed.indexOf('?') + 1);
    let rawData = null;
    for (const pair of queryPart.split('&')) {
        const eqIdx = pair.indexOf('=');
        if (eqIdx === -1)
            continue;
        if (pair.slice(0, eqIdx).toLowerCase() === 'data') {
            rawData = pair.slice(eqIdx + 1);
            break;
        }
    }

    if (!rawData)
        throw new Error('Missing data parameter in otpauth-migration URI');

    let decodedParam;
    try {
        decodedParam = decodeURIComponent(rawData);
    } catch {
        decodedParam = rawData;
    }

    const bytes = GLib.base64_decode(normalizeBase64(decodedParam));
    if (!bytes || bytes.length === 0)
        throw new Error('Failed to Base64-decode migration payload');

    return decodeMigrationPayload(bytes);
}

export function encodeMigrationPayload(accounts, { version = 1, batchSize = 1, batchIndex = 0, batchId = 0 } = {}) {
    const writer = new ProtoWriter();
    for (const acc of accounts)
        writer.writeBytesField(1, encodeOtpParameters(acc));
    writer.writeVarintField(2, version);
    writer.writeVarintField(3, batchSize);
    writer.writeVarintField(4, batchIndex);
    writer.writeVarintField(5, batchId);
    return writer.toUint8Array();
}

export function encodeMigrationUris(accounts, maxPerBatch = 10) {
    if (!accounts || accounts.length === 0)
        return [];

    const chunks = [];
    for (let i = 0; i < accounts.length; i += maxPerBatch)
        chunks.push(accounts.slice(i, i + maxPerBatch));

    const batchId = GLib.random_int_range(-2147483647, 2147483647);
    return chunks.map((chunk, idx) => {
        const payload = encodeMigrationPayload(chunk, {
            version: 1,
            batchSize: chunks.length,
            batchIndex: idx,
            batchId,
        });
        const b64 = GLib.base64_encode(payload);
        return `otpauth-migration://offline?data=${encodeURIComponent(b64)}`;
    });
}
