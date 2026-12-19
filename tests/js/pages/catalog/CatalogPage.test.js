import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, shallowMount } from '@vue/test-utils';

import CatalogPage from '../../../../src/bcd_web_vue/js/pages/CatalogPage.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';
import { useGlobalModal } from '../../../../src/bcd_web_vue/js/composables/useGlobalModal.js';
import { consumeSelectionTransfer, storeSelectionTransfer } from '../../../../src/bcd_web_vue/js/composables/useSelectionTransfer.js';
import { setTestTranslator } from '../../helpers/i18n.js';
import { NOTICE_ENRICHMENT_FIELDS } from '../../../../src/bcd_web_vue/js/utils/noticeEnrichment.js';
import { DEFAULT_CATALOG_FILTERS } from '../../../../src/bcd_web_vue/js/utils/catalogCqlFilters.js';
import { primeOpenApiCache, resetOpenApiDocumentCache } from '../../helpers/openapi.js';

const records = [
    { id: 10, title: 'Le Petit Prince', author: 'Antoine de Saint-Exupéry' }
];
const searchResponse = {
    items: records,
    total: 1,
    limit: 10,
    offset: 0
};
const catalogCqlSchema = { indexes: [], aliases: {}, barcodePrefixes: [] };
const mountedWrappers = [];

function mountCatalogPage(options = {}) {
    const wrapper = shallowMount(CatalogPage, options);
    mountedWrappers.push(wrapper);
    return wrapper;
}

function mockCatalogApi({
    locations = ['Romans'],
    total = searchResponse.total,
    translateQuery = query => query,
} = {}) {
    const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
        if (endpoint === '/catalog/locations') return { locations };
        if (endpoint === '/catalog/cql/schema') return catalogCqlSchema;
        if (endpoint === '/catalog/cql/values') return { values: [] };
        throw new Error(`Unexpected GET request: ${endpoint}`);
    });
    const post = vi.spyOn(apiClient, 'post').mockImplementation(async (endpoint, params) => {
        if (endpoint === '/catalog/bibliographic/search') {
            return { ...searchResponse, total };
        }
        if (endpoint === '/catalog/cql/translate') return { cql: translateQuery(params.query) };
        if (endpoint === '/catalog/bibliographic/batch') return [];
        return {};
    });
    return { get, post };
}

beforeEach(async () => {
    await primeOpenApiCache();
    globalThis.__testRoute.query = {};
    useNotification().clear();
    const pendingEnrichment = useGlobalModal().pendingNoticeEnrichment.value;
    if (pendingEnrichment) useGlobalModal().consumeNoticeEnrichment(pendingEnrichment);
    setTestTranslator(key => key);
});

afterEach(() => {
    resetOpenApiDocumentCache();
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    vi.restoreAllMocks();
    useNotification().clear();
});

