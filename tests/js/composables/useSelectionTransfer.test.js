import { afterEach, describe, expect, it, vi } from 'vitest';

import {
    consumeSelectionTransfer,
    navigateWithSelectionTransfer,
    storeSelectionTransfer,
} from '../../../src/bcd_web_vue/js/composables/useSelectionTransfer.js';

afterEach(() => {
    sessionStorage.clear();
    vi.restoreAllMocks();
});

describe('selection transfer', () => {
    it('stores an opaque, one-shot typed payload without putting IDs in the route', async () => {
        const push = vi.fn().mockResolvedValue();
        await navigateWithSelectionTransfer({ push }, {
            target: 'catalog',
            source: 'inventory',
            record_ids: [10, '10', 11],
        });

        const route = push.mock.calls[0][0];
        expect(route.path).toBe('/catalog');
        expect(route.query.selection_transfer).toMatch(/^[a-zA-Z0-9_-]{16,64}$/);
        expect(route.query).toEqual({ selection_transfer: route.query.selection_transfer });
        expect(consumeSelectionTransfer(route.query.selection_transfer, 'catalog')).toMatchObject({
            source: 'inventory',
            record_ids: [10, 11],
            item_ids: [],
        });
        expect(consumeSelectionTransfer(route.query.selection_transfer, 'catalog')).toBeNull();
    });

    it('sends selected barcodes to the Usage report using an opaque token', async () => {
        const push = vi.fn().mockResolvedValue();
        await navigateWithSelectionTransfer({ push }, {
            target: 'reports', source: 'inventory', item_ids: ['I-17', 'I-17', 'I-18'],
        });

        const route = push.mock.calls[0][0];
        expect(route.path).toBe('/reports/usage');
        expect(consumeSelectionTransfer(route.query.selection_transfer, 'reports')).toMatchObject({
            source: 'inventory', record_ids: [], item_ids: ['I-17', 'I-18'],
        });
    });

    it('rejects mixed scopes and notice IDs sent directly to Catalog', () => {
        expect(() => storeSelectionTransfer({
            target: 'catalog', source: 'reports', record_ids: [1], item_ids: ['I-1'],
        })).toThrow('exactly one entity scope');
        expect(() => storeSelectionTransfer({
            target: 'catalog', source: 'reports', item_ids: ['I-1'],
        })).toThrow('bibliographic record IDs');
    });

    it('purges stale session-storage transfers when creating a new handoff', () => {
        const staleKey = 'bcd_selection_transfer:stale-selection-transfer-token';
        sessionStorage.setItem(staleKey, JSON.stringify({ created_at: Date.now() - 31 * 60 * 1000 }));

        const token = storeSelectionTransfer({ target: 'catalog', source: 'reports', record_ids: [7] });

        expect(sessionStorage.getItem(staleKey)).toBeNull();
        expect(consumeSelectionTransfer(token, 'catalog')).toMatchObject({ record_ids: [7] });
    });

    it('discards transfers sent to the wrong destination and expired transfers', () => {
        const token = storeSelectionTransfer({ target: 'inventory', source: 'catalog', record_ids: [4] });
        expect(consumeSelectionTransfer(token, 'catalog')).toBeNull();

        const expired = storeSelectionTransfer({ target: 'inventory', source: 'catalog', record_ids: [5] });
        const key = Object.keys(sessionStorage).find(key => key.endsWith(expired));
        const payload = JSON.parse(sessionStorage.getItem(key));
        payload.created_at -= 31 * 60 * 1000;
        sessionStorage.setItem(key, JSON.stringify(payload));
        expect(consumeSelectionTransfer(expired, 'inventory')).toBeNull();
    });
});
