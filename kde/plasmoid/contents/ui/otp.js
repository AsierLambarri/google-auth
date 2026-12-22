.pragma library

// Pure-JS RFC 4226 (HOTP) & RFC 6238 (TOTP) with SHA-1, SHA-256, and SHA-512
// Zero external dependencies — runs synchronously inside Qt6 QML QJSEngine.

var BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function cleanBase32(input) {
    if (!input) return "";
    return String(input).toUpperCase().replace(/[\s\-_]+/g, "").replace(/=+$/, "");
}

function base32Decode(input) {
    var cleaned = cleanBase32(input);
    var out = [];
    var bits = 0;
    var value = 0;
    for (var i = 0; i < cleaned.length; i++) {
        var idx = BASE32_ALPHABET.indexOf(cleaned.charAt(i));
        if (idx === -1)
            throw new Error("Invalid Base32 character: " + cleaned.charAt(i));
        value = (value << 5) | idx;
        bits += 5;
        if (bits >= 8) {
            bits -= 8;
            out.push((value >>> bits) & 0xff);
        }
    }
    return out;
}

function rotl32(x, n) {
    return ((x << n) | (x >>> (32 - n))) >>> 0;
}

function rotr32(x, n) {
    return ((x >>> n) | (x << (32 - n))) >>> 0;
}

// ---------------- SHA-1 ----------------
function sha1(bytes) {
    var ml = bytes.length * 8;
    var msg = bytes.slice();
    msg.push(0x80);
    while ((msg.length % 64) !== 56) msg.push(0);
    var hi = Math.floor(ml / 4294967296);
    var lo = ml >>> 0;
    msg.push((hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff);
    msg.push((lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff);

    var h0 = 0x67452301;
    var h1 = 0xefcdab89;
    var h2 = 0x98badcfe;
    var h3 = 0x10325476;
    var h4 = 0xc3d2e1f0;
    var w = new Array(80);

    for (var offset = 0; offset < msg.length; offset += 64) {
        for (var i = 0; i < 16; i++) {
            var j = offset + i * 4;
            w[i] = ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) >>> 0;
        }
        for (var i2 = 16; i2 < 80; i2++) {
            w[i2] = rotl32((w[i2 - 3] ^ w[i2 - 8] ^ w[i2 - 14] ^ w[i2 - 16]) >>> 0, 1);
        }

        var a = h0, b = h1, c = h2, d = h3, e = h4;
        for (var t = 0; t < 80; t++) {
            var f, k;
            if (t < 20) {
                f = ((b & c) | ((~b) & d)) >>> 0;
                k = 0x5a827999;
            } else if (t < 40) {
                f = (b ^ c ^ d) >>> 0;
                k = 0x6ed9eba1;
            } else if (t < 60) {
                f = ((b & c) | (b & d) | (c & d)) >>> 0;
                k = 0x8f1bbcdc;
            } else {
                f = (b ^ c ^ d) >>> 0;
                k = 0xca62c1d6;
            }
            var temp = (rotl32(a, 5) + f + e + k + w[t]) >>> 0;
            e = d;
            d = c;
            c = rotl32(b, 30);
            b = a;
            a = temp;
        }
        h0 = (h0 + a) >>> 0;
        h1 = (h1 + b) >>> 0;
        h2 = (h2 + c) >>> 0;
        h3 = (h3 + d) >>> 0;
        h4 = (h4 + e) >>> 0;
    }

    var words = [h0, h1, h2, h3, h4];
    var out = [];
    for (var wi = 0; wi < words.length; wi++) {
        out.push((words[wi] >>> 24) & 0xff, (words[wi] >>> 16) & 0xff, (words[wi] >>> 8) & 0xff, words[wi] & 0xff);
    }
    return out;
}

// ---------------- SHA-256 ----------------
var K256 = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
];

