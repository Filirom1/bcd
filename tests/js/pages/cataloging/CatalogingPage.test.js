import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { defineComponent, h } from 'vue';
import { flushPromises, mount, shallowMount } from '@vue/test-utils';

import CatalogingPage from '../../../../src/bcd_web_vue/js/pages/CatalogingPage.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useKeyboardShortcuts } from '../../../../src/bcd_web_vue/js/composables/useKeyboardShortcuts.js';

const mountedWrappers = [];

function mountCatalogingPage(query = {}) {
    globalThis.__testRoute.query = query;
    const wrapper = shallowMount(CatalogingPage, {
        global: {
            stubs: { PageHeader: false, WorkflowStatusStepper: false },
            mocks: {
                $t: key => key
            }
        }
    });
    mountedWrappers.push(wrapper);
    return wrapper;
}

const record = {
    record_id: 42,
    title: 'Le Petit Prince',
    subtitle: 'Édition scolaire',
    medium_type: 'Book',
    identifier_type: 'isbn',
    dewey_number: '843',
    authors: ['Antoine de Saint-Exupéry'],
    collection: 'Romans',
    illustrators: ['Antoine de Saint-Exupéry']
};

beforeEach(() => {
    globalThis.__testRoute.query = {};
});

afterEach(() => {
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    globalThis.__testRoute.query = {};
    vi.restoreAllMocks();
});

