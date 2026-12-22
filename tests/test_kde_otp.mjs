import GLib from 'gi://GLib';

// Load KDE Plasmoid's pure-JS otp.js (stripping QML's ".pragma library" directive)
const otpPath = GLib.build_filenamev([
    GLib.get_current_dir(),
    'kde', 'plasmoid', 'contents', 'ui', 'otp.js',
]);
const [, bytes] = GLib.file_get_contents(otpPath);
const src = new TextDecoder('utf-8').decode(bytes).replace(/^\s*\.pragma\s+library\s*;?\s*$/m, '');

const Otp = new Function(`${src}\nreturn { generateHOTP, generateTOTP, generateAccountCode, getTotpTiming, formatCode, base32Decode };`)();

function assertEq(actual, expected, msg) {
    if (actual !== expected)
        throw new Error(`ASSERTION FAILED (${msg}): expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

const toBytes = str => Array.from(new TextEncoder().encode(str));

// 1. Official RFC 4226 HOTP vectors (SHA-1)
const secret1 = toBytes('12345678901234567890');
const rfc4226 = [
    '755224', '287082', '359152', '969429', '338314',
    '254676', '287922', '162583', '399871', '520489',
];
for (let i = 0; i < rfc4226.length; i++)
    assertEq(Otp.generateHOTP(secret1, i, 6, 'SHA1'), rfc4226[i], `KDE pure-JS RFC 4226 c=${i}`);
console.log('PASS: KDE pure-JS RFC 4226 HOTP vectors (10/10)');

// 2. Official RFC 6238 TOTP vectors (SHA-1, SHA-256, SHA-512)
const secret256 = toBytes('12345678901234567890123456789012');
const secret512 = toBytes('1234567890123456789012345678901234567890123456789012345678901234');
const rfc6238 = [
    [59, '94287082', '46119246', '90693936'],
    [1111111109, '07081804', '68084774', '25091201'],
    [1111111111, '14050471', '67062674', '99943326'],
    [1234567890, '89005924', '91819424', '93441116'],
    [2000000000, '69279037', '90698825', '38618901'],
    [20000000000, '65353130', '77737706', '47863826'],
];
for (const [ts, e1, e256, e512] of rfc6238) {
    assertEq(Otp.generateTOTP(secret1, 30, 8, 'SHA1', ts * 1000), e1, `KDE SHA1 t=${ts}`);
    assertEq(Otp.generateTOTP(secret256, 30, 8, 'SHA256', ts * 1000), e256, `KDE SHA256 t=${ts}`);
    assertEq(Otp.generateTOTP(secret512, 30, 8, 'SHA512', ts * 1000), e512, `KDE SHA512 t=${ts}`);
}
console.log('PASS: KDE pure-JS RFC 6238 TOTP vectors (SHA1/SHA256/SHA512)');

// 3. Base32 + formatting + timing
assertEq(Otp.formatCode('123456'), '123 456', 'format 6');
assertEq(Otp.formatCode('12345678'), '1234 5678', 'format 8');
const acc = { secret: 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', type: 'totp', algorithm: 'SHA1', digits: 8, period: 30 };
assertEq(Otp.generateAccountCode(acc, 59000), '94287082', 'generateAccountCode Base32');
const timing = Otp.getTotpTiming(30, 25000);
assertEq(timing.remainingSec, 5, 'timing remainingSec');
console.log('PASS: KDE pure-JS otp.js Base32, formatting & timing');