function sha256(bytes) {
    var ml = bytes.length * 8;
    var msg = bytes.slice();
    msg.push(0x80);
    while ((msg.length % 64) !== 56) msg.push(0);
    var hi = Math.floor(ml / 4294967296);
    var lo = ml >>> 0;
    msg.push((hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff);
    msg.push((lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff);

    var h = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    ];
    var w = new Array(64);

    for (var offset = 0; offset < msg.length; offset += 64) {
        for (var i = 0; i < 16; i++) {
            var j = offset + i * 4;
            w[i] = ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) >>> 0;
        }
        for (var i2 = 16; i2 < 64; i2++) {
            var s0 = (rotr32(w[i2 - 15], 7) ^ rotr32(w[i2 - 15], 18) ^ (w[i2 - 15] >>> 3)) >>> 0;
            var s1 = (rotr32(w[i2 - 2], 17) ^ rotr32(w[i2 - 2], 19) ^ (w[i2 - 2] >>> 10)) >>> 0;
            w[i2] = (w[i2 - 16] + s0 + w[i2 - 7] + s1) >>> 0;
        }

        var a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (var t = 0; t < 64; t++) {
            var S1 = (rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25)) >>> 0;
            var ch = ((e & f) ^ ((~e) & g)) >>> 0;
            var temp1 = (hh + S1 + ch + K256[t] + w[t]) >>> 0;
            var S0 = (rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22)) >>> 0;
            var maj = ((a & b) ^ (a & c) ^ (b & c)) >>> 0;
            var temp2 = (S0 + maj) >>> 0;

            hh = g; g = f; f = e; e = (d + temp1) >>> 0;
            d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
        }
        h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0; h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
        h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0; h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + hh) >>> 0;
    }

    var out = [];
    for (var wi = 0; wi < 8; wi++) {
        out.push((h[wi] >>> 24) & 0xff, (h[wi] >>> 16) & 0xff, (h[wi] >>> 8) & 0xff, h[wi] & 0xff);
    }
    return out;
}

// ---------------- SHA-512 (hi/lo 32-bit unsigned pairs) ----------------
function u64Add(a, b) {
    var lo = (a[1] + b[1]) >>> 0;
    var carry = lo < a[1] ? 1 : 0;
    var hi = (a[0] + b[0] + carry) >>> 0;
    return [hi, lo];
}
function u64Add4(a, b, c, d) {
    return u64Add(u64Add(a, b), u64Add(c, d));
}
function u64Add5(a, b, c, d, e) {
    return u64Add(u64Add4(a, b, c, d), e);
}
function u64Rotr(x, n) {
    var hi = x[0], lo = x[1];
    if (n < 32) {
        return [((hi >>> n) | (lo << (32 - n))) >>> 0, ((lo >>> n) | (hi << (32 - n))) >>> 0];
    }
    var m = n - 32;
    return [((lo >>> m) | (hi << (32 - m))) >>> 0, ((hi >>> m) | (lo << (32 - m))) >>> 0];
}
function u64Shr(x, n) {
    return [(x[0] >>> n) >>> 0, ((x[1] >>> n) | (x[0] << (32 - n))) >>> 0];
}
function u64Xor3(a, b, c) {
    return [(a[0] ^ b[0] ^ c[0]) >>> 0, (a[1] ^ b[1] ^ c[1]) >>> 0];
}