describe('CatalogingPage', () => {
    it('uses Alt+N to confirm the selected notice while Compare is active', () => {
        const Harness = defineComponent({
            setup() {
                useKeyboardShortcuts();
                return () => h(CatalogingPage);
            }
        });
        const wrapper = mount(Harness, {
            global: {
                stubs: {
                    PageHeader: true, FindNotice: true, BibliographicForm: true,
                    ItemBarcodeInput: true, HelpPanel: true, WorkflowStatusStepper: true
                },
                mocks: { $t: key => key }
            }
        });
        mountedWrappers.push(wrapper);
        const page = wrapper.findComponent(CatalogingPage);
        const approveSelectedNotice = vi.fn();
        page.vm.noticeReviewActive = true;
        page.vm.findNoticeRef = { approveCandidateReview: approveSelectedNotice };
        const event = new KeyboardEvent('keydown', {
            key: 'n', altKey: true, bubbles: true, cancelable: true
        });

        document.dispatchEvent(event);

        expect(approveSelectedNotice).toHaveBeenCalledOnce();
        expect(event.defaultPrevented).toBe(true);
    });

    it('starts at ISBN lookup and moves to the bibliographic form after a successful lookup', () => {
        const wrapper = mountCatalogingPage();

        expect(wrapper.vm.state).toBe('find-notice');
        expect(wrapper.vm.showBackButton).toBe(false);
        expect(wrapper.vm.pageTitle).toBe('cataloging.find_notice_title');

        wrapper.vm.handleLookupSuccess({ isbn: '9782070612758', title: record.title });

        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.isbn).toBe('9782070612758');
        expect(wrapper.vm.bnfData).toEqual({ isbn: '9782070612758', title: record.title });
        expect(wrapper.vm.showBackButton).toBe(true);
        expect(wrapper.vm.pageTitle).toBe('cataloging.bibliographic_form_title');
    });

    it('keeps supported identifiers and opens the form for not-found and manual-entry workflows', () => {
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleLookupNotFound('9780000000000');
        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.bnfData).toBe(null);
        expect(wrapper.vm.isbn).toBe('9780000000000');

        wrapper.vm.resetWorkflow();
        wrapper.vm.handleManualEntry('123456789X');
        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.isbn).toBe('123456789X');
    });

    it('does not use a title search query as an ISBN', () => {
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleLookupNotFound({
            value: 'J-magazine',
            inputType: 'text',
            title: 'J-magazine'
        });

        expect(wrapper.vm.isbn).toBe('');
        expect(wrapper.vm.initialTitle).toBe('J-magazine');

        wrapper.vm.resetWorkflow();
        wrapper.vm.handleManualEntry({
            value: 'Jmagazine',
            inputType: 'text',
            title: 'Jmagazine'
        });

        expect(wrapper.vm.isbn).toBe('');
        expect(wrapper.vm.initialTitle).toBe('Jmagazine');
    });

    it('normalizes a newly created record and enters item creation', () => {
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleRecordCreated(record);

        expect(wrapper.vm.state).toBe('item-creation');
        expect(wrapper.vm.createdRecord).toEqual({
            id: 42,
            record_id: 42,
            title: record.title,
            subtitle: record.subtitle,
            medium_type: record.medium_type,
            identifier_type: record.identifier_type,
            dewey_number: record.dewey_number,
            authors: record.authors,
            collection: record.collection,
            illustrators: record.illustrators
        });
        expect(wrapper.vm.existingRecord).toBe(null);
        expect(wrapper.vm.pageTitle).toBe('cataloging.item_creation_title');
    });

    it('keeps a selected remote cover visible through copy creation', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.bnfData = {
            title: record.title,
            cover_url: 'https://books.example/cover.jpg'
        };
        wrapper.vm.handleRecordCreated(record);

        expect(wrapper.vm.createdRecord.cover_url).toBe('https://books.example/cover.jpg');
    });

    it('updates the cataloging record when a replacement cover is saved', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleRecordCreated({ ...record, cover_image: 'old-cover.jpg' });

        wrapper.vm.handleCoverUpdated({
            id: 42,
            cover_image: 'new-cover.jpg',
            cover_url: 'https://books.example/new-cover.jpg'
        });

        expect(wrapper.vm.createdRecord).toMatchObject({
            id: 42,
            cover_image: 'new-cover.jpg',
            cover_url: 'https://books.example/new-cover.jpg'
        });
    });

    it('opens checkout for a newly cataloged copy with its barcode prefilled', async () => {
        const push = vi.fn().mockResolvedValue(undefined);
        globalThis.__testRouter.push = push;
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleCheckoutItem({ item_id: 'BCD-123' });
        await flushPromises();

        expect(push).toHaveBeenCalledWith({
            name: 'checkout',
            query: { item_id: 'BCD-123' }
        });
    });

    it('does not navigate to checkout when the copy has no barcode', () => {
        const push = vi.fn();
        globalThis.__testRouter.push = push;
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleCheckoutItem({});

        expect(push).not.toHaveBeenCalled();
    });

    it('opens an existing record directly in item creation with fallback fields', () => {
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleExistingRecordFound({
            id: 9,
            title: 'Documentaire',
            medium_type: 'Book',
            identifier_type: 'isbn'
        });

        expect(wrapper.vm.state).toBe('item-creation');
        expect(wrapper.vm.createdRecord).toMatchObject({
            id: 9,
            title: 'Documentaire',
            subtitle: null,
            dewey_number: null,
            authors: [],
            collection: null,
            illustrators: []
        });
    });

    it('places the action to catalog another document in the page header', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        await wrapper.vm.$nextTick();

        const header = wrapper.find('.page-header');
        expect(header.text()).toContain('cataloging.catalog_another');
        expect(header.find('button').exists()).toBe(true);
    });

    it('keeps the stepper near the header and resets the URL to a clean lookup', () => {
        const replace = vi.fn().mockResolvedValue(undefined);
        globalThis.__testRouter.replace = replace;
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);

        const workflowCard = wrapper.get('[data-testid="cataloging-workflow-card"]');
        const stepper = workflowCard.get('[data-testid="cataloging-stepper"]');
        expect(stepper.classes()).toContain('flex-grow-1');
        expect(stepper.get('[role="group"]').classes())
            .toEqual(expect.arrayContaining(['d-flex', 'w-100']));
        expect(stepper.findAll('[role="group"] > button')).toHaveLength(5);
        stepper.findAll('[role="group"] > button').forEach(button => {
            expect(button.classes()).toContain('flex-fill');
        });
        expect(workflowCard.get('.card-body').exists()).toBe(true);
        expect(wrapper.find('[data-testid="cataloging-stepper"]').exists()).toBe(true);
        wrapper.vm.resetWorkflow();

        expect(replace).toHaveBeenLastCalledWith({
            query: { step: 'lookup' }
        });
        expect(wrapper.vm.state).toBe('find-notice');
    });

    it('marks Search progress active only while its page is visible', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleSearchState(true);
        await wrapper.vm.$nextTick();
        expect(wrapper.vm.activeWorkflowStep).toBe('find-notice');

        wrapper.vm.handleSearchProgressView(true);
        await wrapper.vm.$nextTick();
        expect(wrapper.vm.activeWorkflowStep).toBe('search-progress');
        const steps = wrapper.findAll('[data-testid="cataloging-stepper"] [role="group"] > button');
        expect(steps).toHaveLength(5);
        expect(steps[1].classes()).toContain('btn-primary');
        expect(steps[1].find('.spinner-border').exists()).toBe(true);
        expect(steps[1].text()).toContain('cataloging.step_searching');

        wrapper.vm.handleSearchProgressView(false);
        wrapper.vm.noticeReviewActive = true;
        await wrapper.vm.$nextTick();
        expect(wrapper.vm.activeWorkflowStep).toBe('notice-review');
    });

    it('can revisit Search progress from a later workflow stage', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        wrapper.vm.handleProviderStatus([{ source: 'google_books', status: 'found', resultCount: 1 }]);
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.catalogingWorkflowSteps[1]).toMatchObject({ id: 'search-progress', disabled: false });
        const stepButtons = wrapper.findAll('[data-testid="cataloging-stepper"] [role="group"] > button');
        expect(stepButtons[1].element.disabled).toBe(false);
        wrapper.vm.handleWorkflowStepAction('search-progress');
        await wrapper.vm.$nextTick();
        expect(wrapper.vm.state).toBe('find-notice');

        wrapper.vm.handleSearchProgressView(true);
        await wrapper.vm.$nextTick();
        expect(wrapper.vm.activeWorkflowStep).toBe('search-progress');
        expect(stepButtons[1].element.disabled).toBe(true);
        expect(stepButtons[4].element.disabled).toBe(false);
    });

    it('marks the comparison step active while the notice review is open', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.noticeReviewActive = true;
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.activeWorkflowStep).toBe('notice-review');
        const steps = wrapper.findAll('[data-testid="cataloging-stepper"] [role="group"] > button');
        expect(steps[0].classes()).toContain('btn-outline-secondary');
        expect(steps[2].classes()).toContain('btn-primary');
        expect(steps[2].text()).toContain('cataloging.step_compare');
    });

    it('uses a local match for adding copies while keeping Compare and Edit available', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        wrapper.vm.noticeReviewAvailable = true;
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.activeWorkflowStep).toBe('item-creation');
        const steps = wrapper.findAll('[data-testid="cataloging-stepper"] [role="group"] > button');
        expect(steps[2].element.disabled).toBe(false);
        expect(steps[3].element.disabled).toBe(false);
        expect(steps[4].classes()).toContain('btn-primary');
    });

    it('returns to lookup without discarding the current record', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        const activeRecordId = wrapper.vm.createdRecord.id;

        wrapper.vm.goToLookup();

        expect(wrapper.vm.state).toBe('find-notice');
        expect(wrapper.vm.createdRecord.id).toBe(activeRecordId);
    });

    it('returns from item creation to Compare and applies a changed proposal to the existing record', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        wrapper.vm.noticeReviewAvailable = true;
        const reviewControls = {
            setComparisonCurrentRecord: vi.fn(),
            openCandidateReview: vi.fn(() => true)
        };
        wrapper.vm.findNoticeRef = reviewControls;

        wrapper.vm.goToCompare();

        expect(reviewControls.setComparisonCurrentRecord).toHaveBeenCalledWith(
            expect.objectContaining({ id: 42, title: 'Le Petit Prince' })
        );
        expect(reviewControls.openCandidateReview).toHaveBeenCalled();
        expect(wrapper.vm.activeWorkflowStep).toBe('notice-review');

        wrapper.vm.handleLookupSuccess({
            title: 'Proposal title', isbn: '9782123456789',
            _reviewed_fields: { title: 'Updated title' }
        });

        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.createdRecord.id).toBe(42);
        expect(wrapper.vm.existingRecord.title).toBe('Updated title');
    });

    it('preserves only manually edited form fields when returning to Compare', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleLookupSuccess({ title: 'Default title', publisher: 'Default publisher' });
        const formData = {
            title: 'My edited title',
            publisher: 'Default publisher',
            authors: ['Old candidate author'],
            isbn: '9782123456789'
        };
        wrapper.vm.bibliographicFormRef = {
            formData,
            getManualEdits: () => ({ title: 'My edited title' })
        };
        wrapper.vm.noticeReviewAvailable = true;
        const reviewControls = {
            setComparisonCurrentRecord: vi.fn(),
            openCandidateReview: vi.fn(() => true)
        };
        wrapper.vm.findNoticeRef = reviewControls;

        wrapper.vm.goToCompare();

        expect(reviewControls.setComparisonCurrentRecord).toHaveBeenCalledWith(formData);
        wrapper.vm.handleLookupSuccess({
            title: 'Provider title',
            publisher: 'Provider publisher',
            authors: ['New candidate author'],
            isbn: '9790000000000',
            _source: 'google_books',
            _reviewed_fields: { publisher: 'Selected provider publisher' }
        });

        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.bnfData).toEqual(expect.objectContaining({
            title: 'My edited title',
            publisher: 'Selected provider publisher',
            authors: ['New candidate author'],
            isbn: '9790000000000',
            _source: 'google_books'
        }));
    });

    it('pushes the active text query into the bibliographic form route', () => {
        const push = vi.fn().mockResolvedValue(undefined);
        globalThis.__testRouter.push = push;
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleManualEntry({
            value: 'Le Petit Prince',
            inputType: 'text',
            title: 'Le Petit Prince'
        });

        expect(push).toHaveBeenCalledWith({
            query: { step: 'bibliographic-form', query: 'Le Petit Prince' }
        });
    });

    it('retains the active title query rather than an earlier scanned barcode', () => {
        const push = vi.fn().mockResolvedValue(undefined);
        globalThis.__testRouter.push = push;
        const wrapper = mountCatalogingPage();

        wrapper.vm.handleManualEntry({
            value: 'Le Petit Prince',
            originalInput: '3780237306003',
            inputType: 'text',
            title: 'Le Petit Prince'
        });

        expect(wrapper.vm.originalInput).toBe('3780237306003');
        expect(push).toHaveBeenCalledWith({
            query: { step: 'bibliographic-form', query: 'Le Petit Prince' }
        });
    });

    it('keeps selected remote data when the unsaved form route is synchronized', async () => {
        const wrapper = mountCatalogingPage();
        const candidate = {
            title: 'Le Petit Prince',
            cover_url: 'https://books.example/cover.jpg'
        };
        wrapper.vm.lookupQuery = 'Le Petit Prince';
        wrapper.vm.handleLookupSuccess(candidate);
        globalThis.__testRoute.query = {
            step: 'bibliographic-form',
            query: 'Le Petit Prince'
        };

        await wrapper.vm.syncFromRoute();

        expect(wrapper.vm.bnfData).toEqual(candidate);
        expect(wrapper.vm.initialTitle).toBe('Le Petit Prince');
    });

    it('loads a record from the route when launched from the catalog', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(record);
        const wrapper = mountCatalogingPage({ record_id: '42' });
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/bibliographic/42');
        expect(wrapper.vm.state).toBe('item-creation');
        expect(wrapper.vm.createdRecord.id).toBe(42);
    });

    it('preserves the active text lookup when syncing its query into the URL', async () => {
        const replace = vi.fn(({ query }) => {
            globalThis.__testRoute.query = query;
            return Promise.resolve();
        });
        globalThis.__testRouter.replace = replace;
        const wrapper = mountCatalogingPage({ step: 'lookup' });
        const resetSearch = vi.fn();
        wrapper.vm.findNoticeRef = { resetSearch };

        wrapper.vm.handleLocalResults({ query: 'foufours' });
        await wrapper.vm.syncFromRoute();

        expect(replace).toHaveBeenCalledWith({
            query: { step: 'lookup', query: 'foufours' }
        });
        expect(resetSearch).not.toHaveBeenCalled();
        expect(wrapper.vm.lookupQuery).toBe('foufours');
        expect(wrapper.vm.state).toBe('find-notice');
    });

    it('restores a saved step from the route and discards malformed item routes', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(record);
        const wrapper = mountCatalogingPage({
            step: 'item-creation',
            record_id: '42'
        });
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/bibliographic/42');
        expect(wrapper.vm.state).toBe('item-creation');

        const replace = vi.fn().mockResolvedValue(undefined);
        globalThis.__testRouter.replace = replace;
        globalThis.__testRoute.query = { step: 'item-creation' };
        await wrapper.vm.syncFromRoute();

        expect(wrapper.vm.state).toBe('find-notice');
        expect(replace).toHaveBeenLastCalledWith({ query: { step: 'lookup' } });
    });

    it('restores saved bibliographic data when navigating back and forward', async () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);

        globalThis.__testRoute.query = {
            step: 'bibliographic-form',
            record_id: '42'
        };
        await wrapper.vm.syncFromRoute();
        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.existingRecord.title).toBe(record.title);

        globalThis.__testRoute.query = {
            step: 'item-creation',
            record_id: '42'
        };
        await wrapper.vm.syncFromRoute();
        expect(wrapper.vm.state).toBe('item-creation');
        expect(wrapper.vm.createdRecord.title).toBe(record.title);
    });

    it('resets to a new lookup when Escape is pressed', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleManualEntry({
            value: 'Le Petit Prince',
            inputType: 'text',
            title: 'Le Petit Prince'
        });
        const preventDefault = vi.fn();

        wrapper.vm.handleKeydown({ key: 'Escape', preventDefault });

        expect(preventDefault).toHaveBeenCalledOnce();
        expect(wrapper.vm.state).toBe('find-notice');
        expect(wrapper.vm.lookupQuery).toBe('');
    });

    it('runs the active primary action on Enter when focus is outside a control', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleExistingRecordFound(record);
        const createItem = vi.fn();
        wrapper.vm.itemBarcodeInputRef = { createItem };
        const preventDefault = vi.fn();

        wrapper.vm.handleKeydown({
            key: 'Enter',
            repeat: false,
            target: document.body,
            preventDefault
        });

        expect(preventDefault).toHaveBeenCalledOnce();
        expect(createItem).toHaveBeenCalledOnce();

        const inputPreventDefault = vi.fn();
        wrapper.vm.handleKeydown({
            key: 'Enter',
            repeat: false,
            target: document.createElement('input'),
            preventDefault: inputPreventDefault
        });
        expect(createItem).toHaveBeenCalledOnce();
        expect(inputPreventDefault).not.toHaveBeenCalled();
    });

    it('does not run the page Enter shortcut while Compare handles the key event', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.noticeReviewActive = true;
        const search = vi.fn();
        wrapper.vm.findNoticeRef = { search };
        const preventDefault = vi.fn();

        wrapper.vm.handleKeydown({
            key: 'Enter',
            repeat: false,
            defaultPrevented: false,
            target: document.body,
            preventDefault
        });

        expect(search).not.toHaveBeenCalled();
        expect(preventDefault).not.toHaveBeenCalled();
    });

    it('does not run the page Enter shortcut when another handler prevented the event', () => {
        const wrapper = mountCatalogingPage();
        const search = vi.fn();
        wrapper.vm.findNoticeRef = { search };
        const preventDefault = vi.fn();

        wrapper.vm.handleKeydown({
            key: 'Enter',
            repeat: false,
            defaultPrevented: true,
            target: document.body,
            preventDefault
        });

        expect(search).not.toHaveBeenCalled();
        expect(preventDefault).not.toHaveBeenCalled();
    });

    it('does not trigger a fresh lookup from the Enter shortcut on the Search progress page', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleProviderStatus([{ source: 'bnf', status: 'searching', resultCount: 0 }]);
        wrapper.vm.handleSearchProgressView(true);
        const search = vi.fn();
        wrapper.vm.findNoticeRef = { search };
        const preventDefault = vi.fn();

        wrapper.vm.handleKeydown({
            key: 'Enter',
            repeat: false,
            target: document.body,
            preventDefault
        });

        expect(search).not.toHaveBeenCalled();
        expect(preventDefault).not.toHaveBeenCalled();
    });

    it('allows editing the created record and falls back to the current data if loading fails', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue({ ...record, title: 'Version à jour' });
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleRecordCreated(record);

        await wrapper.vm.handleEditRecord();
        expect(get).toHaveBeenCalledWith('/catalog/bibliographic/42');
        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.existingRecord.title).toBe('Version à jour');

        wrapper.vm.handleFormCancel();
        expect(wrapper.vm.state).toBe('item-creation');
        expect(wrapper.vm.existingRecord).toBe(null);

        get.mockRejectedValueOnce(new Error('offline'));
        await wrapper.vm.handleEditRecord();
        expect(wrapper.vm.state).toBe('bibliographic-form');
        expect(wrapper.vm.existingRecord).toEqual(wrapper.vm.createdRecord);
    });

    it('resets the whole workflow when cancelling a new bibliographic form or finishing items', () => {
        const wrapper = mountCatalogingPage();
        wrapper.vm.handleManualEntry('123456789X');
        wrapper.vm.handleFormCancel();

        expect(wrapper.vm.state).toBe('find-notice');
        expect(wrapper.vm.isbn).toBe('');
        expect(wrapper.vm.bnfData).toBe(null);
        expect(wrapper.vm.createdRecord).toBe(null);

        wrapper.vm.handleExistingRecordFound(record);
        wrapper.vm.handleItemsDone();
        expect(wrapper.vm.state).toBe('find-notice');
        expect(wrapper.vm.createdRecord).toBe(null);
    });
});
