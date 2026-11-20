// @ts-check
/**
 * One-shot navigation handoff for an explicitly selected batch.
 * The payload lives in sessionStorage so IDs are not exposed in the route URL.
 */
const STORAGE_PREFIX = 'bcd_selection_transfer:';
const MAX_AGE_MS = 30 * 60 * 1000;
export const SELECTION_RECORD_BATCH_LIMIT = 500;
export const SELECTION_ITEM_BATCH_LIMIT = 5000;

/** @template T @param {T[]} values @param {number} limit @returns {T[][]} */
export function splitSelectionIntoBatches(values, limit) {
    if (!Number.isInteger(limit) || limit <= 0) {
        throw new RangeError('Selection batch limit must be a positive integer');
    }
    const batches = [];
    for (let offset = 0; offset < values.length; offset += limit) {
        batches.push(values.slice(offset, offset + limit));
    }
    return batches;
}

function purgeExpiredTransfers(now = Date.now()) {
    try {
        for (let index = globalThis.sessionStorage.length - 1; index >= 0; index -= 1) {
            const key = globalThis.sessionStorage.key(index);
            if (!key?.startsWith(STORAGE_PREFIX)) continue;
            try {
                const stored = globalThis.sessionStorage.getItem(key);
                if (stored === null) {
                    globalThis.sessionStorage.removeItem(key);
                    continue;
                }
                const payload = JSON.parse(stored);
                if (!Number.isFinite(payload.created_at) || now - payload.created_at > MAX_AGE_MS) {
                    globalThis.sessionStorage.removeItem(key);
                }
            } catch {
                globalThis.sessionStorage.removeItem(key);
            }
        }
    } catch {
        // Storage may be unavailable; the actual write below reports that error.
    }
}

/** @param {unknown} ids */
const normalizeRecordIds = ids => [...new Set((Array.isArray(ids) ? ids : [])
    .map(Number)
    .filter(id => Number.isInteger(id) && id > 0))];
/** @param {unknown} ids */
const normalizeItemIds = ids => [...new Set((Array.isArray(ids) ? ids : [])
    .map(id => String(id).trim())
    .filter(Boolean))];

function createTransferId() {
    if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
    return `st-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

/**
 * Store a typed transfer and return the opaque route token.
 * @param {{ target: 'catalog'|'inventory'|'reports', source: string, record_ids?: (string|number)[], item_ids?: string[] }} transfer
 * @returns {string}
 */
export function storeSelectionTransfer(transfer) {
    if (!transfer || !['catalog', 'inventory', 'reports'].includes(transfer.target)) {
        throw new Error('A valid selection-transfer destination is required');
    }
    const record_ids = normalizeRecordIds(transfer.record_ids);
    const item_ids = normalizeItemIds(transfer.item_ids);
    if (Boolean(record_ids.length) === Boolean(item_ids.length)) {
        throw new Error('A transfer must contain exactly one entity scope');
    }
    if (transfer.target === 'catalog' && !record_ids.length) {
        throw new Error('Catalog transfers must contain bibliographic record IDs');
    }
    if (transfer.target === 'reports' && !item_ids.length) {
        throw new Error('Reports transfers must contain barcodes');
    }

    purgeExpiredTransfers();
    const token = createTransferId();
    const payload = {
        version: 1,
        target: transfer.target,
        source: String(transfer.source || 'unknown'),
        record_ids,
        item_ids,
        created_at: Date.now(),
    };
    try {
        globalThis.sessionStorage.setItem(`${STORAGE_PREFIX}${token}`, JSON.stringify(payload));
    } catch (error) {
        throw new Error('Could not store the selection transfer for this browser session', { cause: error });
    }
    return token;
}

/**
 * Navigate to the transfer destination using an opaque one-shot token.
 * @param {{ push: (location: { path: string, query: Record<string, string> }) => Promise<unknown> }} router
 * @param {Parameters<typeof storeSelectionTransfer>[0]} transfer
 */
export async function navigateWithSelectionTransfer(router, transfer) {
    const token = storeSelectionTransfer(transfer);
    const path = transfer.target === 'catalog' ? '/catalog'
        : transfer.target === 'reports' ? '/reports/usage' : '/inventory';
    try {
        await router.push({ path, query: { selection_transfer: token } });
    } catch (error) {
        globalThis.sessionStorage.removeItem(`${STORAGE_PREFIX}${token}`);
        throw error;
    }
}

/**
 * Consume and delete a one-shot selection transfer. Expired, malformed, or
 * wrong-destination transfers are ignored.
 * @param {unknown} token
 * @param {'catalog'|'inventory'|'reports'} expectedTarget
 */
export function consumeSelectionTransfer(token, expectedTarget) {
    if (typeof token !== 'string' || !/^[a-zA-Z0-9_-]{16,64}$/.test(token)) return null;
    const key = `${STORAGE_PREFIX}${token}`;
    let raw;
    try {
        raw = globalThis.sessionStorage.getItem(key);
        globalThis.sessionStorage.removeItem(key);
    } catch {
        return null;
    }
    if (!raw) return null;

    try {
        const payload = JSON.parse(raw);
        if (payload.version !== 1 || payload.target !== expectedTarget) return null;
        if (!Number.isFinite(payload.created_at) || Date.now() - payload.created_at > MAX_AGE_MS) return null;
        const record_ids = normalizeRecordIds(payload.record_ids);
        const item_ids = normalizeItemIds(payload.item_ids);
        if (Boolean(record_ids.length) === Boolean(item_ids.length)) return null;
        if (expectedTarget === 'catalog' && !record_ids.length) return null;
        if (expectedTarget === 'reports' && !item_ids.length) return null;
        return { ...payload, record_ids, item_ids };
    } catch {
        return null;
    }
}

/** Remove the opaque transfer token after the destination consumes it.
 * @param {Record<string, unknown>|null|undefined} query
 * @returns {Record<string, unknown>}
 */
export function withoutSelectionTransfer(query) {
    const { selection_transfer: _token, ...remaining } = query || {};
    return remaining;
}
