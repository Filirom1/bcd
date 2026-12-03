import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import ItemBarcodeInput from '../../../../src/bcd_web_vue/js/components/cataloging/ItemBarcodeInput.js';
import CoverPickerModal from '../../../../src/bcd_web_vue/js/components/cataloging/CoverPickerModal.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useAppState } from '../../../../src/bcd_web_vue/js/composables/useAppState.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';
import { resetOpenApiDocumentCache } from '../../../../src/bcd_web_vue/js/api/openapiConstraints.js';

const ShelfLocationPickerStub = {
    setup(_props, { expose }) {
        expose({
            focus: () => document.querySelector('[data-testid="shelf-location-input"]')?.focus()
        });
    },
    template: '<input data-testid="shelf-location-input" />'
};

function mountInput(props = {}, mountOptions = {}) {
    return mount(ItemBarcodeInput, {
        props: {
            recordId: 42,
            recordTitle: 'Le Petit Prince',
            recordAuthors: ['Antoine de Saint-Exupéry'],
            ...props
        },
        global: {
            mocks: { $t: key => key },
            stubs: {
                DeweyPicker: true,
                ShelfLocationPicker: ShelfLocationPickerStub
            }
        },
        ...mountOptions
    });
}

beforeEach(() => {
    resetOpenApiDocumentCache();
    vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
        if (endpoint === '/openapi.json') {
            return {
                paths: {
                    '/api/v1/catalog/items': {
                        post: {
                            requestBody: {
                                content: {
                                    'application/json': { schema: { $ref: '#/components/schemas/ItemCreate' } }
                                }
                            }
                        }
                    }
                },
                components: {
                    schemas: {
                        ItemCreate: {
                            type: 'object',
                            properties: {
                                item_id: { type: 'string', maxLength: 20 },
                                call_number: { anyOf: [{ type: 'string', maxLength: 50 }, { type: 'null' }] },
                                shelf_location: { anyOf: [{ type: 'string', maxLength: 100 }, { type: 'null' }] },
                                funding_source: { anyOf: [{ type: 'string', maxLength: 100 }, { type: 'null' }] }
                            }
                        }
                    }
                }
            };
        }
        return [];
    });
    vi.spyOn(apiClient, 'post').mockImplementation(async (endpoint, data) => {
        if (endpoint === '/catalog/items') {
            return { id: 1, item_id: data.item_id, status: 'available' };
        }
        return {};
    });
    const { saveSettings } = useAppState();
    saveSettings({
        catalog_call_number_rules: JSON.stringify([
            { medium_type: 'Book', pattern: '{AUT3}' }
        ]),
        catalog_shelf_locations: [
            { label: 'Romans', color: '#c0392b' }
        ]
    });
});

afterEach(() => {
    resetOpenApiDocumentCache();
    vi.restoreAllMocks();
    const { clearStorage } = useAppState();
    clearStorage();
    useNotification().clear();
});