var K512 = [
    [0x428a2f98, 0xd728ae22], [0x71374491, 0x23ef65cd], [0xb5c0fbcf, 0xec4d3b2f], [0xe9b5dba5, 0x8189dbbc],
    [0x3956c25b, 0xf348b538], [0x59f111f1, 0xb605d019], [0x923f82a4, 0xaf194f9b], [0xab1c5ed5, 0xda6d8118],
    [0xd807aa98, 0xa3030242], [0x12835b01, 0x45706fbe], [0x243185be, 0x4ee4b28c], [0x550c7dc3, 0xd5ffb4e2],
    [0x72be5d74, 0xf27b896f], [0x80deb1fe, 0x3b1696b1], [0x9bdc06a7, 0x25c71235], [0xc19bf174, 0xcf692694],
    [0xe49b69c1, 0x9ef14ad2], [0xefbe4786, 0x384f25e3], [0x0fc19dc6, 0x8b8cd5b5], [0x240ca1cc, 0x77ac9c65],
    [0x2de92c6f, 0x592b0275], [0x4a7484aa, 0x6ea6e483], [0x5cb0a9dc, 0xbd41fbd4], [0x76f988da, 0x831153b5],
    [0x983e5152, 0xee66dfab], [0xa831c66d, 0x2db43210], [0xb00327c8, 0x98fb213f], [0xbf597fc7, 0xbeef0ee4],
    [0xc6e00bf3, 0x3da88fc2], [0xd5a79147, 0x930aa725], [0x06ca6351, 0xe003826f], [0x14292967, 0x0a0e6e70],
    [0x27b70a85, 0x46d22ffc], [0x2e1b2138, 0x5c26c926], [0x4d2c6dfc, 0x5ac42aed], [0x53380d13, 0x9d95b3df],
    [0x650a7354, 0x8baf63de], [0x766a0abb, 0x3c77b2a8], [0x81c2c92e, 0x47edaee6], [0x92722c85, 0x1482353b],
    [0xa2bfe8a1, 0x4cf10364], [0xa81a664b, 0xbc423001], [0xc24b8b70, 0xd0f89791], [0xc76c51a3, 0x0654be30],
    [0xd192e819, 0xd6ef5218], [0xd6990624, 0x5565a910], [0xf40e3585, 0x5771202a], [0x106aa070, 0x32bbd1b8],
    [0x19a4c116, 0xb8d2d0c8], [0x1e376c08, 0x5141ab53], [0x2748774c, 0xdf8eeb99], [0x34b0bcb5, 0xe19b48a8],
    [0x391c0cb3, 0xc5c95a63], [0x4ed8aa4a, 0xe3418acb], [0x5b9cca4f, 0x7763e373], [0x682e6ff3, 0xd6b2b8a3],
    [0x748f82ee, 0x5defb2fc], [0x78a5636f, 0x43172f60], [0x84c87814, 0xa1f0ab72], [0x8cc70208, 0x1a6439ec],
    [0x90befffa, 0x23631e28], [0xa4506ceb, 0xde82bde9], [0xbef9a3f7, 0xb2c67915], [0xc67178f2, 0xe372532b],
    [0xca273ece, 0xea26619c], [0xd186b8c7, 0x21c0c207], [0xeada7dd6, 0xcde0eb1e], [0xf57d4f7f, 0xee6ed178],
    [0x06f067aa, 0x72176fba], [0x0a637dc5, 0xa2c898a6], [0x113f9804, 0xbef90dae], [0x1b710b35, 0x131c471b],
    [0x28db77f5, 0x23047d84], [0x32caab7b, 0x40c72493], [0x3c9ebe0a, 0x15c9bebc], [0x431d67c4, 0x9c100d4c],
    [0x4cc5d4be, 0xcb3e42b6], [0x597f299c, 0xfc657e2a], [0x5fcb6fab, 0x3ad6faec], [0x6c44198c, 0x4a475817]
];

