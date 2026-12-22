import {
    base32Decode,
    base32Encode,
    buildOtpAuthUri,
    formatCode,
    generateHOTP,
    generateTOTP,
    parseOtpAuthUri,
} from '../gnome/lib/otp.js';
import {
    decodeMigrationUri,
    encodeMigrationUris,
} from '../gnome/lib/migration.js';
import { mergeAccounts } from '../gnome/lib/storage.js';

function assertEq(actual, expected, msg) {
    if (actual !== expected)
        throw new Error(`ASSERTION FAILED (${msg}): expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

// 1. RFC 4226 Official HOTP Test Vectors
const rfcSecretSha1 = new TextEncoder().encode('12345678901234567890');
const rfc4226Expected = [
    '755224', '287082', '359152', '969429', '338314',
    '254676', '287922', '162583', '399871', '520489',
];
for (let i = 0; i < rfc4226Expected.length; i++)
    assertEq(generateHOTP(rfcSecretSha1, i, 6, 'SHA1'), rfc4226Expected[i], `RFC 4226 counter=${i}`);
console.log('PASS: GNOME RFC 4226 HOTP vectors (10/10)');

// 2. RFC 6238 Official TOTP Test Vectors (SHA1, SHA256, SHA512, 8 digits)
const rfcSecretSha256 = new TextEncoder().encode('12345678901234567890123456789012');
const rfcSecretSha512 = new TextEncoder().encode('1234567890123456789012345678901234567890123456789012345678901234');
const rfc6238Vectors = [
    [59, '94287082', '46119246', '90693936'],
    [1111111109, '07081804', '68084774', '25091201'],
    [1111111111, '14050471', '67062674', '99943326'],
    [1234567890, '89005924', '91819424', '93441116'],
    [2000000000, '69279037', '90698825', '38618901'],
    [20000000000, '65353130', '77737706', '47863826'],
];
for (const [ts, exp1, exp256, exp512] of rfc6238Vectors) {
    assertEq(generateTOTP(rfcSecretSha1, 30, 8, 'SHA1', ts * 1000), exp1, `RFC 6238 SHA1 t=${ts}`);
    assertEq(generateTOTP(rfcSecretSha256, 30, 8, 'SHA256', ts * 1000), exp256, `RFC 6238 SHA256 t=${ts}`);
    assertEq(generateTOTP(rfcSecretSha512, 30, 8, 'SHA512', ts * 1000), exp512, `RFC 6238 SHA512 t=${ts}`);
}
console.log('PASS: GNOME RFC 6238 TOTP vectors (SHA1/SHA256/SHA512)');

// 3. Base32 & URI parse/build
const b32 = base32Encode(rfcSecretSha1);
assertEq(b32, 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', 'Base32 encode');
assertEq(base32Encode(base32Decode('gezd gnbv-gy3t qojq gezd gnbv gy3t qojq===')), b32, 'Base32 lenient decode');
assertEq(formatCode('123456'), '123 456', 'format 6 digits');
assertEq(formatCode('12345678'), '1234 5678', 'format 8 digits');

const uri1 = 'otpauth://totp/GitHub:asier%2Bdev@example.com?secret=JBSWY3DPEHPK3PXP&issuer=GitHub&algorithm=SHA256&digits=8&period=60';
const acc1 = parseOtpAuthUri(uri1);
const rebuilt = parseOtpAuthUri(buildOtpAuthUri(acc1));
assertEq(rebuilt.issuer, 'GitHub', 'rebuilt issuer');
assertEq(rebuilt.name, 'asier+dev@example.com', 'rebuilt name');
assertEq(rebuilt.algorithm, 'SHA256', 'rebuilt algo');
assertEq(rebuilt.digits, 8, 'rebuilt digits');
assertEq(rebuilt.period, 60, 'rebuilt period');
console.log('PASS: GNOME otpauth:// URI parse & build');

// 4. Multi-batch protobuf migration
const sampleAccounts = [];
for (let i = 0; i < 23; i++) {
    sampleAccounts.push({
        issuer: i % 3 === 0 ? '' : `Service${i}`,
        name: `user${i}@example.com`,
        secret: base32Encode(new Uint8Array([i + 1, 2, 3, 4, 5, 6, 7, 8, 9, 10])),
        type: i % 5 === 0 ? 'hotp' : 'totp',
        algorithm: i % 4 === 0 ? 'SHA256' : 'SHA1',
        digits: i % 7 === 0 ? 8 : 6,
        counter: i * 17,
    });
}
const migUris = encodeMigrationUris(sampleAccounts, 10);
assertEq(migUris.length, 3, '23 accounts split into 3 QRs');
const decodedAll = [];
for (let i = 0; i < migUris.length; i++) {
    const res = decodeMigrationUri(migUris[i]);
    assertEq(res.batchSize, 3, `batch ${i} size`);
    assertEq(res.batchIndex, i, `batch ${i} index`);
    decodedAll.push(...res.accounts);
}
assertEq(decodedAll.length, 23, 'decoded total');

const merged = mergeAccounts(decodedAll.slice(0, 10), decodedAll.slice(5, 15));
assertEq(merged.added, 5, 'merge added');
assertEq(merged.skipped, 5, 'merge skipped');
console.log('PASS: GNOME multi-batch protobuf & deduplication');

if (ARGV.includes('--emit-uris'))
    console.log('URIS_JSON=' + JSON.stringify(migUris));
