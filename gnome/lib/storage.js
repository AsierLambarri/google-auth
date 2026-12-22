import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Secret from 'gi://Secret?version=1';
import { accountFingerprint, normalizeAccount } from './otp.js';

export const VAULT_SCHEMA_NAME = 'org.gnome.shell.extensions.google-authenticator.vault';
export const VAULT_ATTRIBUTES = { vault: 'accounts-v1' };
export const VAULT_LABEL = 'Google Authenticator Accounts (GNOME Extension)';

const STATE_DIR = GLib.build_filenamev([GLib.get_user_data_dir(), 'google-authenticator-gnome']);
const REVISION_PATH = GLib.build_filenamev([STATE_DIR, 'revision']);

function getVaultSchema() {
    return new Secret.Schema(
        VAULT_SCHEMA_NAME,
        Secret.SchemaFlags.NONE,
        { vault: Secret.SchemaAttributeType.STRING }
    );
}

function lookupPasswordAsync(schema, attributes) {
    return new Promise((resolve, reject) => {
        Secret.password_lookup(schema, attributes, null, (_source, res) => {
            try {
                resolve(Secret.password_lookup_finish(res));
            } catch (err) {
                reject(err);
            }
        });
    });
}

function storePasswordAsync(schema, attributes, label, password) {
    return new Promise((resolve, reject) => {
        Secret.password_store(
            schema,
            attributes,
            Secret.COLLECTION_DEFAULT,
            label,
            password,
            null,
            (_source, res) => {
                try {
                    resolve(Secret.password_store_finish(res));
                } catch (err) {
                    reject(err);
                }
            }
        );
    });
}

export function touchRevisionMarker() {
    try {
        GLib.mkdir_with_parents(STATE_DIR, 0o700);
        const marker = `${Date.now()}-${GLib.uuid_string_random()}\n`;
        GLib.file_set_contents(REVISION_PATH, marker);
    } catch (err) {
        console.error('[GoogleAuthenticator] Failed to touch revision marker:', err);
    }
}

export async function loadAccounts() {
    const schema = getVaultSchema();
    const raw = await lookupPasswordAsync(schema, VAULT_ATTRIBUTES);
    if (!raw)
        return [];

    let parsed;
    try {
        parsed = JSON.parse(raw);
    } catch (err) {
        console.error('[GoogleAuthenticator] Corrupt vault JSON:', err);
        return [];
    }

    const list = Array.isArray(parsed) ? parsed : (Array.isArray(parsed.accounts) ? parsed.accounts : []);
    const accounts = [];
    for (const item of list) {
        try {
            accounts.push(normalizeAccount(item));
        } catch (err) {
            console.warn('[GoogleAuthenticator] Skipping invalid account entry:', err);
        }
    }
    return accounts;
}

export async function saveAccounts(accounts, { touchMarker = true } = {}) {
    const normalized = accounts.map(acc => normalizeAccount(acc));
    const payload = JSON.stringify({
        version: 1,
        updatedAt: Date.now(),
        accounts: normalized,
    });
    const schema = getVaultSchema();
    await storePasswordAsync(schema, VAULT_ATTRIBUTES, VAULT_LABEL, payload);
    if (touchMarker)
        touchRevisionMarker();
    return normalized;
}

export function mergeAccounts(existing, incoming) {
    const result = existing.map(a => normalizeAccount(a));
    const indexByFp = new Map();
    result.forEach((acc, idx) => indexByFp.set(accountFingerprint(acc), idx));

    let added = 0;
    let skipped = 0;

    for (const raw of incoming) {
        const acc = normalizeAccount(raw);
        const fp = accountFingerprint(acc);
        if (indexByFp.has(fp)) {
            skipped++;
        } else {
            indexByFp.set(fp, result.length);
            result.push(acc);
            added++;
        }
    }

    return { accounts: result, added, skipped };
}

export function watchVaultChanges(onChanged) {
    GLib.mkdir_with_parents(STATE_DIR, 0o700);
    const dirFile = Gio.File.new_for_path(STATE_DIR);
    let monitor = null;
    let debounceId = 0;

    try {
        monitor = dirFile.monitor_directory(Gio.FileMonitorFlags.NONE, null);
        monitor.connect('changed', (_mon, file, _otherFile, eventType) => {
            if (!file)
                return;
            if (file.get_basename() !== 'revision')
                return;
            if (
                eventType !== Gio.FileMonitorEvent.CHANGED &&
                eventType !== Gio.FileMonitorEvent.CREATED &&
                eventType !== Gio.FileMonitorEvent.CHANGES_DONE_HINT &&
                eventType !== Gio.FileMonitorEvent.MOVED_IN
            )
                return;

            if (debounceId) {
                GLib.source_remove(debounceId);
                debounceId = 0;
            }
            debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
                debounceId = 0;
                onChanged();
                return GLib.SOURCE_REMOVE;
            });
        });
    } catch (err) {
        console.error('[GoogleAuthenticator] Failed to watch vault changes:', err);
    }

    return () => {
        if (debounceId) {
            GLib.source_remove(debounceId);
            debounceId = 0;
        }
        if (monitor) {
            monitor.cancel();
            monitor = null;
        }
    };
}
