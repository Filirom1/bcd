import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import BorrowerAddForm from '../../../../src/bcd_web_vue/js/components/borrowers/BorrowerAddForm.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { primeOpenApiCache, resetOpenApiDocumentCache } from '../../helpers/openapi.js';
import { useAppState } from '../../../../src/bcd_web_vue/js/composables/useAppState.js';
import { events } from '../../../../src/bcd_web_vue/js/utils/events.js';

function mountAddForm(props = {}) {
    return mount(BorrowerAddForm, {
        props: {
            show: true,
            ...props
        },
        global: {
            mocks: { $t: key => key },
            stubs: {
                teleport: true,
                BorrowerFields: true
            }
        }
    });
}

beforeEach(async () => {
    await primeOpenApiCache();
    const fetchMock = vi.fn().mockImplementation(async (url) => {
        if (url.includes('/api/v1/openapi.json')) {
            return new Response(JSON.stringify({
                paths: {
                    '/api/v1/borrowers': {
                        post: {
                            requestBody: {
                                content: {
                                    'application/json': { schema: { $ref: '#/components/schemas/BorrowerCreate' } }
                                }
                            }
                        }
                    }
                },
                components: {
                    schemas: {
                        BorrowerCreate: {
                            type: 'object',
                            properties: {
                                borrower_id: { type: 'string', maxLength: 20 },
                                first_name: { type: 'string', maxLength: 100 },
                                last_name: { type: 'string', maxLength: 100 }
                            },
                            'x-bcd-derived-string-constraints': [{
                                field: 'full_name', fields: ['first_name', 'last_name'], separator: ' ', maxLength: 200
                            }]
                        }
                    }
                }
            }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (url.includes('/api/v1/classes')) {
            return new Response(JSON.stringify([{ id: 8, name: 'CM2' }]), { status: 200 });
        }
        if (url.includes('/api/v1/borrowers/next-available-id')) {
            return new Response(JSON.stringify({ next_id: 'B-105' }), { status: 200 });
        }
        return new Response(JSON.stringify({ id: 10, borrower_id: 'B-105' }), { status: 201 });
    });
    vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
    resetOpenApiDocumentCache();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

describe('BorrowerAddForm', () => {
    it('initializes and pre-fills next available ID when shown', async () => {
        const wrapper = mountAddForm({ show: false });
        await flushPromises();

        expect(wrapper.vm.formData.borrower_id).toBe('');

        // Switch show to true to trigger load next available ID
        await wrapper.setProps({ show: true });
        await flushPromises();

        expect(wrapper.vm.formData.borrower_id).toBe('B-105');
        expect(wrapper.vm.classes).toEqual([{ id: 8, name: 'CM2' }]);
    });

    it('triggers client-side required field validations', async () => {
        const wrapper = mountAddForm({ show: true });
        await flushPromises();

        wrapper.vm.formData.first_name = '';
        wrapper.vm.formData.last_name = '';

        await wrapper.vm.handleSubmit();

        expect(wrapper.vm.errors.first_name).toBe('admin.borrower.validation.first_name_required');
        expect(wrapper.vm.errors.last_name).toBe('admin.borrower.validation.last_name_required');
        expect(wrapper.emitted('created')).toBeUndefined();
    });

    it('blocks a generated full name that exceeds the persisted limit', async () => {
        const post = vi.spyOn(apiClient, 'post');
        const wrapper = mountAddForm({ show: true });
        await flushPromises();
        wrapper.vm.formData.borrower_id = 'B-105';
        wrapper.vm.formData.first_name = 'F'.repeat(100);
        wrapper.vm.formData.last_name = 'L'.repeat(100);

        await wrapper.vm.handleSubmit();

        expect(post).not.toHaveBeenCalledWith('/borrowers', expect.anything());
        expect(wrapper.vm.errors.last_name).toContain('validation.max_length');
    });

    it('submits a POST request on successful submit and emits created', async () => {
        const emitSpy = vi.spyOn(events, 'emit');
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: 10, borrower_id: 'B-105' }), { status: 201 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper = mountAddForm({ show: true });
        await flushPromises();

        wrapper.vm.formData.borrower_id = 'B-105';
        wrapper.vm.formData.first_name = 'Lucas';
        wrapper.vm.formData.last_name = 'Martin';

        await wrapper.vm.handleSubmit();
        await flushPromises();

        expect(fetchMock).toHaveBeenLastCalledWith(
            expect.stringContaining('/api/v1/borrowers'),
            expect.objectContaining({
                method: 'POST',
                body: JSON.stringify({
                    borrower_id: 'B-105',
                    first_name: 'Lucas',
                    last_name: 'Martin',
                    role: 'student',
                    class_id: null,
                    email: '',
                    phone: '',
                    notes: ''
                })
            })
        );
        expect(wrapper.emitted('created')).toEqual([[{ id: 10, borrower_id: 'B-105' }]]);
        expect(emitSpy).toHaveBeenCalledWith('borrowers:refresh');
    });
});