describe('ItemBarcodeInput', () => {
    it('shows the record cover and hides it safely when the image fails', async () => {
        const wrapper = mountInput({ recordCoverImage: 'prince.jpg' });
        await flushPromises();

        const cover = wrapper.get('[data-testid="record-cover"]');
        expect(cover.attributes('src')).toBe('/covers/prince.jpg');
        expect(wrapper.get('#item-barcode-input').exists()).toBe(true);

        await cover.trigger('error');
        expect(cover.element.style.display).toBe('none');
        expect(wrapper.get('#item-barcode-input').exists()).toBe(true);
    });

    it('falls back to a remote cover before hiding a failed local cover', async () => {
        const wrapper = mountInput({
            recordCoverImage: 'missing.jpg',
            recordCoverUrl: 'https://books.example/cover.jpg'
        });
        await flushPromises();
        const cover = wrapper.get('[data-testid="record-cover"]');

        await cover.trigger('error');
        expect(cover.attributes('src')).toBe('https://books.example/cover.jpg');
        expect(cover.element.style.display).not.toBe('none');

        await cover.trigger('error');
        expect(cover.element.style.display).toBe('none');
    });

    it('opens the cover picker from the cataloging cover and persists the selected cover', async () => {
        vi.spyOn(apiClient, 'postEventStream').mockResolvedValue({
            identifier: '9782070612758', providers: []
        });
        const updatedRecord = {
            id: 42, cover_image: 'new-cover.jpg', cover_url: 'https://books.example/new.jpg'
        };
        const patch = vi.spyOn(apiClient, 'patch').mockResolvedValue(updatedRecord);
        const wrapper = mountInput({ recordCoverImage: 'old-cover.jpg' });
        await flushPromises();

        await wrapper.get('[data-testid="record-cover-trigger"]').trigger('click');
        await flushPromises();
        const picker = wrapper.findComponent(CoverPickerModal);
        expect(picker.props('open')).toBe(true);
        expect(apiClient.postEventStream).toHaveBeenCalledWith(
            '/catalog/records/42/cover-options/stream', {}, {}, expect.any(Object)
        );

        const selection = {
            source: 'google_books',
            identifier: '9782070612758',
            cover_url: 'https://books.example/new.jpg'
        };
        picker.vm.$emit('select', selection);
        await flushPromises();

        expect(patch).toHaveBeenCalledWith('/catalog/records/42', { cover_selection: selection });
        expect(wrapper.emitted('cover-updated')).toEqual([[updatedRecord]]);
    });

    it('reloads existing copies and resets the scan session when the record changes', async () => {
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/catalog/bibliographic/42/items') return [{ item_id: 'OLD-42' }];
            if (endpoint === '/catalog/bibliographic/43/items') return [{ item_id: 'OLD-43' }];
            return {};
        });
        const wrapper = mountInput();
        await flushPromises();
        wrapper.vm.createdItems.push({ item_id: 'NEW-42' });
        wrapper.vm.barcode = 'PENDING-42';

        await wrapper.setProps({ recordId: 43, recordTitle: 'Another book' });
        await flushPromises();

        expect(wrapper.vm.existingItems).toEqual([{ item_id: 'OLD-43' }]);
        expect(wrapper.vm.createdItems).toEqual([]);
        expect(wrapper.vm.barcode).toBe('');
    });

    it('blocks generated overlong call numbers before sending an item request', async () => {
        const wrapper = mountInput();
        await flushPromises();
        const postSpy = vi.spyOn(apiClient, 'post');

        wrapper.vm.barcode = 'BCD000125';
        wrapper.vm.callNumber = 'A'.repeat(51);
        await wrapper.vm.createItem();

        expect(postSpy).not.toHaveBeenCalledWith('/catalog/items', expect.anything());
        expect(wrapper.vm.constraintErrors.call_number).toContain('validation.max_length');
        expect(wrapper.get('.invalid-feedback').text()).toContain('validation.max_length');
    });

    it('reports generated overlong values through native form validity', async () => {
        const wrapper = mountInput({}, {
            global: {
                mocks: { $t: key => key },
                stubs: { DeweyPicker: false, ShelfLocationPicker: ShelfLocationPickerStub }
            }
        });
        await flushPromises();
        const form = wrapper.get('form').element;
        const reportValidity = vi.spyOn(form, 'reportValidity').mockReturnValue(false);
        const postSpy = vi.spyOn(apiClient, 'post');

        wrapper.vm.barcode = 'BCD000125';
        wrapper.vm.callNumber = 'A'.repeat(51);
        await wrapper.vm.$nextTick();
        await wrapper.get('form').trigger('submit');

        const callNumberInput = wrapper.get('input[name="call_number"]').element;
        expect(postSpy).not.toHaveBeenCalledWith('/catalog/items', expect.anything());
        expect(callNumberInput.validity.customError).toBe(true);
        expect(callNumberInput.getAttribute('aria-invalid')).toBe('true');
        expect(form.classList.contains('was-validated')).toBe(true);
        expect(reportValidity).toHaveBeenCalledOnce();
    });

    it('creates physical item for a record when barcode is submitted', async () => {
        const postSpy = vi.spyOn(apiClient, 'post');
        const wrapper = mountInput();
        await flushPromises();

        wrapper.vm.barcode = 'BCD000123';
        await wrapper.vm.createItem();

        expect(postSpy).toHaveBeenCalledWith('/catalog/items', expect.objectContaining({
            bibliographic_record_id: 42,
            item_id: 'BCD000123'
        }));
        expect(wrapper.emitted('item-created')).toHaveLength(1);

        const copiesList = wrapper.findComponent({ name: 'CopiesList' });
        copiesList.vm.$emit('checkout', { item_id: 'BCD000123' });
        expect(wrapper.emitted('checkout-item')).toEqual([[{ item_id: 'BCD000123' }]]);
    });

    it('creates the next physical item when Enter is pressed in the barcode field', async () => {
        const wrapper = mountInput();
        await flushPromises();
        wrapper.vm.barcode = 'BCD000124';

        await wrapper.get('#item-barcode-input').trigger('keydown', { key: 'Enter' });
        await flushPromises();

        expect(apiClient.post).toHaveBeenCalledWith('/catalog/items', expect.objectContaining({
            bibliographic_record_id: 42,
            item_id: 'BCD000124'
        }));
    });

    it('focuses the barcode input on mount and after a failed scan', async () => {
        const wrapper = mountInput({}, { attachTo: document.body });
        await flushPromises();

        const input = wrapper.get('#item-barcode-input').element;
        expect(document.activeElement).toBe(input);

        vi.mocked(apiClient.post).mockRejectedValueOnce({ code: 'duplicate_item_id' });
        wrapper.vm.barcode = 'DUPLICATE';
        await wrapper.vm.createItem();
        await flushPromises();

        expect(document.activeElement).toBe(input);
        wrapper.unmount();
    });

    it('computes suggested call number based on authors correctly (AUT3)', async () => {
        const wrapper = mountInput();
        await flushPromises();

        // "Saint-Exupéry" -> "SAINTEXUPERY" -> first 3 letters "SAI"
        expect(wrapper.vm.callNumber).toBe('SAI');
    });

    it('handles accented characters and names with commas correctly', async () => {
        const wrapper = mountInput({
            recordAuthors: ['Hébert, Jean-Marc']
        });
        await flushPromises();

        // "Hébert" -> "HEBERT" -> first 3 letters "HEB"
        expect(wrapper.vm.callNumber).toBe('HEB');
    });

    it('processes custom call number rule patterns correctly', async () => {
        const { saveSettings } = useAppState();
        saveSettings({
            catalog_call_number_rules: JSON.stringify([
                { medium_type: 'Book', pattern: '{DEWEY} {SER3} {TIT1}' }
            ])
        });

        const wrapper = mountInput({
            recordTitle: 'La gloire de mon père',
            recordAuthors: ['Marcel Pagnol'],
            recordCollection: 'La Bibliothèque Rose',
            recordDeweyNumber: '840',
            recordMediumType: 'Book'
        });
        await flushPromises();

        // DEWEY -> "840"
        // SER3 -> "BIB" (strips "La " from "La Bibliothèque Rose")
        // TIT1 -> "G" (strips "La " from "La gloire de mon père" -> "gloire..." -> first letter "G")
        expect(wrapper.vm.callNumber).toBe('840 BIB G');
    });

    it('recalculates the call number when the shelf location changes', async () => {
        const { saveSettings } = useAppState();
        saveSettings({
            catalog_shelf_locations: [
                { label: 'Romans', color: null },
                { label: 'Documentaires', color: null }
            ],
            catalog_call_number_rules: [
                { medium_type: null, shelf_location: 'Romans', pattern: 'R {AUT3}' },
                { medium_type: null, shelf_location: 'Documentaires', pattern: '{DEWEY} {AUT3}' }
            ]
        });

        const wrapper = mountInput({ recordDeweyNumber: '500' });
        await flushPromises();

        expect(wrapper.vm.callNumber).toBe('SAI');
        wrapper.vm.shelfLocation = 'Romans';
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.callNumber).toBe('R SAI');
    });

    it('recalculates after the suggested shelf location is prefilled', async () => {
        const { saveSettings } = useAppState();
        saveSettings({
            catalog_shelf_locations: [{ label: 'Romans', color: null }],
            catalog_call_number_rules: [
                { medium_type: null, shelf_location: 'Romans', pattern: 'R {AUT3}' }
            ]
        });

        const wrapper = mountInput({ recordMediumType: 'Roman' });
        await flushPromises();

        expect(wrapper.vm.shelfLocation).toBe('Romans');
        expect(wrapper.vm.callNumber).toBe('R SAI');
    });

    it('rejects an empty barcode and keeps the form available for cancellation', async () => {
        const wrapper = mountInput();
        await flushPromises();
        await wrapper.vm.createItem();

        expect(apiClient.post).not.toHaveBeenCalledWith('/catalog/items', expect.anything());
        expect(useNotification().notifications.value).toContainEqual(
            expect.objectContaining({ type: 'error', message: 'cataloging.error_no_barcode' })
        );
        wrapper.vm.finish();
        expect(wrapper.emitted('done')).toHaveLength(1);
    });

    it('sends optional fields and loanability when creating an item', async () => {
        const postSpy = vi.mocked(apiClient.post);
        const wrapper = mountInput();
        await flushPromises();
        wrapper.vm.barcode = 'I-002';
        wrapper.vm.shelfLocation = 'Romans';
        wrapper.vm.callNumber = 'R SAI';
        wrapper.vm.fundingSource = 'Donation';
        wrapper.vm.condition = 'damaged';
        wrapper.vm.loanable = false;
        await wrapper.vm.createItem();

        expect(postSpy).toHaveBeenCalledWith('/catalog/items', expect.objectContaining({
            item_id: 'I-002', bibliographic_record_id: 42,
            shelf_location: 'Romans', call_number: 'R SAI',
            funding_source: 'Donation', condition: 'damaged', loanable: false
        }));
        expect(wrapper.vm.itemCount).toBe(1);
        expect(wrapper.vm.barcode).toBe('');
    });

    it('reports duplicate barcode and generic server errors', async () => {
        const postSpy = vi.mocked(apiClient.post);
        const wrapper = mountInput();
        await flushPromises();
        postSpy.mockRejectedValueOnce({ code: 'duplicate_item_id' });
        wrapper.vm.barcode = 'DUPLICATE';
        await wrapper.vm.createItem();
        expect(useNotification().notifications.value).toContainEqual(
            expect.objectContaining({ type: 'error', message: 'cataloging.error_barcode_exists' })
        );

        postSpy.mockRejectedValueOnce(new Error('server error'));
        wrapper.vm.barcode = 'ERROR';
        await wrapper.vm.createItem();
        expect(wrapper.vm.loading).toBe(false);
    });

    it('orders periodical location, issue number, and barcode and focuses the location first', async () => {
        const wrapper = mountInput(
            { recordIdentifierType: 'issn' },
            { attachTo: document.body }
        );
        await flushPromises();

        const location = wrapper.get('[data-testid="shelf-location-input"]').element;
        const issue = wrapper.get('#periodical-issue-number').element;
        const barcode = wrapper.get('#item-barcode-input').element;
        expect(location.compareDocumentPosition(issue) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(issue.compareDocumentPosition(barcode) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(document.activeElement).toBe(location);
        wrapper.unmount();
    });

    it('requires an issue number for periodicals and clears it after creation', async () => {
        const postSpy = vi.mocked(apiClient.post);
        const wrapper = mountInput({ recordIdentifierType: 'issn' });
        await flushPromises();
        wrapper.vm.callNumber = '';
        wrapper.vm.barcode = 'ISSUE-1';
        await wrapper.vm.createItem();
        expect(postSpy.mock.calls.filter(([endpoint]) => endpoint === '/catalog/items')).toHaveLength(0);
        expect(useNotification().notifications.value).toContainEqual(
            expect.objectContaining({ type: 'error', message: 'periodical.required' })
        );

        wrapper.vm.callNumber = '42';
        await wrapper.vm.createItem();
        expect(postSpy).toHaveBeenCalledWith('/catalog/items', expect.objectContaining({ item_id: 'ISSUE-1', call_number: '42' }));
        expect(wrapper.vm.callNumber).toBe('');
    });

    it('loads other copies of the notice and lets the librarian edit them', async () => {
        const existing = {
            id: 7,
            item_id: 'OLD-1',
            shelf_location: 'Romans',
            call_number: 'R SAI',
            status: 'available'
        };
        const getSpy = vi.spyOn(apiClient, 'get').mockResolvedValue([existing]);
        const wrapper = mountInput();
        await flushPromises();

        expect(getSpy).toHaveBeenCalledWith(
            '/catalog/bibliographic/42/items',
            {},
            { skipGlobalLoading: true }
        );
        expect(wrapper.vm.existingItems).toEqual([existing]);
        expect(wrapper.find('.copies-list').text()).toContain('OLD-1');
        expect(wrapper.findComponent({ name: 'CopiesList' }).props('settings')).toEqual(
            expect.objectContaining({
                catalog_shelf_locations: [{ label: 'Romans', color: '#c0392b' }]
            })
        );

        wrapper.vm.editItem(existing);
        expect(wrapper.vm.editingItem).toEqual(existing);
        expect(wrapper.vm.showItemEditModal).toBe(true);
        wrapper.vm.handleItemSaved({ ...existing, shelf_location: 'Documentaires' });
        expect(wrapper.vm.existingItems[0].shelf_location).toBe('Documentaires');
    });

    it('paginates the reusable copy recap', async () => {
        const existing = Array.from({ length: 26 }, (_, index) => ({
            id: index + 1,
            item_id: `OLD-${index + 1}`,
            status: 'available'
        }));
        vi.spyOn(apiClient, 'get').mockResolvedValue(existing);
        const wrapper = mountInput();
        await flushPromises();

        expect(wrapper.findAll('.copies-list tbody tr')).toHaveLength(25);
        const pagination = wrapper.findComponent({ name: 'Pagination' });
        expect(pagination.exists()).toBe(true);
        pagination.vm.goToPage(2);
        await wrapper.vm.$nextTick();
        expect(wrapper.findAll('.copies-list tbody tr')).toHaveLength(1);
        expect(wrapper.find('.copies-list tbody tr').text()).toContain('OLD-26');
    });

    it('updates and deletes created items with confirmation', async () => {
        const deleteSpy = vi.spyOn(apiClient, 'delete').mockResolvedValue(null);
        const wrapper = mountInput();
        await flushPromises();
        wrapper.vm.createdItems = [{ item_id: 'I-1', status: 'available' }];
        wrapper.vm.editItem(wrapper.vm.createdItems[0]);
        expect(wrapper.vm.showItemEditModal).toBe(true);
        wrapper.vm.handleItemSaved({ item_id: 'I-1', status: 'on_loan' });
        expect(wrapper.vm.createdItems[0].status).toBe('on_loan');

        vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true));
        await wrapper.vm.deleteItem(wrapper.vm.createdItems[0]);
        expect(deleteSpy).not.toHaveBeenCalled();
        await wrapper.vm.deleteItem(wrapper.vm.createdItems[0]);
        expect(deleteSpy).toHaveBeenCalledWith('/catalog/items/I-1');
        expect(wrapper.vm.createdItems).toEqual([]);
    });

    it('emits edit-record and handles scanner Enter events', async () => {
        const wrapper = mountInput();
        await flushPromises();
        await wrapper.get('button').trigger('click');
        expect(wrapper.emitted('edit-record')).toHaveLength(1);
        const createSpy = vi.spyOn(wrapper.vm, 'createItem');
        wrapper.vm.handleKeypress({ key: 'Escape', preventDefault: vi.fn() });
        expect(createSpy).not.toHaveBeenCalled();
    });
});