describe('CatalogPage', () => {
    it('ignores removed legacy search and filter URL parameters', async () => {
        globalThis.__testRoute.query = { q: 'harry potter', language: 'fr', shelf_location: 'BD-A' };
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(wrapper.vm.cqlQuery).toBe('');
        expect(post).not.toHaveBeenCalledWith('/catalog/cql/translate', expect.anything());
        expect(post).toHaveBeenCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 10,
            offset: 0,
        });
    });

    it('uses the shared search-progress panel during bulk preview loading', async () => {
        mockCatalogApi();
        const wrapper = mountCatalogPage({
            global: {
                stubs: {
                    Modal: { template: '<div><slot name="header" /><slot /></div>' },
                    SearchProgressPanel: false
                }
            }
        });
        await flushPromises();

        wrapper.vm.enrichmentLots = [[10]];
        wrapper.vm.enrichmentLotIndex = 0;
        wrapper.vm.enrichmentStage = 'loading';
        wrapper.vm.enrichmentLoadingAction = 'preview';
        wrapper.vm.enrichmentBusy = true;
        wrapper.vm.showEnrichmentModal = true;
        wrapper.vm.enrichmentProgressRows = [{
            phase: 'identifier', provider: 'bnf', status: 'searching', completed: 0, total: 1
        }];
        await wrapper.vm.$nextTick();

        const progress = wrapper.get('[data-testid="notice-enrichment-loading"]');
        expect(progress.attributes('role')).toBe('status');
        expect(progress.classes()).toEqual(expect.arrayContaining(['border', 'rounded-3', 'bg-light']));
        expect(progress.text()).toContain('cataloging.search_status_title');
        expect(progress.text()).toContain('cataloging.external_searching');
        expect(progress.text()).toContain('catalog.notice_enrichment.loading_preview');
        expect(progress.text()).not.toContain('catalog.notice_enrichment.loading_title');
        expect(progress.find('[data-testid="search-progress-providers"]').exists()).toBe(true);
        expect(progress.find('[data-testid="notice-enrichment-cancel-search"]').exists()).toBe(true);

        wrapper.vm.enrichmentProgressRows = [
            { phase: 'identifier', provider: 'bnf', status: 'found', total: 1, found: 1 },
            { phase: 'identifier', provider: 'google_books', status: 'error', total: 1, error: 'HTTP 503: quota exceeded' },
            { phase: 'identifier', provider: 'sudoc', status: 'disabled', total: 1 }
        ];
        await wrapper.vm.$nextTick();
        const providers = wrapper.vm.enrichmentProgressGroups.flatMap(group => group.steps);
        expect(providers.map(step => step.id)).toEqual(['identifier-bnf', 'identifier-google_books']);
        expect(providers[1].detail).toContain('HTTP 503: quota exceeded');
        expect(wrapper.vm.enrichmentProgressHasIssues).toBe(true);
    });

    it('returns to retained enrichment search results and can retry the current lot', async () => {
        mockCatalogApi();
        const stream = vi.spyOn(apiClient, 'postEventStream').mockResolvedValue({ records: [] });
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.handleToggleSelection(10);
        wrapper.vm.handleEnrichNotices();
        wrapper.vm.startNoticeEnrichment(['publisher']);
        await flushPromises();

        expect(wrapper.vm.enrichmentStage).toBe('review');
        wrapper.vm.handleEnrichmentStepAction('loading');
        expect(wrapper.vm.enrichmentStage).toBe('loading');
        expect(wrapper.vm.enrichmentWorkflowSteps[1].disabled).toBe(false);
        wrapper.vm.retryEnrichmentSearch();
        await flushPromises();

        expect(stream).toHaveBeenCalledTimes(2);
        expect(wrapper.vm.enrichmentStage).toBe('review');
    });

    it('hydrates transferred notices, preserves them across pages, and forwards them to Inventory', async () => {
        const recordIds = Array.from({ length: 11 }, (_, index) => index + 10);
        const transferredRecords = recordIds.map(id => ({ id, title: `Notice ${id}` }));
        const token = storeSelectionTransfer({ target: 'catalog', source: 'reports', record_ids: recordIds });
        globalThis.__testRoute.path = '/catalog';
        globalThis.__testRoute.query = { selection_transfer: token };
        const { get, post } = mockCatalogApi({ locations: [], total: 30 });
        post.mockImplementation(async (endpoint, payload) => {
            if (endpoint === '/catalog/bibliographic/search') return { ...searchResponse, total: 30 };
            if (endpoint === '/catalog/bibliographic/batch') {
                return payload.record_ids.map(id => transferredRecords.find(record => record.id === id));
            }
            return {};
        });
        const push = vi.fn().mockResolvedValue();
        globalThis.__testRouter.push = push;
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(post).toHaveBeenCalledWith(
            '/catalog/bibliographic/batch',
            { record_ids: recordIds },
            {},
            { skipGlobalLoading: true }
        );
        expect(get).not.toHaveBeenCalledWith(expect.stringMatching(/^\/catalog\/bibliographic\/\d+$/));
        expect(wrapper.vm.displayResults.map(record => record.id)).toEqual(recordIds.slice(0, 10));
        expect(wrapper.vm.selectedNoticeIds).toEqual(recordIds);
        expect(wrapper.vm.selectionTransferSummary).toMatchObject({ source: 'reports', requested: 11, received: 11 });

        await wrapper.vm.handlePageChange(2);
        await flushPromises();
        expect(wrapper.vm.displayResults.map(record => record.id)).toEqual([20]);
        expect(wrapper.vm.selectedNoticeIds).toEqual(recordIds);

        expect(wrapper.vm.handleTransferToInventory).toBeTypeOf('function');
        await wrapper.vm.handleTransferToInventory();
        expect(useNotification().notifications.value).toEqual([]);
        const location = push.mock.calls.at(-1)[0];
        expect(location.path).toBe('/inventory');
        expect(consumeSelectionTransfer(location.query.selection_transfer, 'inventory')).toMatchObject({
            source: 'catalog', record_ids: recordIds,
        });
    });

    it('hydrates large transferred notice selections in API-sized batches', async () => {
        const recordIds = Array.from({ length: 501 }, (_, index) => index + 1);
        const token = storeSelectionTransfer({ target: 'catalog', source: 'reports', record_ids: recordIds });
        globalThis.__testRoute.path = '/catalog';
        globalThis.__testRoute.query = { selection_transfer: token };
        const { post } = mockCatalogApi({ locations: [] });
        post.mockImplementation(async (endpoint, payload) => {
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            if (endpoint === '/catalog/bibliographic/batch') {
                return payload.record_ids.map(id => ({ id, title: `Notice ${id}` }));
            }
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();

        const hydrationCalls = post.mock.calls.filter(([endpoint]) => endpoint === '/catalog/bibliographic/batch');
        expect(hydrationCalls.map(([, payload]) => payload.record_ids.length)).toEqual([500, 1]);
        expect(wrapper.vm.selectedNoticeIds).toEqual(recordIds);
        expect(wrapper.vm.selectionTransferSummary).toMatchObject({ requested: 501, received: 501 });
    });

    it('clears a transferred selection when a new catalog search replaces the transfer view', async () => {
        const token = storeSelectionTransfer({ target: 'catalog', source: 'reports', record_ids: [10] });
        globalThis.__testRoute.path = '/catalog';
        globalThis.__testRoute.query = { selection_transfer: token };
        const { post } = mockCatalogApi({ locations: [] });
        post.mockImplementation(async endpoint => {
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            if (endpoint === '/catalog/bibliographic/batch') return [{ id: 10, title: 'Transferred' }];
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();
        expect(wrapper.vm.selectedNoticeIds).toEqual([10]);

        await wrapper.vm.handleSearch('new query');
        await flushPromises();

        expect(wrapper.vm.displayResults).toEqual(records);
        expect(wrapper.vm.selectedNoticeIds).toEqual([]);
        expect(wrapper.vm.selectionTransferSummary).toBeNull();
    });

    it('loads the CQL schema and searches the catalog on mount', async () => {
        const { get, post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/cql/schema');
        expect(post).toHaveBeenCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 10,
            offset: 0
        });
        expect(wrapper.vm.results).toEqual(records);
        expect(wrapper.vm.totalItems).toBe(1);
    });

    it('submits ISBN input as CQL text and resets pagination when searching', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        await wrapper.vm.handleSearch('978-2-07-061275-8');
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: '978-2-07-061275-8',
            limit: 10,
            offset: 0
        });
        expect(wrapper.vm.currentPage).toBe(1);
    });

    it('submits canonical CQL fields instead of legacy catalog filters', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        const query = 'dc.type = "Book" AND dc.language = "fr" AND bcd.level = "CM2"';
        await wrapper.vm.handleSearch(query);
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: query,
            limit: 10,
            offset: 0
        });
        expect(wrapper.vm.cqlQuery).toBe(query);
    });

    it.each([
        'dc.creator = "Ponti" AND (dc.type = "BD" OR dc.type = "Roman")',
        'dc.language == "fr" AND dc.title all "a" OR dc.title all "b"',
        'dc.subject all "chat" AND dc.subject all "chien"',
        'dc.type all "bande"',
    ])('submits typed CQL unchanged: %s', async query => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        await wrapper.vm.handleSearch(query);
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: query,
            limit: 10,
            offset: 0,
        });
        expect(wrapper.vm.cqlQuery).toBe(query);
    });

    it('adds applied filters to CQL autocomplete context except the suggested field', async () => {
        const { get } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.filters.medium_type = 'Bande dessinée';
        wrapper.vm.filters.author = 'Selected author';

        await wrapper.vm.loadCqlValues('dc.creator', 'Mr', 'dc.title all "Petit"');

        expect(get).toHaveBeenLastCalledWith('/catalog/cql/values', {
            index: 'dc.creator',
            search: 'Mr',
            cql: '(dc.title all "Petit") AND (dc.type == "Bande dessinée")',
        });
    });

    it('translates free text before combining it with CQL autocomplete filters', async () => {
        const { get, post } = mockCatalogApi();
        post.mockImplementation(async (endpoint, params) => {
            if (endpoint === '/catalog/cql/translate') {
                return { cql: 'cql.serverChoice all "potter"' };
            }
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.filters.medium_type = 'Bande dessinée';

        await wrapper.vm.loadCqlValues('dc.creator', '', 'potter');

        expect(post).toHaveBeenCalledWith('/catalog/cql/translate', { query: 'potter' });
        expect(get).toHaveBeenLastCalledWith('/catalog/cql/values', {
            index: 'dc.creator',
            search: '',
            cql: '(cql.serverChoice all "potter") AND (dc.type == "Bande dessinée")',
        });
    });

    it('translates restored advanced filters into the catalog CQL request', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        await wrapper.vm.handleFilter({
            ...DEFAULT_CATALOG_FILTERS,
            status: 'on_loan',
            condition: 'damaged',
            medium_type: 'Bande dessinée',
            publication_year_min: '2010',
        });
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: '(bcd.status == "on_loan" AND bcd.condition == "damaged") AND (dc.type == "Bande dessinée" AND dc.date >= 2010)',
            limit: 10,
            offset: 0,
        });
        expect(wrapper.vm.cqlQuery).toBe(
            '(bcd.status == "on_loan" AND bcd.condition == "damaged") AND (dc.type == "Bande dessinée" AND dc.date >= 2010)'
        );

        await wrapper.vm.handleSearch(wrapper.vm.cqlQuery);
        await flushPromises();
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: '(bcd.status == "on_loan" AND bcd.condition == "damaged") AND (dc.type == "Bande dessinée" AND dc.date >= 2010)',
            limit: 10,
            offset: 0,
        });
    });

    it('keeps unsent CQL intact when applying catalog filters', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();
        const query = 'dc.creator = "Ponti" AND (dc.type = "BD" OR dc.type = "Roman")';
        wrapper.vm.cqlQuery = query;

        await wrapper.vm.handleFilter({
            ...DEFAULT_CATALOG_FILTERS,
            language: 'fr',
        });
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: `(${query}) AND (dc.language == "fr")`,
            limit: 10,
            offset: 0,
        });
        expect(wrapper.vm.manualCqlQuery).toBe(query);
        wrapper.unmount();
    });

    it('keeps a pending filter selection when advanced filters emits apply', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.cqlQuery = 'potter';
        const advancedFilters = wrapper.findComponent({ name: 'AdvancedFilters' });
        const selectedFilters = { ...DEFAULT_CATALOG_FILTERS, language: 'fr' };

        advancedFilters.vm.$emit('apply', selectedFilters);
        await flushPromises();

        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: 'cql.serverChoice all "potter" AND (dc.language == "fr")',
            limit: 10,
            offset: 0,
        });
        expect(wrapper.vm.filters.language).toBe('fr');
        wrapper.unmount();
    });

    it('preserves pending CQL filters and applies an empty search when the input is cleared', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.cqlQuery = 'dc.language == "fr"';
        await wrapper.vm.handleFilter({ ...DEFAULT_CATALOG_FILTERS });
        await flushPromises();
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: '(dc.language == "fr")',
            limit: 10,
            offset: 0,
        });

        wrapper.vm.cqlQuery = '';
        await wrapper.vm.handleFilter({ ...wrapper.vm.filters });
        await flushPromises();
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 10,
            offset: 0,
        });
        wrapper.unmount();
    });

    it('translates free text before combining catalog filters', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();
        post.mockImplementation(async (endpoint, params) => {
            if (endpoint === '/catalog/cql/translate') {
                return { cql: 'dc.identifier exact "isbn:9782070612758"' };
            }
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            return {};
        });
        wrapper.vm.cqlQuery = '978-2-07-061275-8';

        await wrapper.vm.handleFilter({
            ...DEFAULT_CATALOG_FILTERS,
            language: 'fr',
        });
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/catalog/cql/translate', {
            query: '978-2-07-061275-8',
        });
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: '(dc.identifier exact "isbn:9782070612758") AND (dc.language == "fr")',
            limit: 10,
            offset: 0,
        });
        wrapper.unmount();
    });

    it('restores advanced filter selections from the generated CQL URL', async () => {
        const query = '(cql.serverChoice all "potter") AND (bcd.status == "on_loan")';
        globalThis.__testRoute.query = { cql: query };
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(wrapper.vm.cqlQuery).toBe(query);
        expect(wrapper.vm.filters.status).toBe('on_loan');
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: query,
            limit: 10,
            offset: 0,
        });
    });

    it('shows transferred record IDs as CQL in the catalog search input', async () => {
        const query = '(bcd.recordId == 42 OR bcd.recordId == 43)';
        globalThis.__testRoute.query = { cql: query };
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage({
            global: {
                stubs: {
                    CqlQueryEditor: {
                        props: ['modelValue'],
                        template: '<textarea data-testid="catalog-cql-query" :value="modelValue"></textarea>',
                    },
                },
            },
        });
        await flushPromises();

        expect(wrapper.vm.cqlQuery).toBe(query);
        expect(wrapper.get('[data-testid="catalog-cql-query"]').element.value).toBe(query);
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: query,
            limit: 10,
            offset: 0,
        });
    });

    it('clears stale results and reports a failed search', async () => {
        const { post } = mockCatalogApi({ locations: [] });
        post.mockImplementation(async endpoint => {
            if (endpoint === '/catalog/bibliographic/search') throw new Error('server unavailable');
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 10,
            offset: 0
        });
        expect(wrapper.vm.results).toEqual([]);
        expect(wrapper.vm.totalItems).toBe(0);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error', message: 'server unavailable' })
        ]);
    });

    it('opens the selected record for editing and rejects invalid selection counts', async () => {
        mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.handleEditSelected();
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error', message: 'admin.select_at_least_one' })
        ]);

        wrapper.vm.handleToggleSelection(10);
        wrapper.vm.handleEditSelected();

        expect(wrapper.vm.editingRecord).toEqual(records[0]);
        expect(wrapper.vm.showRecordEditModal).toBe(true);
    });

    it('clears the catalog selection when changing page or page size', async () => {
        const { post } = mockCatalogApi({ locations: [], total: 30 });
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.handleToggleSelection(10);
        expect(wrapper.vm.selectedCount).toBe(1);

        await wrapper.vm.handlePageChange(2);
        await flushPromises();
        expect(wrapper.vm.currentPage).toBe(2);
        expect(wrapper.vm.selectedCount).toBe(0);
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 10,
            offset: 10
        });

        wrapper.vm.handleToggleSelection(10);
        await wrapper.vm.handlePageSizeChange(25);
        await flushPromises();
        expect(wrapper.vm.currentPage).toBe(1);
        expect(wrapper.vm.selectedCount).toBe(0);
        expect(post).toHaveBeenLastCalledWith('/catalog/bibliographic/search', {
            cql: null,
            limit: 25,
            offset: 0
        });
    });

    it('executes catalog bulk edits, clears selection, and refreshes the results', async () => {
        const { post } = mockCatalogApi();
        post.mockImplementation(async endpoint => {
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            if (endpoint === '/admin/catalog/bulk-edit') return { modified_count: 1 };
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.handleToggleSelection(10);

        await wrapper.vm.handleExecuteBulkOperation({
            operation: 'bulk_edit',
            fields: { language: 'fr' }
        });
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/admin/catalog/bulk-edit', {
            record_ids: [10],
            language: 'fr'
        });
        expect(wrapper.vm.selectedCount).toBe(0);
        expect(post.mock.calls.filter(([endpoint]) => endpoint === '/catalog/bibliographic/search')).toHaveLength(2);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'admin.operation_success' })
        ]);
    });

    it('consumes a queued global enrichment request when CatalogPage mounts', async () => {
        mockCatalogApi();
        useGlobalModal().requestNoticeEnrichment(10);
        const wrapper = mountCatalogPage();
        await flushPromises();

        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.selectedNoticeIds).toEqual([10]);
        expect(useGlobalModal().pendingNoticeEnrichment.value).toBe(null);
    });

    it('reacts to a global enrichment request while CatalogPage is already active', async () => {
        mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();

        useGlobalModal().requestNoticeEnrichment(10);
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.selectedNoticeIds).toEqual([10]);
        expect(useGlobalModal().pendingNoticeEnrichment.value).toBe(null);
    });

    it('reruns enrichment for only the notice requested from the edit modal', async () => {
        mockCatalogApi();
        const stream = vi.spyOn(apiClient, 'postEventStream').mockResolvedValue({ records: [] });
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.handleEnrichNotice(10);
        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.selectedNoticeIds).toEqual([10]);
        wrapper.vm.startNoticeEnrichment();
        await flushPromises();

        expect(stream).toHaveBeenCalledWith('/catalog/notices/enrichment/preview/stream', {
            record_ids: [10],
            fields: NOTICE_ENRICHMENT_FIELDS,
            preferred_fields: [],
            providers: null,
            use_identifiers: true,
            use_title_author: true,
            minimum_match_score: 0.75
        }, {}, expect.objectContaining({ skipGlobalLoading: true }));
        expect(wrapper.vm.enrichmentStage).toBe('review');
        wrapper.vm.cancelNoticeEnrichment();
        expect(wrapper.vm.selectedNoticeIds).toEqual([]);
    });

    it('enriches selected bibliographic records and displays rejected-field details', async () => {
        mockCatalogApi();
        setTestTranslator((key, params = {}) => {
            if (key === 'catalog.notice_enrichment.rejected_field') {
                return `${params.record}:${params.field}:${params.reason}`;
            }
            if (key === 'catalog.notice_enrichment.apply_rejected') return `${key}: ${params.details}`;
            if (key === 'catalog.notice_enrichment.completed') {
                return `${key}:missing=${params.recordsNotFound},changed=${params.fieldsSkippedChanged},existing=${params.fieldsSkippedExisting},rejected=${params.rejected}`;
            }
            return key;
        });
        const preview = {
            requested_records: 1,
            records: [{
                record_id: 10,
                title: records[0].title,
                identifier: 'isbn:9782010000003',
                status: 'found',
                selected_candidate_id: 'bnf-10',
                candidates: [{
                    candidate_id: 'bnf-10',
                    title: records[0].title,
                    authors: [],
                    external_identifier: '9782010000003',
                    source: 'bnf',
                    field_count: 1,
                    fields: {
                        publisher: {
                            current: '', proposed: 'Gallimard', source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        }
                    }
                }]
            }]
        };
        const stream = vi.spyOn(apiClient, 'postEventStream').mockImplementation(async (endpoint, payload, params, options) => {
            if (endpoint === '/catalog/notices/enrichment/preview/stream') {
                options.onEvent({ phase: 'identifier', provider: 'bnf', status: 'searching', total: 1 });
                options.onEvent({ phase: 'identifier', provider: 'bnf', status: 'found', total: 1, completed: 1, found: 1 });
                return preview;
            }
            throw new Error(`Unexpected stream endpoint: ${endpoint}`);
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async (endpoint, payload) => {
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            if (endpoint === '/catalog/notices/enrichment/apply') {
                return {
                    records_updated: 1,
                    fields_updated: 1,
                    records_not_found: 1,
                    fields_skipped_changed: 1,
                    fields_skipped_existing: 2,
                    rejected: [{ record_id: 10, field: 'publication_year', reason: 'invalid_value' }],
                    applied: [{ record_id: 10, values: { publisher: 'Gallimard' } }]
                };
            }
            throw new Error(`Unexpected POST request: ${endpoint}`);
        });
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.handleToggleSelection(10);

        expect(wrapper.vm.selectedNoticeIds).toEqual([10]);
        wrapper.vm.handleEnrichNotices();
        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.enrichmentStage).toBe('fields');
        wrapper.vm.startNoticeEnrichment(['publisher'], {
            providers: ['bnf'],
            useIdentifiers: false,
            useTitleAuthor: true,
            minimumMatchScore: 85
        });
        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.enrichmentStage).toBe('loading');
        await flushPromises();

        expect(stream).toHaveBeenCalledWith('/catalog/notices/enrichment/preview/stream', {
            record_ids: [10],
            fields: NOTICE_ENRICHMENT_FIELDS,
            preferred_fields: ['publisher'],
            providers: ['bnf'],
            use_identifiers: false,
            use_title_author: true,
            minimum_match_score: 0.85
        }, {}, expect.objectContaining({ skipGlobalLoading: true, onEvent: expect.any(Function) }));
        expect(wrapper.vm.enrichmentProgressGroups).toHaveLength(1);
        expect(wrapper.vm.enrichmentProgressGroups[0]).toMatchObject({
            phase: 'identifier',
            rows: [{ phase: 'identifier', provider: 'bnf', status: 'found', total: 1, completed: 1, found: 1 }],
            steps: [{
                label: 'cataloging.source_bnf',
                status: 'found',
                detail: expect.stringContaining('cataloging.external_found')
            }]
        });
        expect(wrapper.vm.showEnrichmentModal).toBe(true);
        expect(wrapper.vm.enrichmentStage).toBe('review');

        await wrapper.vm.approveEnrichmentLot();
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/catalog/notices/enrichment/apply', {
            fields: NOTICE_ENRICHMENT_FIELDS,
            records: [{
                record_id: 10,
                candidate_id: 'bnf-10',
                values: {
                    publisher: {
                        value: 'Gallimard', expected_current: '', source: 'bnf', identifier_type: 'isbn',
                        match_score: 1, apply_mode: 'fill_missing'
                    }
                }
            }]
        }, {}, { skipGlobalLoading: true });
        expect(wrapper.vm.results[0].publisher).toBe('Gallimard');
        expect(wrapper.vm.showEnrichmentModal).toBe(false);
        expect(wrapper.vm.enrichmentStage).toBe('fields');
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({
                type: 'warning',
                message: expect.stringContaining('catalog.notice_enrichment.fields.publication_year'),
            }),
            expect.objectContaining({
                type: 'warning',
                message: 'catalog.notice_enrichment.completed:missing=1,changed=1,existing=2,rejected=1',
            }),
        ]);
    });

    it('aborts an in-flight enrichment preview and closes without reporting an API error', async () => {
        mockCatalogApi();
        let streamSignal;
        const stream = vi.spyOn(apiClient, 'postEventStream').mockImplementation((_endpoint, _payload, _params, options) => {
            streamSignal = options.signal;
            return new Promise((_resolve, reject) => {
                streamSignal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
            });
        });
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.handleToggleSelection(10);
        wrapper.vm.handleEnrichNotices();
        wrapper.vm.startNoticeEnrichment(['publisher']);
        await flushPromises();

        expect(streamSignal).toBeInstanceOf(AbortSignal);
        wrapper.vm.cancelNoticeEnrichment();
        await flushPromises();

        expect(streamSignal.aborted).toBe(true);
        expect(wrapper.vm.showEnrichmentModal).toBe(false);
        expect(useNotification().notifications.value).toEqual([]);
        expect(stream).toHaveBeenCalledOnce();
    });

    it('merges selected records through the catalog API and clears selection', async () => {
        const { post } = mockCatalogApi();
        post.mockImplementation(async endpoint => {
            if (endpoint === '/catalog/bibliographic/search') return searchResponse;
            if (endpoint === '/admin/catalog/merge') {
                return {
                    operation: 'merge_bibliographic_records',
                    successful_count: 1
                };
            }
            return {};
        });
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.results = [
            ...records,
            { id: 11, title: 'Duplicate record', total_items: 1 }
        ];
        wrapper.vm.handleToggleSelection(10);
        wrapper.vm.handleToggleSelection(11);
        wrapper.vm.handleMergeRecords();
        expect(wrapper.vm.showMergeRecordsModal).toBe(true);

        await wrapper.vm.executeMergeRecords({ targetId: 10, sourceIds: [11] });
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/admin/catalog/merge', {
            source_ids: [11],
            target_id: 10
        });
        expect(wrapper.vm.showMergeRecordsModal).toBe(false);
        expect(wrapper.vm.selectedCount).toBe(0);
        expect(post.mock.calls.filter(([endpoint]) => endpoint === '/catalog/bibliographic/search')).toHaveLength(2);
    });

    it('closes the edit modal safely after a record is deleted', async () => {
        const { post } = mockCatalogApi();
        const wrapper = mountCatalogPage();
        await flushPromises();
        wrapper.vm.editingRecord = records[0];
        wrapper.vm.showRecordEditModal = true;

        wrapper.vm.handleRecordDeleted(10);
        await flushPromises();

        expect(wrapper.vm.editingRecord).toBe(null);
        expect(wrapper.vm.showRecordEditModal).toBe(false);
        expect(post.mock.calls.filter(([endpoint]) => endpoint === '/catalog/bibliographic/search')).toHaveLength(2);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'admin.record_deleted' })
        ]);
    });

    it('exports the catalog, reports export failures, and opens labels in a new tab', async () => {
        mockCatalogApi();
        const download = vi.spyOn(apiClient, 'download').mockResolvedValue();
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const open = vi.spyOn(window, 'open').mockReturnValue(null);
        const wrapper = mountCatalogPage();
        await flushPromises();

        wrapper.vm.handleExportCatalog();
        expect(wrapper.vm.showCatalogExport).toBe(true);
        expect(download).not.toHaveBeenCalled();

        await wrapper.vm.handleCatalogExport({ format: 'csv', scope: 'all' });
        expect(download).toHaveBeenCalledWith('/catalog/export', 'catalog_export.csv', {}, {
            headers: { Accept: 'text/csv' },
            returnHeaders: true
        });
        expect(wrapper.vm.showCatalogExport).toBe(false);
        expect(wrapper.vm.exportLoading).toBe(false);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'catalog.export_success' })
        ]);

        download.mockResolvedValueOnce(new Headers({
            'X-BCD-Skipped-Count': '1',
            'X-BCD-Skipped-Samples': encodeURIComponent(JSON.stringify([
                { record_id: 99, title: 'Skipped record' }
            ]))
        }));
        await wrapper.vm.handleCatalogExport({ format: 'marc21', scope: 'all' });
        expect(download).toHaveBeenLastCalledWith('/catalog/export?format=marc21', 'catalog_export_marc21.mrc', {}, {
            headers: { Accept: 'application/marc' },
            returnHeaders: true
        });
        expect(useNotification().notifications.value.at(-1)).toEqual(
            expect.objectContaining({ type: 'warning', message: 'catalog.export_partial_warning' })
        );

        wrapper.vm.handleToggleSelection(10);
        await wrapper.vm.handleCatalogExport({ format: 'csv', scope: 'selection' });
        expect(downloadPost).toHaveBeenCalledWith('/catalog/export/selected', {
            record_ids: [10]
        }, 'catalog_export_selection.csv', {}, {
            headers: { Accept: 'text/csv' },
            returnHeaders: true
        });
        expect(useNotification().notifications.value.at(-1)).toEqual(
            expect.objectContaining({ type: 'success', message: 'catalog.export_selection_success' })
        );

        await wrapper.vm.handleCatalogExport({ format: 'unimarc', scope: 'selection' });
        expect(downloadPost).toHaveBeenLastCalledWith('/catalog/export/selected?format=unimarc', {
            record_ids: [10]
        }, 'catalog_export_selection_unimarc.mrc', {}, {
            headers: { Accept: 'application/marc' },
            returnHeaders: true
        });

        download.mockRejectedValueOnce(new Error('disk full'));
        await wrapper.vm.handleCatalogExport({ format: 'csv', scope: 'all' });
        expect(wrapper.vm.exportLoading).toBe(false);
        expect(useNotification().notifications.value.at(-1)).toEqual(
            expect.objectContaining({ type: 'error', message: 'disk full' })
        );

        await wrapper.vm.handlePrintLabels();
        expect(open).toHaveBeenCalledWith('#/print/catalog/labels', '_blank');
    });
});
