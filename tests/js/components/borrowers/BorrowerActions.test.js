import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import { makeBorrower } from '../../fixtures/borrowers.js';
import BorrowerActions from '../../../../src/bcd_web_vue/js/components/borrowers/BorrowerActions.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { primeOpenApiCache, resetOpenApiDocumentCache } from '../../helpers/openapi.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';

const borrower = makeBorrower({ borrower_id: 'B-201' });

function mountActions(value = borrower) {
    return mount(BorrowerActions, {
        props: { borrower: value },
        global: {
            stubs: { teleport: true }
        }
    });
}

beforeEach(async () => {
    await primeOpenApiCache();
});

afterEach(() => {
    resetOpenApiDocumentCache();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    useNotification().clear();
});

describe('BorrowerActions', () => {
    it('opens the block modal and requires a blocking reason', async () => {
        const wrapper = mountActions();

        await wrapper.get('button.btn-danger').trigger('click');
        expect(wrapper.vm.showBlockModal).toBe(true);

        await wrapper.vm.confirmBlock();

        expect(wrapper.vm.blockReasonError).toBe('borrowers.error_select_reason');
        expect(wrapper.emitted('action-completed')).toBeUndefined();
    });

    it('submits a block request with the selected reason and notes', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);
        const wrapper = mountActions();

        await wrapper.get('button.btn-danger').trigger('click');
        await wrapper.get('select').setValue('Lost Book');
        await wrapper.get('textarea').setValue('Not returned');
        await wrapper.get('form').trigger('submit');
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith(
            expect.stringContaining('/api/v1/borrowers/B-201/block?reason=Lost+Book+-+Not+returned'),
            expect.objectContaining({ method: 'POST' })
        );
        expect(wrapper.emitted('action-completed')).toEqual([['block']]);
    });

    it('uses the API reason limit and rejects an overlong combined reason without truncation', async () => {
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue({});
        const wrapper = mountActions();
        await flushPromises();

        await wrapper.get('button.btn-danger').trigger('click');
        await wrapper.get('select').setValue('Lost Book');
        expect(wrapper.get('textarea').attributes('maxlength')).toBe('188');
        wrapper.vm.blockNotes = 'x'.repeat(189);
        const form = wrapper.get('form').element;
        const textarea = wrapper.get('textarea').element;
        const originalSetCustomValidity = textarea.setCustomValidity.bind(textarea);
        const setCustomValidity = vi.spyOn(textarea, 'setCustomValidity').mockImplementation(originalSetCustomValidity);
        const reportValidity = vi.spyOn(form, 'reportValidity').mockReturnValue(false);
        await wrapper.vm.confirmBlock(form);
        await flushPromises();

        expect(post).not.toHaveBeenCalled();
        expect(reportValidity).toHaveBeenCalledOnce();
        expect(wrapper.vm.blockNotesError).toBe('');
        expect(setCustomValidity).toHaveBeenLastCalledWith('validation.max_length');
        expect(textarea.validity.customError).toBe(true);
        expect(form.classList.contains('was-validated')).toBe(true);
        expect(wrapper.vm.blockNotes).toHaveLength(189);
    });

    it('shows the unblock action for inactive borrowers', async () => {
        const wrapper = mountActions({ ...borrower, active: false });

        expect(wrapper.get('button.btn-success').exists()).toBe(true);
        await wrapper.get('button.btn-success').trigger('click');

        expect(wrapper.vm.showUnblockModal).toBe(true);
    });

    it('summarizes mixed renewal results with success and warning notifications', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            renewed_count: 1,
            failed_count: 1
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);
        const wrapper = mountActions({ ...borrower, current_loans_count: 2 });

        await wrapper.get('button.btn-primary').trigger('click');
        await flushPromises();

        expect(useNotification().notifications.value).toEqual(expect.arrayContaining([
            expect.objectContaining({
                type: 'warning',
                message: 'circulation.renewed_successfully, circulation.renewal_failed'
            })
        ]));
    });

    it('renews all current loans and emits completion', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            renewed_count: 2,
            failed_count: 0
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);
        const wrapper = mountActions({ ...borrower, current_loans_count: 2 });

        await wrapper.get('button.btn-primary').trigger('click');
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/api/v1/circulation/renew'), expect.objectContaining({
            method: 'POST',
            body: JSON.stringify({ borrower_id: 'B-201', item_ids: null })
        }));
        expect(wrapper.emitted('action-completed')).toEqual([['renew']]);
    });

    it('confirms an unblock request and resets its loading state', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);
        const wrapper = mountActions({ ...borrower, active: false });

        await wrapper.get('button.btn-success').trigger('click');
        await wrapper.get('.modal-footer .btn-success').trigger('click');
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/api/v1/borrowers/B-201/unblock'), expect.objectContaining({ method: 'POST' }));
        expect(wrapper.vm.unblockLoading).toBe(false);
        expect(wrapper.emitted('action-completed')).toEqual([['unblock']]);
    });

    it('handles no renewable items and network failures gracefully', async () => {
        const noRenewable = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            error_code: 'no_renewable_items', message: 'None'
        }), { status: 400, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', noRenewable);
        const wrapper = mountActions({ ...borrower, current_loans_count: 1 });

        await wrapper.vm.renewAll();
        await flushPromises();
        expect(wrapper.vm.renewLoading).toBe(false);
        expect(wrapper.emitted('action-completed')).toBeUndefined();

        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
        await wrapper.vm.renewAll();
        expect(wrapper.vm.renewLoading).toBe(false);
    });
});