function sha512(bytes) {
    var ml = bytes.length * 8;
    var msg = bytes.slice();
    msg.push(0x80);
    while ((msg.length % 128) !== 112) msg.push(0);
    for (var z = 0; z < 8; z++) msg.push(0);
    var hi = Math.floor(ml / 4294967296);
    var lo = ml >>> 0;
    msg.push((hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff);
    msg.push((lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff);

    var h = [
        [0x6a09e667, 0xf3bcc908], [0xbb67ae85, 0x84caa73b],
        [0x3c6ef372, 0xfe94f82b], [0xa54ff53a, 0x5f1d36f1],
        [0x510e527f, 0xade682d1], [0x9b05688c, 0x2b3e6c1f],
        [0x1f83d9ab, 0xfb41bd6b], [0x5be0cd19, 0x137e2179]
    ];
    var w = new Array(80);

    for (var offset = 0; offset < msg.length; offset += 128) {
        for (var i = 0; i < 16; i++) {
            var j = offset + i * 8;
            w[i] = [
                ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) >>> 0,
                ((msg[j + 4] << 24) | (msg[j + 5] << 16) | (msg[j + 6] << 8) | msg[j + 7]) >>> 0
            ];
        }
        for (var i2 = 16; i2 < 80; i2++) {
            var s0 = u64Xor3(u64Rotr(w[i2 - 15], 1), u64Rotr(w[i2 - 15], 8), u64Shr(w[i2 - 15], 7));
            var s1 = u64Xor3(u64Rotr(w[i2 - 2], 19), u64Rotr(w[i2 - 2], 61), u64Shr(w[i2 - 2], 6));
            w[i2] = u64Add4(w[i2 - 16], s0, w[i2 - 7], s1);
        }

        var a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (var t = 0; t < 80; t++) {
            var S1 = u64Xor3(u64Rotr(e, 14), u64Rotr(e, 18), u64Rotr(e, 41));
            var ch = [((e[0] & f[0]) ^ ((~e[0]) & g[0])) >>> 0, ((e[1] & f[1]) ^ ((~e[1]) & g[1])) >>> 0];
            var temp1 = u64Add5(hh, S1, ch, K512[t], w[t]);
            var S0 = u64Xor3(u64Rotr(a, 28), u64Rotr(a, 34), u64Rotr(a, 39));
            var maj = [
                ((a[0] & b[0]) ^ (a[0] & c[0]) ^ (b[0] & c[0])) >>> 0,
                ((a[1] & b[1]) ^ (a[1] & c[1]) ^ (b[1] & c[1])) >>> 0
            ];
            var temp2 = u64Add(S0, maj);

            hh = g; g = f; f = e; e = u64Add(d, temp1);
            d = c; c = b; b = a; a = u64Add(temp1, temp2);
        }
        h[0] = u64Add(h[0], a); h[1] = u64Add(h[1], b); h[2] = u64Add(h[2], c); h[3] = u64Add(h[3], d);
        h[4] = u64Add(h[4], e); h[5] = u64Add(h[5], f); h[6] = u64Add(h[6], g); h[7] = u64Add(h[7], hh);
    }

    var out = [];
    for (var wi = 0; wi < 8; wi++) {
        out.push(
            (h[wi][0] >>> 24) & 0xff, (h[wi][0] >>> 16) & 0xff, (h[wi][0] >>> 8) & 0xff, h[wi][0] & 0xff,
            (h[wi][1] >>> 24) & 0xff, (h[wi][1] >>> 16) & 0xff, (h[wi][1] >>> 8) & 0xff, h[wi][1] & 0xff
        );
    }
    return out;
}

function hmac(algorithm, keyBytes, msgBytes) {
    var algo = (algorithm || "SHA1").toUpperCase();
    var hashFn = sha1;
    var blockSize = 64;
    if (algo === "SHA256") {
        hashFn = sha256;
        blockSize = 64;
    } else if (algo === "SHA512") {
        hashFn = sha512;
        blockSize = 128;
    }

    var key = keyBytes.length > blockSize ? hashFn(keyBytes) : keyBytes.slice();
    while (key.length < blockSize) key.push(0);

    var oPad = new Array(blockSize);
    var iPad = new Array(blockSize);
    for (var i = 0; i < blockSize; i++) {
        oPad[i] = key[i] ^ 0x5c;
        iPad[i] = key[i] ^ 0x36;
    }
    var inner = hashFn(iPad.concat(msgBytes));
    return hashFn(oPad.concat(inner));
}

function generateHOTP(secret, counter, digits, algorithm) {
    var d = digits || 6;
    var keyBytes = Array.isArray(secret) ? secret : base32Decode(secret);
    var hi = Math.floor(counter / 4294967296);
    var lo = counter >>> 0;
    var msg = [
        (hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff,
        (lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff
    ];
    var digest = hmac(algorithm || "SHA1", keyBytes, msg);
    var offset = digest[digest.length - 1] & 0x0f;
    var binCode = (
        ((digest[offset] & 0x7f) << 24) |
        ((digest[offset + 1] & 0xff) << 16) |
        ((digest[offset + 2] & 0xff) << 8) |
        (digest[offset + 3] & 0xff)
    ) >>> 0;
    var mod = Math.pow(10, d);
    var str = String(binCode % mod);
    while (str.length < d) str = "0" + str;
    return str;
}

function generateTOTP(secret, period, digits, algorithm, nowMs) {
    var p = (period && period > 0) ? period : 30;
    var t = (nowMs === undefined || nowMs === null) ? Date.now() : nowMs;
    var counter = Math.floor(t / 1000 / p);
    return generateHOTP(secret, counter, digits || 6, algorithm || "SHA1");
}

function generateAccountCode(account, nowMs) {
    if (!account) return "";
    if (account.type === "hotp") {
        return generateHOTP(account.secret, account.counter || 0, account.digits || 6, account.algorithm || "SHA1");
    }
    return generateTOTP(account.secret, account.period || 30, account.digits || 6, account.algorithm || "SHA1", nowMs);
}

function getTotpTiming(period, nowMs) {
    var p = (period && period > 0) ? period : 30;
    var t = (nowMs === undefined || nowMs === null) ? Date.now() : nowMs;
    var periodMs = p * 1000;
    var elapsedMs = ((t % periodMs) + periodMs) % periodMs;
    var remainingMs = periodMs - elapsedMs;
    return {
        period: p,
        remainingMs: remainingMs,
        remainingSec: Math.ceil(remainingMs / 1000),
        fractionRemaining: remainingMs / periodMs,
        counter: Math.floor(t / periodMs)
    };
}

function formatCode(code) {
    if (!code) return "";
    if (code.length === 6) return code.slice(0, 3) + " " + code.slice(3);
    if (code.length === 8) return code.slice(0, 4) + " " + code.slice(4);
    return code;
}
