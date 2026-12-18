import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import UsageReport from '../../../../src/bcd_web_vue/js/components/reports/UsageReport.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { ApiError } from '../../../../src/bcd_web_vue/js/models/error.js';
import {
    consumeSelectionTransfer, storeSelectionTransfer,
} from '../../../../src/bcd_web_vue/js/composables/useSelectionTransfer.js';
import enMessages from '../../../../src/bcd_web_vue/locales/en.json';
import frMessages from '../../../../src/bcd_web_vue/locales/fr.json';

const ReportHeaderActionsStub = {
    props: ['title', 'question'],
    template: '<div><h1 class="page-title">{{ question || title }}</h1><p v-if="question" class="report-header-subtitle">{{ title }}</p><slot name="actions" /><slot name="summary" /></div>'
};
const lastCallTo = (spy, endpoint) => spy.mock.calls.filter(([path]) => path === endpoint).at(-1);
const mockCqlCompiler = (compiled = {}) => vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
    if (endpoint === '/reports/usage/cql/compile') return compiled;
    throw new Error(`Unexpected Usage POST ${endpoint}`);
});
const openFocusCollection = async wrapper => {
    if (!wrapper.vm.focusCollectionOpen) {
        await wrapper.get('[data-testid="usage-advanced-filters-toggle"]').trigger('click');
    }
    await flushPromises();
};
const enableFacetPanels = async (wrapper, ...panels) => {
    await wrapper.get('[data-testid="usage-facet-panel-selector"]').trigger('click');
    for (const panel of panels) {
        await wrapper.get(`[data-testid="usage-facet-panel-${panel}"]`).setValue(true);
    }
    await flushPromises();
};

const createPrintWindow = () => ({
    document: document.implementation.createHTMLDocument(''),
    close: vi.fn(),
    focus: vi.fn(),
    print: vi.fn(),
    addEventListener: vi.fn(),
});

const response = {
    groups: [{ key: '42', label: 'Les aventures', rank: 1, title_count: 2, copy_count: 3, loan_count: 6, rotation: 2, inactive_proportion: 0 }],
    summary: { filtered_copy_count: 3, filtered_title_count: 2, used_copy_count: 2, used_title_count: 1, loan_count: 6, eligible_whole_collection_copy_count: 10, filtered_collection_share: 0.3, missing_acquisition_date_count: 0 },
    coverage: { shelf: { coverage_rate: 1, missing_copy_count: 0 } },
    exclusions: { total_excluded_copy_count: 0, non_loanable_count: 0, in_repair_count: 0, lost_count: 0, withdrawn_count: 0, reason_counts_overlap: true },
    period: { name: 'school_year_to_date', start_date: '2026-09-01', end_date_exclusive: '2027-09-01' },
    pagination: { limit: 50, offset: 0, total: 1 },
    warnings: ['current_metadata', 'history_completeness_unknown'],
    snapshot: { available: true, built_at: new Date().toISOString(), eligible_copy_count: 10, checkout_count: 22 },
};

const comparisonResponse = {
    current_period: { start_date: '2025-09-01', end_date: '2026-04-20' },
    previous_period: { start_date: '2024-09-01', end_date: '2025-04-20' },
    current: { loan_count: 15, used_copy_count: 8, used_title_count: 6 },
    previous: { loan_count: 10, used_copy_count: 7, used_title_count: 5 },
    changes: {
        loan_count: { count: 5, percent: 0.5 },
        used_copy_count: { count: 1, percent: 1 / 7 },
        used_title_count: { count: 1, percent: 0.2 },
    },
    warnings: ['current_metadata', 'history_completeness_unknown'],
};

afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/');
    localStorage.removeItem('bcd_usage_columns');
    localStorage.removeItem('bcd_usage_facet_panels');
});

const translate = (messages, key, params = {}) => {
    const value = key.split('.').reduce((result, part) => result?.[part], messages);
    return typeof value === 'string'
        ? value.replace(/\{([^}]+)\}/g, (_, name) => params[name] ?? `{${name}}`)
        : key;
};

describe('UsageReport', () => {
    it('sends long CQL filters through the POST query endpoint', async () => {
        const cql = `bcd.barcode any "${Array.from(
            { length: 1000 }, (_, index) => `.${index + 1}`,
        ).join(' ')}"`;
        globalThis.__testRoute.query = { cql };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/compile' ? {} : response
        ));

        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        expect(post.mock.calls.some(([endpoint, params]) => (
            endpoint === '/reports/usage/query' && params.cql === cql
        ))).toBe(true);
        expect(get.mock.calls.some(([endpoint]) => endpoint === '/reports/usage')).toBe(false);
        wrapper.unmount();
    });

    it('does not duplicate a CQL sort in top-level URL parameters', async () => {
        const cql = 'dc.date within "2001 2022" sortBy stats.loanCount/sort.descending';
        globalThis.__testRoute.query = {
            group_by: 'title',
            report_period: 'school_year_to_date',
            sort_by: 'loans',
            direction: 'desc',
            cql,
        };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            return { options: [] };
        });
        vi.spyOn(apiClient, 'post').mockResolvedValue({
            _cql_sort_by: 'loans',
            _cql_direction: 'desc',
        });
        globalThis.__testRouter.push = vi.fn().mockResolvedValue();

        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        const pushedQuery = globalThis.__testRouter.push.mock.calls.at(-1)?.[0]?.query;
        expect(pushedQuery).toMatchObject({ cql, group_by: 'title' });
        expect(pushedQuery).not.toHaveProperty('sort_by');
        expect(pushedQuery).not.toHaveProperty('direction');
        wrapper.unmount();
    });

    it('uses the active sort metric for facet values and reloads them after a sort change', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage-facets/shelf') return {
                options: [{ key: 'shelf-a', label: 'Shelf A', copy_count: 2, facet_value: 6 }],
            };
            return { options: [] };
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        await openFocusCollection(wrapper);

        const firstFacetRequest = get.mock.calls.find(([path]) => path === '/reports/usage-facets/shelf');
        expect(firstFacetRequest[1]).toMatchObject({
            facet_metric: 'loan_count',
            sort_by_metric: true,
        });
        expect(wrapper.vm.graphicalFacetRows('shelf')[0].count).toBe(6);

        await wrapper.vm.changeColumnSort('copy_count');
        await flushPromises();
        const facetRequests = get.mock.calls.filter(([path]) => path === '/reports/usage-facets/shelf');
        expect(facetRequests.at(-1)[1]).toMatchObject({ facet_metric: 'copy_count' });
        wrapper.unmount();
    });

    it('filters Usage by inventory-transferred barcodes and selects the matching copy rows', async () => {
        const token = storeSelectionTransfer({ target: 'reports', source: 'inventory', item_ids: ['I-42', 'I-99'] });
        globalThis.__testRoute.path = '/reports/usage';
        globalThis.__testRoute.query = { selection_transfer: token };
        const replace = vi.fn().mockResolvedValue();
        globalThis.__testRouter.replace = replace;
        const reportResponse = {
            ...response,
            groups: [{ ...response.groups[0], key: 'I-42', item_id: 'I-42', label: 'Les aventures' }],
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? reportResponse : { options: [] });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/query') return reportResponse;
            throw new Error(`Unexpected Usage POST ${endpoint}`);
        });

        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        expect(wrapper.vm.groupBy).toBe('item');
        expect(wrapper.vm.scopedBarcodes).toEqual(['I-42', 'I-99']);
        expect(wrapper.vm.selectedUsageRowCount).toBe(2);
        expect(wrapper.vm.selectedReportRows.has('I-42')).toBe(true);
        expect(wrapper.vm.selectedReportRows.has('I-99')).toBe(true);
        expect(wrapper.get('[data-testid="usage-select-row-I-42"]').element.checked).toBe(true);
        expect(lastCallTo(post, '/reports/usage/query')[1]).toMatchObject({
            scope_barcodes: ['I-42', 'I-99'],
        });
        expect(wrapper.get('[data-testid="usage-barcode-scope"]').text()).toContain('reports.usage.barcodeScope');
        expect(replace).toHaveBeenCalledWith({ path: '/reports/usage', query: {} });
        expect(consumeSelectionTransfer(token, 'reports')).toBeNull();
        await wrapper.get('[data-testid="usage-clear-barcode-filter"]').trigger('click');
        await flushPromises();
        expect(wrapper.vm.scopedBarcodes).toEqual([]);
        expect(lastCallTo(get, '/reports/usage')[1]).not.toHaveProperty('scope_barcodes');
        wrapper.unmount();
    });

    it('compiles a grouped barcode CQL filter for the usage report', async () => {
        globalThis.__testRoute.query = {};
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const post = mockCqlCompiler();
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        const cql = 'bcd.barcode any ".I-42 .I-99 .I-100"';
        wrapper.vm.draftCqlText = cql;
        await wrapper.vm.applyCql();
        await flushPromises();

        expect(lastCallTo(post, '/reports/usage/cql/compile')[1]).toEqual({ cql });
        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({ cql });
        wrapper.unmount();
    });

    it('highlights the active sort column in the header and report cells', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        const loanHeader = wrapper.get('.usage-report-table thead th[aria-sort="descending"]');
        expect(loanHeader.classes()).toContain('usage-sorted-column');
        expect(wrapper.get('.usage-report-table tbody tr td.usage-sorted-column').text()).toBe('6');

        const copyHeader = wrapper.findAll('.usage-report-table thead th')
            .find(header => header.text().includes('reports.usage.copies'));
        await copyHeader.trigger('click');
        await flushPromises();
        const updatedHeaders = wrapper.findAll('.usage-report-table thead th');
        expect(updatedHeaders.find(header => header.text().includes('reports.usage.copies')).classes())
            .toContain('usage-sorted-column');
        expect(updatedHeaders.find(header => header.text().includes('reports.usage.loans')).classes())
            .not.toContain('usage-sorted-column');
        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({ sort_by: 'copies' });
        wrapper.unmount();
    });

    it('transfers concrete title and copy rows while preserving selection across pages', async () => {
        globalThis.__testRoute.query = {};
        const concreteResponse = {
            ...response,
            groups: [
                { ...response.groups[0], key: '42', title_id: 42, item_id: 'I-42', title: 'Le Petit Prince' },
                { ...response.groups[0], key: '43', title_id: 43, item_id: 'I-43', title: 'Matilda' },
            ],
            pagination: { limit: 25, offset: 0, total: 51 },
        };
        let barcodePrefixes = ['.', '#'];
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return concreteResponse;
            if (endpoint === '/catalog/cql/schema') return { barcodePrefixes };
            return { options: [] };
        });
        const push = vi.fn().mockResolvedValue();
        globalThis.__testRouter.push = push;
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        await wrapper.get('[data-testid="usage-select-row-42"]').setValue(true);
        expect(wrapper.vm.selectedUsageRowCount).toBe(1);
        await wrapper.vm.goToPage(2);
        await flushPromises();
        expect(wrapper.vm.selectedUsageRowCount).toBe(1);
        expect(wrapper.vm.selectedReportRows.has('42')).toBe(true);
        expect(wrapper.find('[data-testid="usage-selection"]').exists()).toBe(false);
        expect(wrapper.get('[data-testid="admin-dropdown-button"]').text()).toContain('1');

        await wrapper.get('[data-testid="admin-menu-transfer-to-inventory"]').trigger('click');
        const titleTransfer = push.mock.calls.at(-1)[0];
        expect(consumeSelectionTransfer(titleTransfer.query.selection_transfer, 'inventory')).toMatchObject({
            source: 'reports', record_ids: [42], item_ids: [],
        });

        await wrapper.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        expect(push.mock.calls.at(-1)[0]).toEqual({
            path: '/catalog',
            query: { cql: 'bcd.recordId any "42"' },
        });

        wrapper.vm.groupBy = 'item';
        await flushPromises();
        expect(wrapper.vm.selectedUsageRowCount).toBe(0);
        await wrapper.get('[data-testid="usage-select-row-I-42"]').setValue(true);
        await wrapper.get('[data-testid="admin-menu-transfer-to-inventory"]').trigger('click');
        const itemTransfer = push.mock.calls.at(-1)[0];
        expect(consumeSelectionTransfer(itemTransfer.query.selection_transfer, 'inventory')).toMatchObject({
            source: 'reports', record_ids: [], item_ids: ['I-42'],
        });

        wrapper.vm.selectionTransferError = true;
        await wrapper.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        await flushPromises();
        expect(wrapper.vm.selectionTransferError).toBe(false);
        const catalogTransfer = push.mock.calls.at(-1)[0];
        expect(catalogTransfer).toEqual({
            path: '/catalog',
            query: { cql: 'bcd.barcode any ".I-42 #I-42"' },
        });
        barcodePrefixes = [];
        await wrapper.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        await flushPromises();
        expect(push.mock.calls.at(-1)[0]).toEqual({
            path: '/catalog',
            query: { cql: 'bcd.barcode any "I-42"' },
        });

        wrapper.vm.groupBy = 'author';
        await flushPromises();
        expect(wrapper.vm.canSelectUsageRows).toBe(false);
        expect(wrapper.find('[data-testid="usage-select-row-42"]').exists()).toBe(false);

        wrapper.vm.groupBy = 'title';
        await flushPromises();
        wrapper.vm.toggleUsageRow(concreteResponse.groups[0], true);
        expect(wrapper.vm.selectedUsageRowCount).toBe(1);
        wrapper.vm.draftFilters.shelf.push('Romans');
        await wrapper.vm.applyDraftFilters();
        await flushPromises();
        expect(wrapper.vm.selectedUsageRowCount).toBe(0);
        wrapper.unmount();
    });

    it('does not show the snapshot reference date beside the period selector', async () => {
        const datedResponse = {
            ...response,
            snapshot: { ...response.snapshot, reference_date: '2026-11-19' },
        };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? datedResponse : { options: [] });

        for (const messages of [enMessages, frMessages]) {
            globalThis.__testTranslate = (key, params) => translate(messages, key, params);
            const wrapper = mount(UsageReport, {
                global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
            });
            await flushPromises();

            expect(wrapper.find('[data-testid="usage-reference-date"]').exists()).toBe(false);
            wrapper.unmount();
        }
    });

    it('uses record terminology and concise visible actions in both locales', async () => {
        globalThis.__testRoute.query = {};
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? response : { options: [] });

        for (const [messages, expectedRecordLabel, expectedPrintLabel, expectedExportLabel] of [
            [enMessages, 'Record', 'Print', 'CSV'],
            [frMessages, 'Notice', 'Imprimer', 'CSV'],
        ]) {
            globalThis.__testTranslate = (key, params) => translate(messages, key, params);
            const wrapper = mount(UsageReport, {
                global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } }
            });
            await flushPromises();

            expect(wrapper.get('h1.page-title').text()).toBe(messages.reports.tabs.usage);
            expect(wrapper.find('.report-header-subtitle').exists()).toBe(false);
            expect(wrapper.get('.usage-report-table th:nth-child(2)').element.style.width).toBe('20%');
            expect(wrapper.get('.usage-report-table thead th:nth-child(2)').text()).toBe(messages.reports.usage.groupTitle);
            expect(wrapper.get('.usage-report-table thead').text()).not.toContain(messages.reports.usage.rank);
            expect(messages.reports.usage.filter_reader_age).not.toBe('reports.usage.filter_reader_age');
            expect(messages.reports.usage.readerAgeOption).toContain('{age}');
            expect(wrapper.get('#usage-group option[value="title"]').text()).toBe(expectedRecordLabel);
            expect(wrapper.findAll('#usage-group option').map(option => option.text()).some(label => label.includes('/')))
                .toBe(false);
            expect(wrapper.findAll('.usage-primary-filters select').map(select => select.attributes('id')))
                .toEqual(['usage-group', 'usage-period', 'usage-compare-with']);
            expect(wrapper.find('#usage-selection').exists()).toBe(false);
            expect(wrapper.get('label[for="usage-period"]').text()).toBe(messages.reports.usage.periodA);
            expect(wrapper.get('label[for="usage-compare-with"]').text()).toBe(messages.reports.usage.compareWith);
            expect(wrapper.get('#usage-compare-with option[value="none"]').text())
                .toBe(messages.reports.usage.noComparison);
            expect(wrapper.get('#usage-period option[value="last_365_days"]').text())
                .toBe(messages.reports.usage.period12);
            const visiblePeriods = wrapper.findAll('#usage-period option').map(option => option.element.value);
            expect(visiblePeriods).toContain('last_365_days');
            expect(visiblePeriods).toContain('last_730_days');
            expect(visiblePeriods).toContain('school_year_to_date');
            expect(visiblePeriods).toContain('calendar_year_to_date');
            expect(visiblePeriods).not.toContain('rolling_12');
            expect(visiblePeriods).not.toContain('rolling_24');
            expect(lastCallTo(apiClient.get, '/reports/usage')?.[1]).toMatchObject({
                report_period: 'school_year_to_date',
            });
            expect(lastCallTo(apiClient.get, '/reports/usage')?.[1]).not.toHaveProperty('period');
            expect(wrapper.get('[data-testid="usage-print-all"]').text().trim()).toBe(expectedPrintLabel);
            expect(wrapper.get('[data-testid="usage-print-all"]').attributes('aria-label'))
                .toContain(messages.reports.printAllSelection.split('{')[0].trim());
            expect(wrapper.get('[data-testid="usage-export"]').text().trim()).toBe(expectedExportLabel);
            expect(wrapper.get('[data-testid="usage-export"]').attributes('aria-label'))
                .toBe(messages.reports.usage.export);
            await openFocusCollection(wrapper);
            expect(wrapper.get('[data-testid="usage-facet-rotation"]').exists()).toBe(true);
            const defaultHeaders = wrapper.get('[data-testid="usage-report-grid"] thead').text();
            expect(defaultHeaders).toContain(messages.reports.usage.rotation);
            expect(wrapper.vm.columnOptions.map(([key]) => key)).not.toContain('relative_use');
            expect(defaultHeaders).not.toContain(messages.reports.usage.loanShare);
            expect(defaultHeaders).not.toContain(messages.reports.usage.holdingsShare);
            expect(defaultHeaders).not.toContain(messages.reports.usage.inactive);
            const stats = wrapper.get('[data-testid="usage-summary-footer"]');
            expect(stats.element.tagName).toBe('TFOOT');
            const footerValues = stats.get('tr').findAll('td').map(cell => cell.text().trim());
            const headers = wrapper.get('[data-testid="usage-report-grid"] thead tr')
                .findAll('th').map(cell => cell.text().trim());
            expect(footerValues[headers.indexOf(messages.reports.usage.titles)]).toBe('2');
            expect(footerValues[headers.indexOf(messages.reports.usage.copies)]).toBe('3');
            expect(footerValues[headers.indexOf(messages.reports.usage.loans)]).toBe('6');
            expect(wrapper.find('[data-testid="usage-summary-kpis"]').exists()).toBe(false);
            wrapper.unmount();
        }
    });

    it('shows distinct data limitations in both locales and includes them in CSV metadata', async () => {
        let exportRequest;
        vi.spyOn(apiClient, 'downloadPost').mockImplementation(async (endpoint, data) => {
            expect(endpoint).toBe('/reports/usage/export');
            exportRequest = data;
        });

        for (const messages of [enMessages, frMessages]) {
            globalThis.__testTranslate = (key, params) => translate(messages, key, params);
            vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? {
                ...response,
                group_by: 'author',
                warnings: [...response.warnings, 'author_overlap'],
                groups: [{ ...response.groups[0], loan_count: 0 }],
                summary: { ...response.summary, loan_count: 0, missing_acquisition_date_count: 2 },
                coverage: { shelf: { coverage_rate: 0.9, missing_copy_count: 1 } },
            } : { options: [] });
            const wrapper = mount(UsageReport, {
                global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } }
            });
            await flushPromises();

            const currentMetadata = messages.reports.usage.warning.current_metadata;
            const unknownHistory = messages.reports.usage.warning.history_completeness_unknown;
            const authorOverlap = messages.reports.usage.warning.author_overlap;
            const missingCoverage = `${messages.reports.usage.coverageField.shelf}: ${wrapper.vm.formatPercent(0.9)} (1 ${messages.reports.usage.missingValue.toLowerCase()})`;
            expect(wrapper.text()).not.toContain(currentMetadata);
            expect(wrapper.text()).not.toContain(unknownHistory);
            expect(wrapper.text()).not.toContain(authorOverlap);
            expect(wrapper.text()).not.toContain(messages.reports.usage.missingAcquisitionCount.replace('{count}', '2'));
            expect(wrapper.text()).not.toContain(missingCoverage);
            expect(wrapper.text()).toContain(wrapper.vm.formatSnapshotDate(response.snapshot.built_at));
            expect(wrapper.text()).not.toContain(messages.reports.usage.kpiLoans);

            await wrapper.vm.exportCsv();
            const metadataText = exportRequest.metadata.flat().join(' ');
            expect(metadataText).toContain(currentMetadata);
            expect(metadataText).toContain(unknownHistory);
            expect(metadataText).toContain(authorOverlap);
            expect(metadataText).toContain(`${messages.reports.usage.coverageField.shelf}: ${wrapper.vm.formatPercent(0.9)} (1 ${messages.reports.usage.missingValue.toLowerCase()})`);
            expect(metadataText).toContain(wrapper.vm.formatSnapshotDate(response.snapshot.built_at));
            expect(metadataText).toContain(messages.reports.usage.missingAcquisitionWarning.replace('{count}', '2'));
            expect(exportRequest.metadata.every(([label, value]) => typeof label === 'string' && typeof value === 'string'))
                .toBe(true);
            expect(exportRequest.metadata).toEqual(expect.arrayContaining([
                expect.arrayContaining([messages.reports.usage.exclusionSummaryLabel, expect.any(String)]),
                [
                    messages.reports.usage.missingAcquisitionWarningLabel,
                    messages.reports.usage.missingAcquisitionWarning.replace('{count}', '2'),
                ],
            ]));
            expect(exportRequest.columns).toEqual([
                'label', 'title_count', 'copy_count', 'loan_count', 'rotation',
            ]);
            expect(exportRequest.headers).toHaveLength(5);
            wrapper.unmount();
        }
    });

    it('keeps selected columns in the URL and shares them with the CSV export', async () => {
        globalThis.__testRoute.query = {};
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const push = vi.fn().mockResolvedValue();
        globalThis.__testRouter.push = push;
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } }
        });
        await flushPromises();
        const callsBeforeColumnChange = get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage').length;

        await wrapper.get('[data-testid="usage-column-selector"]').trigger('click');
        await wrapper.get('[data-testid="usage-column-loan_share"]').setValue();
        await flushPromises();
        expect(wrapper.find('[data-testid="usage-report-grid"] thead').text()).toContain('reports.usage.loanShare');
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(callsBeforeColumnChange);
        expect(push).toHaveBeenLastCalledWith(expect.objectContaining({
            query: expect.objectContaining({ columns: 'title_count,copy_count,loan_count,rotation,loan_share' }),
        }));
        expect(JSON.parse(localStorage.getItem('bcd_usage_columns')).usage)
            .toEqual(['title_count', 'copy_count', 'loan_count', 'rotation', 'loan_share']);
        expect(wrapper.find('.usage-column-dropdown-backdrop').exists()).toBe(true);
        await wrapper.get('.usage-column-dropdown-backdrop').trigger('click');
        expect(wrapper.find('#usage-column-menu').exists()).toBe(false);

        await wrapper.get('[data-testid="usage-export"]').trigger('click');
        await flushPromises();
        expect(downloadPost).toHaveBeenCalledWith(
            '/reports/usage/export',
            expect.objectContaining({
                columns: ['label', 'title_count', 'copy_count', 'loan_count', 'rotation', 'loan_share'],
                headers: expect.arrayContaining([expect.any(String)]),
            }),
            'collection-usage.csv',
        );
        wrapper.unmount();
    });

    it('preserves stored columns and exposes no implicit selection control', async () => {
        globalThis.__testRoute.query = { group_by: 'item' };
        localStorage.setItem('bcd_usage_columns', JSON.stringify({
            usage: ['loan_share'], comparison: ['current', 'loan_change'],
        }));
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();

        await wrapper.get('[data-testid="usage-column-selector"]').trigger('click');
        expect(wrapper.get('[data-testid="usage-column-loan_share"]').element.checked).toBe(true);
        expect(wrapper.find('#usage-selection').exists()).toBe(false);
        const request = lastCallTo(get, '/reports/usage')[1];
        expect(request).not.toHaveProperty('selection');
        expect(request).not.toHaveProperty('preset');
        expect(JSON.parse(localStorage.getItem('bcd_usage_columns')).usage).toEqual(['loan_share']);
        wrapper.unmount();
    });

    it('loads the most-borrowed preset from unified-grid query state', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        const cql = 'stats.loanCount >= "1" AND dc.type == "Book" AND dc.date within "1990 2020"';
        globalThis.__testRoute.query = {
            group_by: 'title',
            report_period: 'last_365_days',
            cql,
            sort_by: 'rotation',
            direction: 'asc',
        };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const request = get.mock.calls.find(([endpoint]) => endpoint === '/reports/usage')?.[1];
        expect(request).toMatchObject({
            group_by: 'title',
            report_period: 'last_365_days',
            cql,
            sort_by: 'rotation',
            direction: 'asc',
        });
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('loads native rotation bounds in the unified usage grid', async () => {
        globalThis.__testRoute.params = {};
        const cql = 'stats.rotation >= "2.5" AND stats.rotation <= "8"';
        globalThis.__testRoute.query = { group_by: 'title', report_period: 'all', cql };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(response);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.find('[role="alert"]').exists()).toBe(false);
        expect(lastCallTo(get, '/reports/usage')?.[1]).toMatchObject({
            group_by: 'title', report_period: 'all', cql,
        });
        expect(wrapper.get('[data-testid="usage-report-grid"]').exists()).toBe(true);
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('localizes active quantitative filter chips by metric', async () => {
        globalThis.__testRoute.params = {};
        const cql = 'stats.copyCount >= "11" AND stats.inactiveProportion <= "0.23"';
        globalThis.__testRoute.query = {
            group_by: 'collection', report_period: 'all', cql,
        };
        globalThis.__testTranslate = (key, params) => translate(frMessages, key, params);
        mockCqlCompiler({ copy_count_min: '11', inactive_proportion_max: '0.23' });
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const chips = wrapper.get('[data-testid="usage-active-filters"]').text();
        expect(chips).toContain('Exemplaires: 11–…');
        expect(chips).toContain('Sans emprunt sur la période: …–0.23');
        expect(chips).not.toContain('reports.usage.filter_metric');
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('loads the never-borrowed preset and filters from unified-grid state', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        const cql = [
            'stats.loanCountAll <= "0"',
            'dc.type == "Book"',
            'bcd.condition == "damaged"',
            'dc.date within "1990 1990"',
            'bcd.acquired within "2020-01-01 2021-12-31"',
        ].join(' AND ');
        globalThis.__testRoute.query = {
            group_by: 'item',
            cql,
            report_period: 'all',
            sort_by: 'label',
            direction: 'asc',
            page: '2',
            page_size: '50',
        };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const request = get.mock.calls.find(([endpoint]) => endpoint === '/reports/usage')?.[1];
        expect(request).toMatchObject({
            group_by: 'item',
            report_period: 'all',
            cql,
            sort_by: 'label',
            direction: 'asc',
            limit: 50,
            offset: 50,
        });
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('loads the explicit CREW score facet in the shared item grid', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        const cql = 'bcd.crewScore >= "5"';
        globalThis.__testRoute.query = {
            group_by: 'item',
            report_period: 'all',
            cql,
            sort_by: 'crew_score',
            direction: 'desc',
        };
        mockCqlCompiler({ crew_score_min: '5' });
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const request = get.mock.calls.find(([endpoint]) => endpoint === '/reports/usage')?.[1];
        expect(request).toMatchObject({
            group_by: 'item', report_period: 'all', cql,
            sort_by: 'crew_score', direction: 'desc',
        });
        expect(wrapper.find('[role="alert"]').exists()).toBe(false);
        expect(wrapper.find('[data-testid="usage-report-grid"]').exists()).toBe(true);
        expect(request).not.toHaveProperty('selection');
        expect(request).not.toHaveProperty('preset');
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('clears item-only sort criteria when changing to title grouping', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        const cql = 'bcd.crewScore >= "5"';
        globalThis.__testRoute.query = {
            group_by: 'item', report_period: 'all', cql,
            sort_by: 'crew_score', direction: 'desc',
        };
        mockCqlCompiler({ crew_score_min: '5' });
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        await wrapper.get('#usage-group').setValue('title');
        await flushPromises();

        const request = lastCallTo(get, '/reports/usage')[1];
        expect(request).toMatchObject({ group_by: 'title', report_period: 'all', sort_by: 'loans' });
        expect(request).not.toHaveProperty('cql');
        expect(request).not.toHaveProperty('selection');
        expect(wrapper.find('[role="alert"]').exists()).toBe(false);
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('keeps grouping and display period alongside an explicit all-history facet', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        const cql = 'stats.loanCountAll <= "0"';
        globalThis.__testRoute.query = {
            group_by: 'title', report_period: 'last_365_days', cql,
        };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.vm.groupBy).toBe('title');
        expect(wrapper.vm.period).toBe('last_365_days');
        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({
            group_by: 'title', report_period: 'last_365_days', cql,
        });
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('loads the item score distribution and applies an inclusive CREW score interval', async () => {
        globalThis.__testRoute.params = { type: 'usage' };
        globalThis.__testRoute.query = { group_by: 'item', report_period: 'all' };
        mockCqlCompiler({
            crew_score_min: '4',
            crew_score_max: '7',
        });
        const itemResponse = {
            ...response,
            groups: response.groups.map(group => ({ ...group, crew_score: 4 })),
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return itemResponse;
            if (endpoint === '/reports/usage-facets/crew_score') {
                return { options: [
                    { key: '2', label: '2', copy_count: 3 },
                    { key: '4', label: '4', copy_count: 2 },
                    { key: '9', label: '9', copy_count: 1 },
                ] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } } });
        await flushPromises();

        expect(wrapper.find('[data-testid="usage-facet-crew_score"]').exists()).toBe(false);
        expect(get.mock.calls.some(([endpoint]) => endpoint.startsWith('/reports/usage-facets/'))).toBe(false);
        await wrapper.get('[data-testid="usage-column-selector"]').trigger('click');
        expect(wrapper.get('[data-testid="usage-column-title"]').exists()).toBe(true);
        expect(wrapper.get('[data-testid="usage-column-crew_score"]').element.checked).toBe(false);
        await wrapper.get('[data-testid="usage-column-crew_score"]').setValue(true);
        expect(wrapper.get('[data-testid="usage-report-grid"] thead').text()).toContain('reports.crew.score');
        expect(wrapper.get('[data-testid="usage-report-grid"] tbody').text()).toContain('4');
        await wrapper.vm.changeColumnSort('crew_score');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({
            group_by: 'item', sort_by: 'crew_score', direction: 'desc',
        });
        await openFocusCollection(wrapper);
        const metricPanel = wrapper.get('[data-testid="usage-facet-rotation"]');
        expect(metricPanel.find('[data-testid="usage-metric-distribution"]').exists()).toBe(true);
        expect(wrapper.find('[data-testid="usage-facet-crew_score"]').exists()).toBe(false);
        expect(get).toHaveBeenCalledWith('/reports/usage-facets/crew_score', expect.objectContaining({
            group_by: 'item', report_period: 'all',  limit: 100,
        }), expect.anything());
        await metricPanel.get('[data-testid="usage-metric-selector"]').setValue('crew_score');
        await flushPromises();
        expect(wrapper.vm.metricFacetHistogram.bins).toHaveLength(10);
        expect(wrapper.vm.metricFacetHistogram.value_count).toBe(6);
        expect(metricPanel.find('[data-testid="usage-metric-min"]').attributes('min')).toBe('0');
        expect(metricPanel.find('[data-testid="usage-metric-max"]').attributes('max')).toBe('9');
        expect(metricPanel.find('[data-testid="usage-metric-missing-count"]').exists()).toBe(false);
        expect(wrapper.text()).toContain('reports.crew.scoreHistogram');

        wrapper.vm.setMetricFacetBound('min', 4);
        wrapper.vm.setMetricFacetBound('max', 7);
        await flushPromises();
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({
            group_by: 'item',
            cql: 'bcd.crewScore within "4 7" sortBy bcd.crewScore/sort.descending',
        });
        expect(wrapper.text()).toContain('reports.crew.scoreHistogram: 4–7');
        wrapper.unmount();
        globalThis.__testRoute.params = {};
        globalThis.__testRoute.query = {};
    });

    it('offers an analytics refresh when the initial snapshot is missing', async () => {
        vi.spyOn(apiClient, 'get').mockRejectedValue(new ApiError(
            'analytics_refresh_required',
            'Actualisez les analyses avant de consulter les rapports.',
            { state: 'refresh_required' },
            409
        ));
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.find('[data-testid="usage-refresh-required"]').exists()).toBe(true);
        expect(wrapper.text()).toContain('reports.usage.snapshotRefreshRequired');
        wrapper.unmount();
    });

    it('offers a retry after the usage report request fails', async () => {
        let reportRequests = 0;
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            if (endpoint === '/reports/usage' && reportRequests++ === 0) {
                throw new Error('temporary network failure');
            }
            return response;
        });
        vi.spyOn(console, 'error').mockImplementation(() => {});
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.text()).toContain('reports.loadError');
        await wrapper.findAll('button').find(button => button.text().includes('common.retry')).trigger('click');
        await flushPromises();

        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(2);
        expect(wrapper.text()).not.toContain('reports.loadError');
        expect(wrapper.text()).toContain('Les aventures');
        wrapper.unmount();
    });

    it('aborts replaced report requests and never renders their late responses', async () => {
        const pending = [];
        const get = vi.spyOn(apiClient, 'get').mockImplementation((endpoint, _params, options) => {
            if (endpoint !== '/reports/usage') return Promise.resolve({ options: [] });
            return new Promise(resolve => pending.push({ resolve, signal: options?.signal }));
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        expect(pending).toHaveLength(1);

        await wrapper.find('#usage-group').setValue('author');
        await flushPromises();
        expect(pending).toHaveLength(2);
        expect(pending[0].signal.aborted).toBe(true);

        pending[1].resolve({
            ...response,
            groups: [{ ...response.groups[0], label: 'Newest result' }],
        });
        await flushPromises();
        pending[0].resolve({
            ...response,
            groups: [{ ...response.groups[0], label: 'Stale result' }],
        });
        await flushPromises();

        expect(wrapper.text()).toContain('Newest result');
        expect(wrapper.text()).not.toContain('Stale result');
        wrapper.unmount();
    });

    it('aborts a replaced facet search and ignores its late options', async () => {
        const pending = [];
        const get = vi.spyOn(apiClient, 'get').mockImplementation((endpoint, params, options) => {
            if (endpoint === '/reports/usage-facets/shelf' && params?.search) {
                return new Promise(resolve => pending.push({ resolve, signal: options?.signal }));
            }
            if (endpoint === '/reports/usage-facets/shelf') return Promise.resolve({ options: [] });
            if (endpoint === '/reports/usage') return Promise.resolve(response);
            return Promise.resolve({ options: [] });
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const firstRequest = wrapper.vm.loadOptions('shelf', 'b');
        const secondRequest = wrapper.vm.loadOptions('shelf', 'bd');
        expect(pending).toHaveLength(2);
        expect(pending[0].signal.aborted).toBe(true);

        pending[1].resolve({ options: [{ key: 'bd-new', label: 'BD Nouveau' }] });
        await secondRequest;
        pending[0].resolve({ options: [{ key: 'bd-old', label: 'BD Ancien' }] });
        await firstRequest;

        expect(get).toHaveBeenCalledWith(
            '/reports/usage-facets/shelf',
            expect.objectContaining({ search: 'bd' }),
            expect.objectContaining({ signal: expect.any(AbortSignal) }),
        );
        wrapper.unmount();
    });

    it('loads grouped results and supports focused collection filters', async () => {
        globalThis.__testTranslate = (key, params) => translate(frMessages, key, params);
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint.startsWith('/reports/usage-facets/')) return {
                options: endpoint.endsWith('/shelf') ? [
                    { key: 'bd-a', label: 'BD-A', copy_count: 2 }, { key: 'bd-b', label: 'BD-B', copy_count: 1 }
                ] : endpoint.endsWith('/medium_type') ? [
                    { key: 'bande dessinée', label: 'Bande dessinée', copy_count: 2 }
                ] : [], total: 0,
            };
            return {};
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.text()).toContain('Les aventures');
        const filterControls = wrapper.get('.usage-filter-controls').element;
        const summaryFooter = wrapper.get('[data-testid="usage-summary-footer"]').element;
        expect(summaryFooter.tagName).toBe('TFOOT');
        expect(filterControls.compareDocumentPosition(summaryFooter) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(wrapper.find('[data-testid="usage-graphical-facets"]').exists()).toBe(false);
        expect(wrapper.vm.focusCollectionOpen).toBe(false);
        expect(wrapper.find('[data-testid="usage-focus-collection"]').exists()).toBe(false);
        expect(wrapper.get('[data-testid="usage-advanced-filters-toggle"]').text())
            .toContain(frMessages.catalog.advanced_filters);
        expect(wrapper.get('[data-testid="usage-clear-filters"]').text())
            .toContain(frMessages.catalog.clear_filters);
        expect(wrapper.text()).not.toContain(frMessages.reports.usage.focusCollection);
        await openFocusCollection(wrapper);
        const facetPanel = wrapper.get('[data-testid="usage-graphical-facets"]').element;
        expect(facetPanel.compareDocumentPosition(summaryFooter) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        const headers = wrapper.get('[data-testid="usage-report-grid"]').findAll('th');
        expect(headers.every(header => Boolean(header.attributes('title')))).toBe(true);
        expect(headers[1].attributes('title'))
            .toBe('Valeur du regroupement choisi pour cette ligne (notice, auteur, rayon, etc.).');
        expect(headers[4].attributes('title'))
            .toBe('Nombre d’emprunts comptabilisés pour ce groupe pendant la période sélectionnée.');
        expect(wrapper.find('[data-testid="usage-quality-details"]').exists()).toBe(false);
        expect(wrapper.text()).not.toContain('reports.usage.scopeSummary');
        expect(wrapper.text()).not.toContain('reports.usage.exclusionSummary');
        expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({
            group_by: 'title', report_period: 'school_year_to_date',
        }), expect.anything());

        await wrapper.find('#usage-group').setValue('author');
        await flushPromises();
        expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({ group_by: 'author' }), expect.anything());
        expect(wrapper.get('.usage-report-table thead th:first-child').text()).toBe(frMessages.reports.usage.groupAuthor);

        expect(wrapper.vm.groupOptions.map(([value]) => value)).toContain('item');
        expect(wrapper.find('#usage-selection').exists()).toBe(false);
        const shelfPanel = wrapper.get('[data-testid="usage-facet-shelf"]');
        await shelfPanel.findAll('button')[0].trigger('click');
        await shelfPanel.findAll('button')[1].trigger('click');
        await flushPromises();
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(2);
        expect(wrapper.vm.activeFilterChips).toHaveLength(0);
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        const request = lastCallTo(get, '/reports/usage')[1];
        expect(request.cql).toContain('bcd.shelf');
        expect(request.cql).toContain('BD-A');
        expect(request.cql).toContain('BD-B');
        expect(wrapper.vm.activeFilterChips).toHaveLength(2);
        wrapper.unmount();
    });

    it('shows and filters unreported values in categorical facets', async () => {
        globalThis.__testTranslate = (key, params) => translate(frMessages, key, params);
        const missingFacetFields = ['shelf', 'medium_type', 'collection', 'target_audience', 'level', 'author'];
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (missingFacetFields.some(field => endpoint === `/reports/usage-facets/${field}`)) {
                return { options: [{ key: '__missing__', label: null, copy_count: 17 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, ...missingFacetFields);

        for (const field of missingFacetFields) {
            const missingOption = wrapper.get(`[data-testid="usage-facet-${field}"]`).findAll('button')
                .find(button => button.text().includes(frMessages.reports.usage.missingValue));
            expect(missingOption, `${field} should expose the missing-value bucket`).toBeDefined();
            expect(missingOption.text()).toContain('17');
            await missingOption.trigger('click');
            expect(wrapper.vm.draftFilters[field]).toContain('__missing__');
        }
        wrapper.unmount();
    });

    it('groups and filters by the catalog reading level', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage-facets/level') {
                return { options: [{ key: 'cp', label: 'CP', copy_count: 2 }], total: 1 };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'level');

        await wrapper.find('#usage-group').setValue('level');
        await flushPromises();
        await wrapper.get('[data-testid="usage-facet-level"]').get('button').trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({ group_by: 'level' });
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('bcd.level ==/ignorecase "CP"');
        expect(wrapper.text()).toContain('reports.usage.levelSemantics');
        expect(wrapper.get('[data-testid="usage-facet-level"]').exists()).toBe(true);
        expect(enMessages.reports.usage.coverageField.level).toBe('Book reading level');
        expect(frMessages.reports.usage.coverageField.level).toBe('Niveau du livre');
        wrapper.unmount();
    });

    it('loads direct metric facets from a copied URL without implicit state', async () => {
        const cql = [
            'stats.loanCountAll <= "0"',
            'stats.loanCount730d <= "2"',
            'bcd.crewScore >= "5"',
        ].join(' AND ');
        globalThis.__testRoute.query = {
            group_by: 'item', report_period: 'last_365_days', cql,
        };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({
            group_by: 'item', report_period: 'last_365_days', cql,
        });
        expect(lastCallTo(get, '/reports/usage')[1]).not.toHaveProperty('selection');
        expect(lastCallTo(get, '/reports/usage')[1]).not.toHaveProperty('preset');
        expect(wrapper.find('#usage-selection').exists()).toBe(false);
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('does not infer acquisition dates or implicit preset state from report dimensions', async () => {
        globalThis.__testRoute.query = {
            group_by: 'item', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc',
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const request = lastCallTo(get, '/reports/usage')[1];
        expect(request).not.toHaveProperty('acquired_from');
        expect(request).not.toHaveProperty('acquired_to');
        expect(request).not.toHaveProperty('preset');
        expect(request).not.toHaveProperty('selection');
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('applies explicit scarce-title filters and renders populated results in the shared usage grid', async () => {
        const cql = 'stats.copyCount <= "2" AND stats.loanCount >= "1"';
        globalThis.__testRoute.query = {
            group_by: 'title', report_period: 'last_365_days', cql,
            sort_by: 'rotation', direction: 'desc',
        };
        mockCqlCompiler();
        const scarceResult = {
            ...response,
            groups: [{
                key: 'rare-title-42', label: 'Rare title', rank: 1,
                title_count: 1, copy_count: 2, loan_count: 1, rotation: 0.5,
                inactive_proportion: 0,
            }],
            pagination: { limit: 25, offset: 0, total: 1 },
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return scarceResult;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } }
        });
        await flushPromises();

        expect(wrapper.vm.groupBy).toBe('title');
        expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({
            group_by: 'title',
            report_period: 'last_365_days',
            cql,
            sort_by: 'rotation',
        }), expect.anything());
        const grid = wrapper.get('[data-testid="usage-report-grid"]');
        expect(grid.text()).toContain('Rare title');
        expect(grid.text()).toContain('2');
        expect(grid.text()).toContain('1');

        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('keeps comparison optional and compares the selected period in the shared grid', async () => {
        globalThis.__testRoute.query = {
            group_by: 'title', report_period: 'last_365_days', sort_by: 'label', direction: 'asc',
        };
        const gridResponse = {
            ...comparisonResponse,
            group_by: 'title',
            pagination: { limit: 25, offset: 0, total: 2 },
            groups: [{
                key: '42', label: 'Les aventures', rank: 1,
                current: {
                    title_count: 1, copy_count: 2, loan_count: 6, rotation: 3,
                    loan_share: 0.45, inactive_proportion: 0.4,
                },
                previous: {
                    title_count: 1, copy_count: 2, loan_count: 3, rotation: 1.5,
                    loan_share: 0.3, inactive_proportion: 0.2,
                },
                trend: [
                    {
                        start_date: '2024-01-01', end_date: '2024-01-07', loan_count: 3, rotation: 1.5,
                        loan_share: 0.3, inactive_proportion: 0.2,
                    },
                    {
                        start_date: '2024-01-08', end_date: '2024-01-14', loan_count: 4, rotation: 2,
                        loan_share: 0.35, inactive_proportion: 0.3,
                    },
                    {
                        start_date: '2024-01-15', end_date: '2024-01-21', loan_count: 6, rotation: 3,
                        loan_share: 0.45, inactive_proportion: 0.4,
                    },
                ],
                loan_change: 3,
            }, {
                key: '43', label: 'Other title', rank: 2,
                current: {
                    title_count: 1, copy_count: 2, loan_count: 12, rotation: 6,
                    loan_share: 0.6, inactive_proportion: 0.6,
                },
                previous: {
                    title_count: 1, copy_count: 2, loan_count: 0, rotation: 0,
                    loan_share: 0.25, inactive_proportion: 0.1,
                },
                trend: [
                    {
                        start_date: '2024-01-01', end_date: '2024-01-07', loan_count: 12, rotation: 6,
                        loan_share: 0.6, inactive_proportion: 0.6,
                    },
                    {
                        start_date: '2024-01-08', end_date: '2024-01-14', loan_count: 6, rotation: 3,
                        loan_share: 0.4, inactive_proportion: 0.3,
                    },
                    {
                        start_date: '2024-01-15', end_date: '2024-01-21', loan_count: 0, rotation: 0,
                        loan_share: 0.25, inactive_proportion: 0.1,
                    },
                ],
                loan_change: -12,
            }],
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/comparison') return gridResponse;
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue(response.snapshot);
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')).toBeTruthy();
        expect(lastCallTo(get, '/reports/usage/comparison')).toBeUndefined();
        expect(wrapper.get('#usage-compare-with').element.value).toBe('none');
        expect(wrapper.find('[data-testid="usage-comparison-date-hint"]').exists()).toBe(false);
        expect(wrapper.find('#usage-previous-start').exists()).toBe(false);
        await wrapper.get('#usage-compare-with').setValue('same_period_last_year');
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage/comparison')[1]).toMatchObject({
            group_by: 'title',
            report_period: 'last_365_days',
            comparison_mode: 'same_period_last_year',
        });
        expect(wrapper.get('[data-testid="usage-comparison-date-hint"]').exists()).toBe(true);
        expect(wrapper.get('[data-testid="usage-comparison-grid"]').text()).toContain('Les aventures');
        expect(wrapper.vm.usageColumns[0].label).toBe('reports.usage.group');
        expect(wrapper.vm.usageColumns.map(column => column.key)).toEqual([
            'label', 'loan_count', 'rotation', 'loan_share', 'inactive_proportion',
        ]);
        expect(wrapper.get('[data-testid="usage-comparison-grid"] thead').text())
            .not.toContain('comparisonCurrentRange');
        const loanComparisonCell = wrapper.get('[data-testid="usage-comparison-cell-loan_count"]').text();
        expect(loanComparisonCell).toContain('6');
        expect(loanComparisonCell).toContain('3');
        expect(loanComparisonCell).toContain('+3');
        expect(loanComparisonCell).not.toContain('A');
        expect(loanComparisonCell).not.toContain('B');
        expect(loanComparisonCell).toContain('Δ');
        expect(wrapper.get('[data-testid="usage-comparison-cell-loan_count"] .usage-comparison-cell__delta')
            .element.parentElement.classList.contains('usage-comparison-cell__timeline')).toBe(true);
        expect(wrapper.get('[data-testid="usage-comparison-cell-loan_count"] svg polyline').exists()).toBe(true);
        expect(wrapper.get('[data-testid="usage-comparison-cell-loan_count"] polyline').attributes('points'))
            .toBe('2,16.5 32,15 62,12');
        const pointTooltip = wrapper.get('[data-testid="usage-comparison-cell-loan_count"] circle title').text();
        expect(pointTooltip).toContain('2024');
        expect(pointTooltip).toContain(' – ');
        expect(pointTooltip).toContain(': 3');
        for (const metric of ['loan_count', 'rotation', 'loan_share', 'inactive_proportion']) {
            const cell = wrapper.get(`[data-testid="usage-comparison-cell-${metric}"]`);
            const svg = cell.get('svg');
            Object.defineProperty(svg.element, 'getBoundingClientRect', {
                configurable: true,
                value: () => ({ left: 0, top: 0, width: 64, height: 24 }),
            });
            await svg.trigger('pointermove', { clientX: 32, clientY: 12 });
            expect(cell.get('[role="tooltip"]').text()).toContain('2024');
        }
        expect(wrapper.vm.comparisonTrendScaleMax('loan_count')).toBe(12);
        expect(wrapper.find('[data-testid="usage-comparison-cell-title_count"] svg').exists()).toBe(false);
        expect(wrapper.get('[data-testid="usage-comparison-trend-note"]').text())
            .toContain('reports.usage.comparisonTrendNote');
        expect(wrapper.find('[data-testid="usage-report-grid"]').exists()).toBe(false);
        expect(wrapper.text()).toContain('reports.usage.comparisonHistoryRanges');
        expect(wrapper.find('[data-testid="guided-report-evolution"]').exists()).toBe(false);
        expect(wrapper.find('[data-testid="usage-refresh"]').exists()).toBe(true);
        await wrapper.get('[data-testid="usage-refresh"]').trigger('click');
        await flushPromises();
        expect(post).toHaveBeenCalledWith('/reports/usage/refresh', {});
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage/comparison')).toHaveLength(2);
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('restricts item comparison column options to exportable comparison values', async () => {
        globalThis.__testRoute.query = {
            group_by: 'item', report_period: 'last_365_days', compare_with: 'same_period_last_year',
        };
        const gridResponse = {
            ...comparisonResponse,
            group_by: 'item',
            pagination: { limit: 25, offset: 0, total: 1 },
            groups: [{
                key: 'copy-1', label: 'BCD-1', title: 'Les aventures', rank: 1,
                current: { title_count: 1, copy_count: 1, loan_count: 2, rotation: 2, crew_score: 3 },
                previous: { title_count: 1, copy_count: 1, loan_count: 1, rotation: 1, crew_score: 2 },
                loan_change: -1,
            }],
        };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage/comparison' ? gridResponse : { options: [] });
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();

        const optionKeys = wrapper.vm.columnOptions.map(([key]) => key);
        expect(optionKeys).toContain('title');
        expect(optionKeys).not.toEqual(expect.arrayContaining([
            'title_count', 'copy_count', 'holdings_share', 'crew_score',
        ]));
        expect(optionKeys).not.toEqual(expect.arrayContaining([
            'condition', 'shelf_location', 'acquisition_date', 'last_inventoried_at', 'publication_year',
        ]));
        await wrapper.get('[data-testid="usage-export"]').trigger('click');
        await flushPromises();
        const [, payload] = downloadPost.mock.calls[0];
        expect(payload.columns).not.toEqual(expect.arrayContaining([
            'condition', 'shelf_location', 'acquisition_date', 'last_inventoried_at', 'publication_year',
        ]));
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it.each(['school_year_to_date', 'last_7_days', 'last_30_days'])(
        'uses explicit custom dates for comparison facets with %s', async period => {
            globalThis.__testRoute.query = {
                group_by: 'title', report_period: period, compare_with: 'same_period_last_year',
            };
            const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
                if (endpoint === '/reports/usage/comparison') return comparisonResponse;
                if (endpoint === '/reports/usage') return response;
                return { options: [] };
            });
            const wrapper = mount(UsageReport, {
                global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
            });
            await flushPromises();
            await openFocusCollection(wrapper);
            await enableFacetPanels(wrapper, 'shelf');

            const facetCall = get.mock.calls.find(([endpoint]) => endpoint === '/reports/usage-facets/shelf');
            expect(facetCall).toBeDefined();
            expect(facetCall[1]).toMatchObject({
                report_period: 'custom', start_date: '2025-09-01', end_date: '2026-04-20',
            });
            expect(facetCall[1]).toHaveProperty('report_period', 'custom');
            wrapper.unmount();
            globalThis.__testRoute.query = {};
        },
    );

    it('opens the school-year comparison from explicit period and comparison criteria', async () => {
        globalThis.__testRoute.query = {
            group_by: 'shelf',
            report_period: 'school_year_to_date',
            sort_by: 'loans', direction: 'desc',
            compare_with: 'same_period_last_year',
            columns: 'title_count,copy_count,loan_count,rotation',
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/comparison') return {
                ...comparisonResponse, group_by: 'shelf',
                pagination: { limit: 25, offset: 0, total: 0 }, groups: [],
            };
            return { options: [] };
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage/comparison')[1]).toMatchObject({
            group_by: 'shelf', report_period: 'school_year_to_date',
            comparison_mode: 'same_period_last_year',
        });
        expect(lastCallTo(get, '/reports/usage')).toBeUndefined();
        expect(wrapper.get('.page-title').text()).toBe('reports.tabs.usage');
        expect(wrapper.find('[data-testid="usage-comparison-grid"]').exists()).toBe(true);
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('loads the current-school-year acquisition cohort with loan counts and its acquisition window', async () => {
        const cql = 'bcd.acquired within "2025-09-01 2026-06-15"';
        globalThis.__testRoute.query = {
            group_by: 'item', report_period: 'school_year_to_date',
            sort_by: 'loans', direction: 'desc', cql,
            columns: 'title,copy_count,loan_count',
        };
        mockCqlCompiler();
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({
            group_by: 'item', report_period: 'school_year_to_date',
            sort_by: 'loans', direction: 'desc', cql,
        });
        expect(wrapper.get('[data-testid="usage-report-grid"] thead').text()).toContain('reports.usage.loans');
        expect(wrapper.get('[data-testid="usage-report-grid"] thead').text()).not.toContain('reports.usage.titleDetail');
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('uses custom period B dates for comparison, CSV, and whole-selection print', async () => {
        globalThis.__testRoute.query = {
            group_by: 'title', report_period: 'custom', start_date: '2025-01-01', end_date: '2025-01-31',
        };
        const gridResponse = {
            ...comparisonResponse,
            group_by: 'title',
            pagination: { limit: 50, offset: 0, total: 1 },
            groups: [{
                key: '42', label: 'Les aventures', rank: 1,
                current: { title_count: 1, copy_count: 2, loan_count: 6, rotation: 3 },
                previous: { title_count: 1, copy_count: 2, loan_count: 3, rotation: 1.5 },
                loan_change: 3,
            }],
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/comparison') return gridResponse;
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const push = vi.fn().mockResolvedValue();
        globalThis.__testRouter.push = push;
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const printWindow = createPrintWindow();
        vi.spyOn(window, 'open').mockReturnValue(printWindow);
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub, RouterLink: true } },
        });
        await flushPromises();

        await wrapper.get('#usage-compare-with').setValue('custom');
        await flushPromises();
        expect((wrapper.get('#usage-previous-start').element).required).toBe(true);
        expect(wrapper.get('#usage-previous-start').classes()).toContain('is-invalid');
        expect(wrapper.get('#usage-previous-end').classes()).toContain('is-invalid');
        expect(wrapper.text()).not.toContain('comparisonDatesRequired');
        expect(wrapper.text()).not.toContain('Saisissez les deux dates de début et de fin de la période B.');

        await wrapper.get('#usage-previous-start').setValue('2024-01-01');
        await wrapper.get('#usage-previous-end').setValue('2024-01-31');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage/comparison')[1]).toMatchObject({
            group_by: 'title',
            report_period: 'custom',
            start_date: '2025-01-01',
            end_date: '2025-01-31',
            comparison_mode: 'custom',
            previous_start_date: '2024-01-01',
            previous_end_date: '2024-01-31',
        });
        expect(wrapper.get('[data-testid="usage-comparison-grid"]').text()).toContain('Les aventures');
        expect(wrapper.find('.usage-pagination').exists()).toBe(true);
        expect(push).toHaveBeenLastCalledWith(expect.objectContaining({
            query: expect.objectContaining({
                compare_with: 'custom',
                start_date: '2025-01-01',
                previous_start_date: '2024-01-01',
                previous_end_date: '2024-01-31',
            }),
        }));

        expect(wrapper.find('#usage-selection').exists()).toBe(false);

        expect(wrapper.find('#usage-sort').exists()).toBe(false);
        const changeColumnIndex = wrapper.vm.usageColumns.findIndex(column => column.key === 'loan_count');
        await wrapper.findAll('th').at(changeColumnIndex + 1).trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage/comparison')[1]).toMatchObject({
            sort_by: 'loans', direction: 'asc',
        });
        await wrapper.get('[data-testid="usage-export"]').trigger('click');
        await flushPromises();
        expect(downloadPost).toHaveBeenCalledWith(
            '/reports/usage/comparison/export',
            expect.objectContaining({
                report_period: 'custom', start_date: '2025-01-01', previous_start_date: '2024-01-01',
                comparison_mode: 'custom', sort_by: 'loans', direction: 'asc',
                columns: ['label', 'loan_count', 'rotation', 'loan_share', 'inactive_proportion'],
                headers: expect.arrayContaining([expect.any(String)]),
            }),
            'collection-usage-comparison.csv',
        );

        await wrapper.get('[data-testid="usage-print-all"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage/comparison')[1]).toMatchObject({ limit: 100, offset: 0 });
        expect(printWindow.document.body.textContent).toContain('Les aventures');
        expect(printWindow.document.body.textContent).toContain('+3');
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('uses shared pagination controls and requests the selected page size and offset', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint, params = {}) => {
            if (endpoint === '/reports/usage') {
                return { ...response, pagination: { limit: params.limit, offset: params.offset, total: 120 } };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.findComponent({ name: 'DataTable' }).exists()).toBe(true);
        expect(wrapper.findComponent({ name: 'Pagination' }).exists()).toBe(true);
        await wrapper.findAll('.usage-pagination button').find(button => button.text().includes('common.next')).trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')).toEqual(['/reports/usage', expect.objectContaining({ limit: 25, offset: 25 }), expect.anything()]);

        await wrapper.get('.usage-pagination select').setValue('100');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')).toEqual(['/reports/usage', expect.objectContaining({ limit: 100, offset: 0 }), expect.anything()]);
        wrapper.unmount();
    });

    it('shows notice details in the main row without a drilldown request', async () => {
        globalThis.__testRoute.query = { group_by: 'item', report_period: 'all' };
        const noticeResponse = {
            ...response,
            group_by: 'item',
            groups: [{
                ...response.groups[0],
                key: '42',
                label: '999',
                item_id: '999',
                title: 'Gribouille, le chien de la plage',
                title_id: 42,
                authors: ['Wolfram Hänel'],
                medium_type: 'Livre',
                collection: "C'est moi qui lis",
                series_number: '41',
            }],
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? noticeResponse : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const grid = wrapper.get('[data-testid="usage-report-grid"]');
        expect(grid.text()).toContain('Gribouille, le chien de la plage');
        expect(grid.text()).toContain("C'est moi qui lis");
        expect(grid.text()).toContain('41');
        expect(grid.text()).toContain('Wolfram Hänel');
        expect(grid.text()).toContain('Livre');
        expect(grid.text()).toContain('999');
        expect(grid.find('a.record-title-link').attributes('href')).toBe('#');
        expect(grid.find('tbody button').exists()).toBe(false);
        expect(get.mock.calls.some(([path]) => path === '/reports/usage/drilldown')).toBe(false);
        wrapper.unmount();
        globalThis.__testRoute.query = {};
    });

    it('loads facet suggestions on demand and cross-filters them by other selected dimensions', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint, params = {}) => {
            if (endpoint === '/reports/usage') return response;
            return endpoint.endsWith('/medium_type')
                ? { options: [{ key: 'bande dessinée', label: 'Bande dessinée', copy_count: 2 }] }
                : { options: [{ key: 'bd-a', label: 'BD-A', copy_count: 1 }] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const initialFacetPaths = get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))
            .map(([path]) => path);
        expect(initialFacetPaths).toEqual([]);
        expect(wrapper.find('[data-testid="usage-graphical-facets"]').exists()).toBe(false);
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'level', 'author', 'publication_year');
        expect(get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))
            .map(([path]) => path)).toEqual(expect.arrayContaining([
            '/reports/usage-facets/shelf', '/reports/usage-facets/medium_type', '/reports/usage-facets/publication_year',
        ]));
        expect(wrapper.find('#usage-search-shelf').exists()).toBe(false);
        expect(wrapper.find('#usage-language').exists()).toBe(false);
        expect(wrapper.find('#usage-condition').exists()).toBe(false);
        expect(wrapper.get('[data-testid="usage-facet-level"]').exists()).toBe(true);
        expect(wrapper.get('[data-testid="usage-facet-author"]').exists()).toBe(true);
        const mediumTypeRow = wrapper.get('[data-testid="usage-facet-medium_type"]');
        await mediumTypeRow.get('button').trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        const shelfFacetCall = get.mock.calls.find(([path, params]) =>
            path === '/reports/usage-facets/shelf' && params.cql?.includes('dc.type')
        );
        expect(shelfFacetCall).toBeDefined();
        expect(shelfFacetCall[1].cql.toLowerCase()).toContain('bande dessinée');
        await wrapper.get('#usage-search-author').trigger('click');
        await flushPromises();
        const authorFacetCall = get.mock.calls.find(([path, params]) =>
            path === '/reports/usage-facets/author' && params.cql?.includes('dc.type')
        );
        expect(authorFacetCall).toBeDefined();
        expect(authorFacetCall[1].cql.toLowerCase()).toContain('bande dessinée');
        expect(wrapper.findAll('[role="option"]')).toHaveLength(1);
        wrapper.unmount();
    });

    it('uses graphical language and condition facets and cross-filters their counts', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint.endsWith('/language')) {
                return { options: [{ key: 'en', label: 'en', copy_count: 2 }] };
            }
            if (endpoint.endsWith('/condition')) {
                return { options: [{ key: 'damaged', label: 'damaged', copy_count: 1 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'language', 'condition');

        expect(wrapper.get('[data-testid="usage-facet-language"]').text()).toContain('en');
        expect(wrapper.get('[data-testid="usage-facet-condition"]').text()).toContain('reports.usage.damaged');
        expect(wrapper.find('#usage-language').exists()).toBe(false);
        expect(wrapper.find('#usage-condition').exists()).toBe(false);
        const languageFacetCall = get.mock.calls.find(([endpoint]) => endpoint.endsWith('/language'));
        expect(languageFacetCall[1]).not.toHaveProperty('language');

        await wrapper.get('[data-testid="usage-facet-language"]').get('button').trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        const conditionFacetCall = get.mock.calls.filter(([endpoint]) => endpoint.endsWith('/condition')).at(-1);
        expect(conditionFacetCall[1].cql).toContain('dc.language ==/ignorecase "en"');

        await wrapper.get('[data-testid="usage-facet-condition"]').get('button').trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        const reportCall = get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage').at(-1);
        expect(reportCall[1].cql).toContain('dc.language ==/ignorecase "en"');
        expect(reportCall[1].cql).toContain('bcd.condition ==/ignorecase "damaged"');
        expect(wrapper.text()).toContain('reports.usage.language: en');
        expect(wrapper.text()).toContain('reports.usage.condition: reports.usage.damaged');
        wrapper.unmount();
    });

    it('uses graphical year facets for ranges and keeps missing-year filtering available', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        const push = vi.spyOn(globalThis.__testRouter, 'push');
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint.endsWith('/publication_year')) {
                return { options: [
                    { key: '1999', label: '1999', copy_count: 3 },
                    { key: '2000', label: '2000', copy_count: 2 },
                    { key: '2001', label: '2001', copy_count: 1 },
                    { key: '__missing__', label: null, copy_count: 1 },
                ] };
            }
            if (endpoint.endsWith('/acquisition_year')) {
                return { options: [
                    { key: '2021', label: '2021', copy_count: 3 },
                    { key: '2022', label: '2022', copy_count: 2 },
                    { key: '2023', label: '2023', copy_count: 1 },
                    { key: '__missing__', label: null, copy_count: 1 },
                ] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        expect(get.mock.calls.some(([endpoint]) => endpoint.startsWith('/reports/usage-facets/'))).toBe(false);
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'publication_year', 'acquisition_year');

        expect(get.mock.calls.some(([endpoint]) => endpoint.endsWith('/publication_year'))).toBe(true);
        const publicationPanel = wrapper.get('[data-testid="usage-facet-publication_year"]');
        await publicationPanel.findAll('input[type="range"]')[0].setValue('2000');
        await publicationPanel.findAll('button').find(button => button.text().includes('reports.usage.missingValue')).trigger('click');

        const acquisitionPanel = wrapper.get('[data-testid="usage-facet-acquisition_year"]');
        expect(acquisitionPanel.find('.pub-year-panel').exists()).toBe(true);
        expect(acquisitionPanel.findAll('.pub-year-histogram-bar')).toHaveLength(3);
        const missingAcquisitionButton = acquisitionPanel.findAll('button')
            .find(button => button.text().includes('reports.usage.missingValue'));
        expect(missingAcquisitionButton).toBeDefined();
        expect(missingAcquisitionButton.text()).toContain('1');
        await missingAcquisitionButton.trigger('click');
        await acquisitionPanel.findAll('input[type="range"]')[0].setValue('2022');
        await flushPromises();
        expect(acquisitionPanel.find('#usage-acq-from').exists()).toBe(false);
        expect(acquisitionPanel.find('#usage-acq-to').exists()).toBe(false);

        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        const reportCall = get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage').at(-1);
        expect(reportCall[1].cql).toContain('dc.date within "2000 2001"');
        expect(reportCall[1].cql).toContain('bcd.missingPublicationYear = "true"');
        expect(reportCall[1].cql).toContain('bcd.missingAcquisitionDate = "true"');
        expect(reportCall[1].cql).toContain('bcd.acquired within "2022-01-01 2023-12-31"');
        expect(push.mock.calls.at(-1)[0].query.cql).toBe(reportCall[1].cql);
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
    });

    it('shows a disabled zero missing-value bucket across empty categorical facets', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        globalThis.__testRoute.query = { group_by: 'item', report_period: 'all' };
        const fields = [
            'shelf', 'medium_type', 'collection', 'target_audience', 'level',
            'author', 'reader_age', 'language', 'condition',
        ];
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, ...fields, 'publication_year', 'acquisition_year');

        for (const field of fields) {
            const panelId = field === 'reader_age' ? 'reader-age' : field;
            const panel = wrapper.get(`[data-testid="usage-facet-${panelId}"]`);
            const missingOption = panel.findAll('button')
                .find(button => button.text().includes('reports.usage.missingValue'));
            expect(missingOption, `${field} should show the missing bucket`).toBeDefined();
            expect(missingOption.text()).toContain('0');
            expect(missingOption.element.disabled).toBe(true);
        }
        for (const field of ['publication_year', 'acquisition_year']) {
            const missingOption = wrapper.get(`[data-testid="usage-facet-${field}"]`)
                .findAll('button').find(button => button.text().includes('reports.usage.missingValue'));
            expect(missingOption).toBeDefined();
            expect(missingOption.text()).toContain('(0)');
            expect(missingOption.element.disabled).toBe(true);
        }
        const metricMissing = wrapper.get('[data-testid="usage-metric-missing-count"]');
        expect(metricMissing.text()).toContain('reports.usage.missingValue');
        expect(metricMissing.text()).toContain('0');
        await wrapper.get('[data-testid="usage-metric-selector"]').setValue('crew_score');
        await flushPromises();
        expect(wrapper.find('[data-testid="usage-metric-missing-count"]').exists()).toBe(false);
        expect(wrapper.find('[data-testid="crew-score-missing-count"]').exists()).toBe(false);
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
        globalThis.__testRoute.query = {};
    });

    it('allows selecting and applying the missing-language bucket', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint.endsWith('/language')) {
                return { options: [{ key: '__missing__', label: null, copy_count: 2190 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'language');

        const languagePanel = wrapper.get('[data-testid="usage-facet-language"]');
        const missingOption = languagePanel.findAll('button')
            .find(button => button.text().includes('reports.usage.missingValue'));
        expect(missingOption).toBeDefined();
        expect(missingOption.text().replace(/\s/g, '')).toContain('2190');
        expect(missingOption.element.disabled).toBe(false);
        await missingOption.trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        const reportCall = get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage').at(-1);
        expect(reportCall[1].cql).toContain('dc.language ==/ignorecase "__missing__"');
        expect(wrapper.get('[data-testid="usage-active-filters"]').text())
            .toContain('reports.usage.missingValue');
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
    });

    it('keeps missing acquisition filtering available from report coverage', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        const reportWithMissingDates = {
            ...response,
            coverage: {
                ...response.coverage,
                acquisition_date: { missing_copy_count: 8 },
            },
        };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return reportWithMissingDates;
            if (endpoint.endsWith('/acquisition_year')) {
                return { options: [{ key: '2022', label: '2022', copy_count: 3 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'acquisition_year');

        const acquisitionPanel = wrapper.get('[data-testid="usage-facet-acquisition_year"]');
        const missingOption = acquisitionPanel.findAll('button')
            .find(button => button.text().includes('reports.usage.missingValue'));
        expect(missingOption).toBeDefined();
        expect(missingOption.text()).toContain('8');
        await missingOption.trigger('click');
        expect(wrapper.vm.draftAdvanced.include_missing_acquisition_date).toBe(true);
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
    });

    it('shows the empty acquisition bucket as disabled when no dates are missing', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return {
                ...response,
                coverage: { ...response.coverage, acquisition_date: { missing_copy_count: 0 } },
            };
            if (endpoint.endsWith('/acquisition_year')) {
                return { options: [{ key: '2022', label: '2022', copy_count: 3 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'acquisition_year');

        const missingOption = wrapper.get('[data-testid="usage-facet-acquisition_year"]')
            .findAll('button').find(button => button.text().includes('reports.usage.missingValue'));
        expect(missingOption).toBeDefined();
        expect(missingOption.text()).toContain('(0)');
        expect(missingOption.element.disabled).toBe(true);
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
    });

    it('filters a shelf through its graphical facet', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage-facets/shelf') {
                return { options: [{ key: 'bd-a', label: 'BD-A', copy_count: 2 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);

        const shelfPanel = wrapper.get('[data-testid="usage-facet-shelf"]');
        expect(shelfPanel.text()).toContain('BD-A');
        await shelfPanel.get('button').trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')?.[1].cql).toContain('bcd.shelf ==/ignorecase "BD-A"');
        wrapper.unmount();
    });

    it('keeps CQL text-field constraints when graphical filters are applied', async () => {
        const cql = 'dc.title = "Les aventures"';
        const schema = {
            indexes: [
                { index: 'dc.title', searchKey: 'title', optionField: null },
                { index: 'dc.type', searchKey: 'type', optionField: 'medium_type' },
            ],
            aliases: {},
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage/cql/schema') return schema;
            if (endpoint === '/reports/usage-facets/shelf') {
                return { options: [{ key: 'bd-a', label: 'BD-A', copy_count: 2 }] };
            }
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
            search_fields_all: { title: ['Les aventures'] },
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        expect(wrapper.vm.cqlSchema.indexes).toEqual(schema.indexes);

        wrapper.vm.draftCqlText = cql;
        await wrapper.vm.applyCql();
        expect(post).toHaveBeenCalled();
        expect(wrapper.vm.cqlError).toBe(false);
        expect(wrapper.vm.draftCqlText).toBe(cql);
        await wrapper.vm.loadOptions('medium_type');
        expect(lastCallTo(get, '/reports/usage-facets/medium_type')?.[1].cql)
            .toContain('dc.title all "Les aventures"');
        await wrapper.vm.loadOptions('shelf');
        wrapper.vm.addFilterOption('shelf', { key: 'bd-a', label: 'BD-A' });
        await wrapper.vm.applyDraftFilters();
        await flushPromises();

        expect(wrapper.vm.draftCqlText).toContain('dc.title all "Les aventures"');
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf ==/ignorecase "BD-A"');
        expect(lastCallTo(get, '/reports/usage')?.[1].cql).toContain('dc.title all "Les aventures"');
        await wrapper.vm.loadOptions('medium_type', '', true);
        expect(lastCallTo(get, '/reports/usage-facets/medium_type')?.[1].cql)
            .toContain('dc.title all "Les aventures"');
        wrapper.unmount();
    });

    it('merges pending graphical filters when changed usage CQL is applied', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage/cql/schema') return {
                indexes: [{ index: 'dc.title', searchKey: 'title', optionField: null }],
                aliases: {},
            };
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/compile') {
                return { search_fields_all: { title: ['Les aventures'] } };
            }
            return response;
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        expect(wrapper.vm.cqlSchema.indexes).toEqual([
            { index: 'dc.title', searchKey: 'title', optionField: null },
        ]);

        wrapper.vm.addFilterOption('shelf', { key: 'bd-a', label: 'BD-A' });
        wrapper.vm.draftCqlText = 'dc.title = "Les aventures"';
        await wrapper.vm.applyDraftFilters();
        await flushPromises();

        expect(wrapper.vm.draftFilters.shelf).toEqual(['bd-a']);
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf ==/ignorecase "bd-a"');
        expect(wrapper.vm.draftCqlText).toContain('dc.title all "Les aventures"');
        expect(lastCallTo(get, '/reports/usage')[1].cql).toBe(wrapper.vm.draftCqlText);
        expect(post).toHaveBeenCalledWith(
            '/reports/usage/cql/compile',
            { cql: 'dc.title = "Les aventures"' },
            {},
            { skipGlobalLoading: true },
        );
        wrapper.unmount();
    });

    it('loads CQL value suggestions using the active report filters', async () => {
        const values = [{ key: 'Ponti, Claude', label: 'Ponti, Claude' }];
        const titleValues = [{
            key: "Harry Potter à l'école des sorciers",
            label: "Harry Potter à l'école des sorciers",
        }];
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            if (endpoint === '/reports/usage-facets/author') return { options: values };
            if (endpoint === '/catalog/cql/values') return { values: titleValues };
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        wrapper.vm.addFilterOption('medium_type', { key: 'Bande dessinée' });

        await expect(wrapper.vm.loadCqlValueOptions('author', 'ponti')).resolves.toEqual(values);
        const facetCall = get.mock.calls.find(([endpoint]) => endpoint === '/reports/usage-facets/author');
        expect(facetCall[1]).toMatchObject({
            search: 'ponti',
            cql: expect.stringContaining('dc.type'),
        });
        await expect(wrapper.vm.loadCqlValueOptions(
            'dc.title',
            'Harry',
            'dc.creator = "William Maury"',
        )).resolves.toEqual(titleValues);
        expect(lastCallTo(get, '/catalog/cql/values')?.[1]).toEqual({
            index: 'dc.title',
            search: 'Harry',
            cql: 'dc.creator = "William Maury"',
        });
        wrapper.unmount();
    });

    it('places display selectors with filter actions and persists/reset graphical panel visibility', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        expect(get.mock.calls.some(([path]) => path.startsWith('/reports/usage-facets/'))).toBe(false);
        await openFocusCollection(wrapper);

        const filterActions = wrapper.get('[data-testid="usage-filter-actions"]');
        const controls = wrapper.get('[data-testid="usage-display-controls"]');
        const selector = wrapper.get('[data-testid="usage-facet-panel-selector"]');
        expect(filterActions.get('[data-testid="usage-advanced-filters-toggle"]').attributes('aria-expanded')).toBe('true');
        expect(filterActions.get('[data-testid="usage-clear-filters"]').exists()).toBe(true);
        expect(controls.element.closest('.usage-filter-controls')).not.toBeNull();
        expect(controls.findAll('button')).toHaveLength(2);
        expect(selector.find('.bi-layout-three-columns').exists()).toBe(true);
        expect(controls.get('[data-testid="usage-column-selector"] .bi-sliders').exists()).toBe(true);
        for (const id of ['shelf', 'medium_type', 'collection', 'target_audience']) {
            expect(wrapper.find(`#usage-search-${id}`).exists()).toBe(false);
        }
        expect(wrapper.get('[data-testid="usage-facet-shelf"]').exists()).toBe(true);
        expect(wrapper.find('#usage-pub-min').exists()).toBe(false);
        expect(wrapper.find('#usage-pub-max').exists()).toBe(false);
        expect(wrapper.find('#usage-include-missing-publication').exists()).toBe(false);
        expect(wrapper.find('#usage-search-shelf').exists()).toBe(false);
        await selector.trigger('click');
        for (const id of ['shelf', 'medium_type', 'collection', 'target_audience', 'level', 'author', 'reader_age', 'language', 'condition', 'rotation', 'publication_year', 'acquisition_year']) {
            await wrapper.get(`[data-testid="usage-facet-panel-${id}"]`).setValue(false);
        }
        expect(JSON.parse(localStorage.getItem('bcd_usage_facet_panels'))).toMatchObject({
            shelf: false,
            medium_type: false,
            collection: false,
            target_audience: false,
            level: false,
            author: false,
            reader_age: false,
            language: false,
            condition: false,
            rotation: false,
            publication_year: false,
            acquisition_year: false,
        });
        expect(wrapper.get('[data-testid="usage-graphical-facets"]').text()).toContain('reports.usage.noGraphicalFacetsSelected');
        expect(wrapper.get('[data-testid="usage-facet-panel-selector"]').exists()).toBe(true);

        await wrapper.get('[data-testid="usage-facet-panels-reset"]').trigger('click');
        await flushPromises();
        expect(JSON.parse(localStorage.getItem('bcd_usage_facet_panels'))).toMatchObject({
            shelf: true,
            medium_type: true,
            collection: true,
            rotation: true,
            publication_year: false,
            acquisition_year: false,
            level: false,
            author: false,
            reader_age: true,
            language: false,
            condition: false,
        });
        expect(wrapper.get('[data-testid="usage-facet-medium_type"]').exists()).toBe(true);
        wrapper.unmount();
        localStorage.removeItem('bcd_usage_facet_panels');
    });

    it('renders graphical facets and applies chart filters through the shared usage request', async () => {
        localStorage.removeItem('bcd_usage_facet_panels');
        mockCqlCompiler({ search: 'adventure' });
        const chartResponse = {
            ...response,
            rotation_histogram: [
                { bin: 0, title_count: 2, overflow: false },
                { bin: 2, title_count: 3, overflow: false },
                { bin: 20, title_count: 1, overflow: true },
            ],
            metric_histograms: {
                rotation: {
                    min_value: 0, max_value: 20, value_count: 6, missing_count: 0,
                    bins: [
                        { start: 0, end: 0, count: 2 },
                        { start: 2, end: 2, count: 3 },
                        { start: 20, end: 20, count: 1 },
                    ],
                },
            },
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return chartResponse;
            if (endpoint === '/reports/usage-facets/medium_type') {
                return { options: [{ key: 'Livre', label: 'Livre', copy_count: 7 }] };
            }
            if (endpoint === '/reports/usage-facets/publication_year') {
                return { options: [{ key: '2020', label: '2020', copy_count: 3 }] };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);

        expect(wrapper.get('[data-testid="usage-graphical-facets"]').text()).toContain('reports.mostBorrowed.bySupport');
        expect(wrapper.get('[data-testid="usage-graphical-facets"]').classes()).not.toContain('card');
        expect(wrapper.get('[data-testid="usage-graphical-facets"]').text()).not.toContain('reports.usage.graphicalFacets');
        expect(wrapper.findAll('[data-testid="usage-apply-filters"]')).toHaveLength(1);
        await wrapper.get('[data-testid="usage-cql-query"]')
            .setValue('cql.serverChoice all "adventure"');
        await wrapper.get('[data-testid="usage-apply-cql"]').trigger('click');
        await flushPromises();
        const supportFacet = wrapper.get('[data-testid="usage-facet-medium_type"]');
        expect(supportFacet.text()).toContain('Livre');
        await supportFacet.get('button').trigger('click');
        expect(wrapper.findAll('[data-testid="usage-apply-filters"]')).toHaveLength(1);
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')?.[1]).toMatchObject({
            cql: expect.stringContaining('dc.type ==/ignorecase "Livre"'),
        });
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('cql.serverChoice all "adventure"');
        await wrapper.get('#usage-group').setValue('title');
        await flushPromises();
        await wrapper.get('[data-testid="usage-facet-panel-selector"]').trigger('click');
        await wrapper.get('[data-testid="usage-facet-panel-publication_year"]').setValue(true);
        await wrapper.get('[data-testid="usage-facet-panel-rotation"]').setValue(true);
        await flushPromises();
        expect(wrapper.get('[data-testid="usage-facet-publication_year"]').find('.range-slider-container').exists())
            .toBe(true);
        const rotationPanel = wrapper.get('[data-testid="usage-facet-rotation"]');
        expect(rotationPanel.text()).toContain('reports.tauxRotation.label');
        expect(rotationPanel.findAll('[title]').some(element => element.attributes('title') === '20: 1')).toBe(true);
        await rotationPanel.get('[data-testid="usage-metric-min"]').setValue('2');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('stats.rotation >= "2"');
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('cql.serverChoice all "adventure"');
        expect(get.mock.calls.some(([path]) => path === '/reports/usage-facets/rotation')).toBe(false);
        wrapper.unmount();
    });

    it('shows metric distributions and applies a metric range to the shared usage request', async () => {
        globalThis.__testRoute.query = { group_by: 'collection', report_period: 'all' };
        globalThis.__testTranslate = (key, params) => translate(enMessages, key, params);
        const metricResponse = {
            ...response,
            metric_histograms: {
                copy_count: {
                    min_value: 1, max_value: 4, value_count: 3, missing_count: 0,
                    bins: [
                        { start: 1, end: 2.5, count: 2 },
                        { start: 2.5, end: 4, count: 1 },
                    ],
                },
                holdings_share: {
                    min_value: 0.25, max_value: 0.75, value_count: 3, missing_count: 0,
                    bins: [
                        { start: 0.25, end: 0.5, count: 2 },
                        { start: 0.5, end: 0.75, count: 1 },
                    ],
                },
            },
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? metricResponse : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);

        const panel = wrapper.get('[data-testid="usage-metric-distribution"]');
        expect(panel.findAll('[title]').some(element => element.attributes('title') === '1–2.5: 2')).toBe(true);
        expect(panel.find('[data-testid="usage-metric-min"]').attributes('min')).toBe('1');
        expect(panel.find('[data-testid="usage-metric-max"]').attributes('max')).toBe('4');
        await panel.get('[data-testid="usage-metric-min"]').setValue('2');
        expect(wrapper.vm.draftAdvanced.copy_count_min).toBe('2');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('stats.copyCount >= "2"');
        const filteredPanel = wrapper.get('[data-testid="usage-metric-distribution"]');
        expect(filteredPanel.findAll('option').map(option => option.element.value)).toContain('holdings_share');
        await filteredPanel.get('[data-testid="usage-metric-selector"]').setValue('holdings_share');
        await flushPromises();
        expect(wrapper.vm.selectedMetricFacet).toBe('holdings_share');
        expect(filteredPanel.findAll('[title]').some(element => element.attributes('title') === '25–50%: 2')).toBe(true);
        expect(filteredPanel.find('[data-testid="usage-metric-min"]').attributes('min')).toBe('25');
        await filteredPanel.get('[data-testid="usage-metric-min"]').setValue('30');
        expect(wrapper.vm.draftAdvanced.holdings_share_min).toBe('0.3');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('stats.copyCount >= "2"');
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('stats.holdingsShare >= "0.3"');
        wrapper.unmount();
    });

    it('uses dynamically available estimated reader ages as report filters', async () => {
        globalThis.__testRoute.query = {};
        globalThis.__testTranslate = (key, params) => translate(enMessages, key, params);
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage-facets/reader_age') {
                return {
                    options: [
                        { key: '8', label: '8', copy_count: 3 },
                        { key: '23', label: '23', copy_count: 1 },
                    ],
                };
            }
            return { options: [] };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        await openFocusCollection(wrapper);

        const ageFacet = wrapper.get('[data-testid="usage-facet-reader-age"]');
        expect(ageFacet.text()).toContain('8 years');
        expect(ageFacet.text()).toContain('23 years');
        const ageOption = ageFacet.findAll('button').find(button => button.text().includes('23 years'));
        expect(ageOption).toBeDefined();
        await ageOption.trigger('click');
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();

        expect(lastCallTo(get, '/reports/usage')?.[1].cql).toContain('bcd.readerAge == "23"');
        const ageFacetCall = get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage-facets/reader_age').at(-1);
        expect(ageFacetCall[1].cql || '').not.toContain('bcd.readerAge');
        wrapper.unmount();
    });

    it('asks before refreshing a usage snapshot older than one month', async () => {
        const staleResponse = {
            ...response,
            snapshot: {
                ...response.snapshot,
                built_at: new Date(Date.now() - 31 * 24 * 60 * 60 * 1000).toISOString(),
            },
        };
        const freshResponse = {
            ...response,
            snapshot: { ...response.snapshot, built_at: new Date().toISOString() },
        };
        let refreshed = false;
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return refreshed ? freshResponse : staleResponse;
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async () => {
            refreshed = true;
            return freshResponse.snapshot;
        });
        const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(confirm).toHaveBeenCalledOnce();
        expect(confirm).toHaveBeenCalledWith('reports.usage.staleSnapshotPrompt');
        expect(post).toHaveBeenCalledWith('/reports/usage/refresh', {});
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(2);
        expect(wrapper.vm.report.snapshot.built_at).toBe(freshResponse.snapshot.built_at);
        wrapper.unmount();
    });

    it('offers an explicit refresh action when the first report request requires a snapshot', async () => {
        let refreshed = false;
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') {
                if (!refreshed) {
                    throw Object.assign(new Error('snapshot refresh required'), {
                        code: 'analytics_refresh_required', statusCode: 409,
                    });
                }
                return response;
            }
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async () => {
            refreshed = true;
            return response.snapshot;
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.vm.needsSnapshotRefresh).toBe(true);
        expect(wrapper.text()).toContain('reports.usage.snapshotRefreshRequired');
        expect(post).not.toHaveBeenCalled();
        await wrapper.get('[data-testid="usage-refresh-required"]').trigger('click');
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/reports/usage/refresh', {});
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(2);
        expect(wrapper.vm.error).toBe(false);
        expect(wrapper.vm.report.snapshot.built_at).toBe(response.snapshot.built_at);
        wrapper.unmount();
    });

    it('keeps the existing usage snapshot when the user declines the refresh prompt', async () => {
        const staleResponse = {
            ...response,
            snapshot: {
                ...response.snapshot,
                built_at: new Date(Date.now() - 31 * 24 * 60 * 60 * 1000).toISOString(),
            },
        };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? staleResponse : { options: [] });
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue(staleResponse.snapshot);
        const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(confirm).toHaveBeenCalledOnce();
        expect(post).not.toHaveBeenCalled();
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(1);
        expect(wrapper.vm.report.snapshot.built_at).toBe(staleResponse.snapshot.built_at);
        wrapper.unmount();
    });

    it('preserves the currently displayed report when refreshing the snapshot fails', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const post = vi.spyOn(apiClient, 'post').mockRejectedValue(Object.assign(
            new Error('refresh failed'), { statusCode: 503 },
        ));
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        const visibleSnapshot = wrapper.vm.report.snapshot.built_at;

        await wrapper.get('[data-testid="usage-refresh"]').trigger('click');
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/reports/usage/refresh', {});
        expect(wrapper.vm.refreshError).toBe(true);
        expect(wrapper.vm.report.snapshot.built_at).toBe(visibleSnapshot);
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(1);
        wrapper.unmount();
    });

    it('loads facets only on demand and manually refreshes the usage snapshot', async () => {
        const currentResponse = response;
        const freshResponse = { ...response, snapshot: { ...response.snapshot, built_at: '2026-11-12T09:01:00+01:00' } };
        let refreshed = false;
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return refreshed ? freshResponse : currentResponse;
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async () => {
            refreshed = true;
            return { ...freshResponse.snapshot };
        });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))).toHaveLength(0);
        expect(wrapper.find('[data-testid="usage-graphical-facets"]').exists()).toBe(false);
        await wrapper.get('[data-testid="usage-refresh"]').trigger('click');
        await flushPromises();

        expect(post).toHaveBeenCalledWith('/reports/usage/refresh', {});
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(2);
        expect(wrapper.vm.report.snapshot.built_at).toBe(freshResponse.snapshot.built_at);
        expect(get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))).toHaveLength(0);
        await openFocusCollection(wrapper);
        await enableFacetPanels(wrapper, 'publication_year');
        expect(get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))
            .map(([path]) => path)).toEqual(expect.arrayContaining([
            '/reports/usage-facets/medium_type', '/reports/usage-facets/publication_year',
        ]));
        const facetRequestCount = get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/')).length;
        await wrapper.get('[data-testid="usage-advanced-filters-toggle"]').trigger('click');
        await flushPromises();
        expect(wrapper.find('[data-testid="usage-graphical-facets"]').exists()).toBe(false);
        await openFocusCollection(wrapper);
        expect(get.mock.calls.filter(([path]) => path.startsWith('/reports/usage-facets/'))).toHaveLength(facetRequestCount * 2);
        wrapper.unmount();
    });

    it('prints the full filtered result in a dedicated document without replacing the visible page', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const printWindow = createPrintWindow();
        vi.spyOn(window, 'open').mockReturnValue(printWindow);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.find('[data-testid="usage-print-page"]').exists()).toBe(false);
        expect(wrapper.get('[data-testid="usage-print-all"]').text()).toContain('reports.usage.printShort');
        expect(wrapper.get('[data-testid="usage-print-all"]').attributes('aria-label')).toContain('reports.printAllSelection');
        await wrapper.get('[data-testid="usage-print-all"]').trigger('click');
        await flushPromises();
        expect(printWindow.print).toHaveBeenCalledTimes(1);
        const printedText = printWindow.document.body.textContent;
        expect(printedText).toContain('Les aventures');
        for (const messages of [enMessages, frMessages]) {
            expect(printedText).not.toContain(messages.reports.usage.exclusionLabel);
            expect(printedText).not.toContain(messages.reports.usage.exclusionSummary.split('{')[0]);
            expect(printedText).not.toContain(messages.reports.usage.coverageLabel);
            expect(printedText).not.toContain(messages.reports.usage.referenceTotals);
            expect(printedText).not.toContain(messages.reports.usage.snapshotBuiltAt);
            expect(printedText).not.toContain(messages.reports.usage.notes);
        }
        expect(wrapper.vm.rows).toHaveLength(1);
        expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({ offset: 0, limit: 100 }), expect.anything());
        wrapper.unmount();
    });

    it('prints all rows beyond three pages after confirming a large selection', async () => {
        const total = 503;
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint, params = {}) => {
            if (endpoint !== '/reports/usage') return { options: [] };
            if (params.limit !== 100) return { ...response, pagination: { ...response.pagination, total } };
            const count = Math.min(100, total - params.offset);
            return {
                groups: Array.from({ length: count }, (_, index) => ({
                    ...response.groups[0],
                    key: String(params.offset + index),
                    rank: params.offset + index + 1,
                    label: params.offset + index === total - 1 ? 'Last row' : `Row ${params.offset + index + 1}`,
                })),
                pagination: { total },
            };
        });
        const printWindow = createPrintWindow();
        vi.spyOn(window, 'open').mockReturnValue(printWindow);
        const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        await wrapper.vm.printAll();
        await flushPromises();

        expect(printWindow.print).toHaveBeenCalledTimes(1);
        expect(confirm).not.toHaveBeenCalled();
        expect(printWindow.document.querySelectorAll('tbody tr')).toHaveLength(total);
        expect([...printWindow.document.querySelectorAll('tbody tr')]
            .filter(row => row.textContent.includes('Last row'))).toHaveLength(1);
        expect(get.mock.calls.filter(([endpoint, params]) => endpoint === '/reports/usage' && params.limit === 100)
            .map(([, params]) => params.offset)).toEqual([0, 100, 200, 300, 400, 500]);
        wrapper.unmount();
    });

    it('cancels an all-results print if the collection scope changes while fetching', async () => {
        let resolvePage;
        const pendingPage = new Promise(resolve => { resolvePage = resolve; });
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint, params = {}) => {
            if (endpoint === '/reports/usage' && params.limit === 100) return pendingPage;
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const printWindow = createPrintWindow();
        vi.spyOn(window, 'open').mockReturnValue(printWindow);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        const printButton = wrapper.get('[data-testid="usage-print-all"]');
        await printButton.trigger('click');
        await wrapper.find('#usage-period').setValue('calendar_year_to_date');
        await flushPromises();
        resolvePage({ groups: [response.groups[0]] });
        await flushPromises();

        expect(printWindow.print).not.toHaveBeenCalled();
        expect(printWindow.close).toHaveBeenCalled();
        expect(wrapper.vm.printLoading).toBe(false);
        expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({ report_period: 'calendar_year_to_date' }), expect.anything());
        wrapper.unmount();
    });

    it('requests a server-generated complete CSV using the active filters', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint, params = {}) => {
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        await wrapper.vm.exportCsv();

        expect(downloadPost).toHaveBeenCalledWith('/reports/usage/export', expect.objectContaining({
            group_by: 'title',
            report_period: 'school_year_to_date',
            metadata: expect.arrayContaining([expect.arrayContaining(['reports.usage.periodLabel'])]),
            headers: ['dc.title', 'title_count', 'stats.copyCount', 'stats.loanCount', 'stats.rotation'],
        }), 'collection-usage.csv');
        expect(downloadPost.mock.calls[0][1]).not.toHaveProperty('limit');
        expect(downloadPost.mock.calls[0][1]).not.toHaveProperty('offset');
        expect(get.mock.calls.filter(([endpoint]) => endpoint === '/reports/usage')).toHaveLength(1);
        wrapper.unmount();
    });

    it('uses the barcode CQL key for item-group CSV headers', async () => {
        globalThis.__testRoute.query = { group_by: 'item' };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint =>
            endpoint === '/reports/usage' ? response : { options: [] });
        const downloadPost = vi.spyOn(apiClient, 'downloadPost').mockResolvedValue();
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        await wrapper.vm.exportCsv();

        expect(downloadPost.mock.calls[0][1].headers[0]).toBe('bcd.barcode');
        wrapper.unmount();
    });

    it('logs structured export validation errors without echoing rejected input values', async () => {
        globalThis.__testRoute.query = {};
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? response : { options: [] });
        const rejectedInput = 'private filter value';
        vi.spyOn(apiClient, 'downloadPost').mockRejectedValue(Object.assign(new Error('Validation error'), {
            statusCode: 422,
            code: 'validation_error',
            details: [{
                loc: ['body', 'metadata', 6, 1],
                type: 'missing',
                msg: 'Field required',
                input: rejectedInput,
            }],
        }));
        const log = vi.spyOn(console, 'error').mockImplementation(() => {});
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        await wrapper.vm.exportCsv();

        expect(log).toHaveBeenCalledWith('usage report export error', {
            statusCode: 422,
            code: 'validation_error',
            message: 'Validation error',
            validationErrors: [{
                loc: ['body', 'metadata', 6, 1],
                type: 'missing',
                msg: 'Field required',
            }],
        });
        expect(JSON.stringify(log.mock.calls)).not.toContain(rejectedInput);
        wrapper.unmount();
    });

    it('does not request a custom period until both inclusive dates are selected', async () => {
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => endpoint === '/reports/usage' ? response : { options: [] });
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        const initialCalls = get.mock.calls.filter(([path]) => path === '/reports/usage').length;

        await wrapper.find('#usage-period').setValue('custom');
        await flushPromises();
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(initialCalls);

        await wrapper.find('#usage-start').setValue('2026-01-01');
        await wrapper.find('#usage-end').setValue('2026-01-31');
        await flushPromises();
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(initialCalls);
        await openFocusCollection(wrapper);
        await wrapper.get('[data-testid="usage-apply-filters"]').trigger('click');
        await flushPromises();
        expect(lastCallTo(get, '/reports/usage')).toEqual(['/reports/usage', expect.objectContaining({
            report_period: 'custom', start_date: '2026-01-01', end_date: '2026-01-31'
        }), expect.anything()]);
        wrapper.unmount();
    });

    it('restores copied CQL links and keeps browser-back state in sync', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(response);
        const previousUseRoute = globalThis.VueRouter.useRoute;
        const route = globalThis.Vue.reactive({
            path: '/reports/usage',
            query: {
                group_by: 'author',
                report_period: 'calendar_year_to_date',
                sort_by: 'loans',
                direction: 'asc',
                page: '2',
                page_size: '25',
                cql: '(bcd.shelf == "bd-a" OR bcd.shelf == "bd-b")',
            },
        });
        globalThis.VueRouter.useRoute = () => route;
        globalThis.__testRouter.push = location => {
            route.query = location.query;
            return Promise.resolve();
        };
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/compile'
                ? { shelf: ['bd-a', 'bd-b'] }
                : response
        ));
        try {
            const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
            await flushPromises();

            expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({
                group_by: 'author', report_period: 'calendar_year_to_date', sort_by: 'loans', direction: 'asc',
                limit: 25, offset: 25,
                cql: '(bcd.shelf == "bd-a" OR bcd.shelf == "bd-b")',
            }), expect.anything());
            expect(post).toHaveBeenCalledWith(
                '/reports/usage/cql/compile',
                { cql: '(bcd.shelf == "bd-a" OR bcd.shelf == "bd-b")' },
                {},
                { skipGlobalLoading: true },
            );

            route.query = { group_by: 'shelf', report_period: 'last_365_days', sort_by: 'rotation', direction: 'desc' };
            await flushPromises();
            expect(wrapper.vm.groupBy).toBe('shelf');
            expect(wrapper.vm.page).toBe(0);
            expect(lastCallTo(get, '/reports/usage')).toEqual(['/reports/usage', expect.objectContaining({
                group_by: 'shelf', report_period: 'last_365_days', offset: 0,
            }), expect.anything()]);

            wrapper.unmount();
        } finally {
            globalThis.VueRouter.useRoute = previousUseRoute;
        }
    });

    it('keeps filter edits as a draft until apply and resets to page one when cleared', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(response);
        const push = vi.spyOn(globalThis.__testRouter, 'push');
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();
        const initialCalls = get.mock.calls.filter(([path]) => path === '/reports/usage').length;

        wrapper.vm.addFilterOption('shelf', { key: 'bd-a', label: 'BD-A' });
        wrapper.vm.draftAdvanced.language = 'fr';
        await flushPromises();
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(initialCalls);
        expect(wrapper.vm.activeFilterChips).toHaveLength(0);

        wrapper.vm.cancelDraftFilters();
        await flushPromises();
        expect(wrapper.vm.hasDraftChanges).toBe(false);
        expect(wrapper.vm.draftFilters.shelf).toEqual([]);
        expect(wrapper.vm.draftAdvanced.language).toBe('');
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(initialCalls);

        wrapper.vm.addFilterOption('shelf', { key: 'bd-a', label: 'BD-A' });
        wrapper.vm.draftAdvanced.language = 'fr';
        wrapper.vm.applyDraftFilters();
        await flushPromises();
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(initialCalls + 1);
        expect(lastCallTo(get, '/reports/usage')[1]).toMatchObject({ offset: 0 });
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('bcd.shelf ==/ignorecase "bd-a"');
        expect(lastCallTo(get, '/reports/usage')[1].cql).toContain('dc.language ==/ignorecase "fr"');

        wrapper.vm.page = 2;
        await flushPromises();
        const pageTwoCalls = get.mock.calls.filter(([path]) => path === '/reports/usage').length;
        wrapper.vm.removeFilter('shelf', 'bd-a');
        await flushPromises();
        expect(wrapper.vm.page).toBe(0);
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(pageTwoCalls + 1);
        expect(lastCallTo(get, '/reports/usage')[1].cql).not.toContain('bcd.shelf');
        expect(push).toHaveBeenLastCalledWith(expect.objectContaining({
            query: expect.not.objectContaining({ shelf: expect.anything(), page: expect.anything() }),
        }));
        wrapper.unmount();
    });

    it('restores facet labels as keys and rebuilds without duplicate exact constraints', async () => {
        globalThis.__testRoute.query = { cql: 'bcd.shelf ==/ignorecase "BD-A"' };
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            if (endpoint === '/reports/usage') return response;
            if (endpoint === '/reports/usage-facets/shelf') {
                return { options: [{ key: 'bd-a', label: 'BD-A' }, { key: 'bd-b', label: 'BD-B' }] };
            }
            return { options: [] };
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/compile') {
                return { shelf: ['BD-A'] };
            }
            if (endpoint === '/reports/usage/query') return response;
            if (endpoint.startsWith('/reports/usage-facets/')) return { options: [] };
            throw new Error(`Unexpected Usage POST ${endpoint}`);
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        await openFocusCollection(wrapper);

        expect(wrapper.vm.draftFilters.shelf).toEqual(['bd-a']);
        wrapper.vm.addFilterOption('shelf', { key: 'bd-b', label: 'BD-B' });
        wrapper.vm.applyDraftFilters();
        await flushPromises();

        expect(wrapper.vm.draftCqlText.match(/bcd\.shelf/g)).toHaveLength(2);
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf ==/ignorecase "BD-A"');
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf ==/ignorecase "BD-B"');
        wrapper.vm.removeFilter('shelf', 'bd-a');
        await flushPromises();
        expect(wrapper.vm.draftCqlText).not.toContain('bcd.shelf ==/ignorecase "BD-A"');
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf ==/ignorecase "BD-B"');
        expect(get).toHaveBeenCalled();
        expect(post).toHaveBeenCalled();
        wrapper.unmount();
    });

    it('preserves typed case-sensitive facet CQL separately from graphical facets', async () => {
        globalThis.__testRoute.query = { cql: 'bcd.shelf == "BD-A"' };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/schema') return { indexes: [], aliases: {} };
            if (endpoint === '/reports/usage') return response;
            return { options: [] };
        });
        vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/compile') {
                return { shelf: ['BD-A'], search_fields_exact: { shelf: ['BD-A'] } };
            }
            return response;
        });

        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        expect(wrapper.vm.draftFilters.shelf).toEqual([]);
        expect(wrapper.vm.draftCqlText).toContain('bcd.shelf == "BD-A"');
        expect(wrapper.vm.draftCqlText).not.toContain('/ignorecase');
        wrapper.unmount();
    });

    it('preserves repeated CQL field conditions when restoring and rebuilding from the URL', async () => {
        const cql = 'sujet = chat AND sujet = chien';
        globalThis.__testRoute.query = { cql };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/schema'
                ? {
                    indexes: [{ index: 'dc.subject', searchKey: 'subject' }],
                    aliases: {},
                }
                : response
        ));
        vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/compile'
                ? {
                    search_field_conditions: [
                        { field: 'subject', relation: '=', values: ['chat'] },
                        { field: 'subject', relation: '=', values: ['chien'] },
                    ],
                }
                : response
        ));
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        expect(wrapper.vm.draftCqlText).toBe(cql);
        wrapper.vm.changeColumnSort('label');

        expect(wrapper.vm.draftCqlText).toContain('dc.subject = "chat"');
        expect(wrapper.vm.draftCqlText).toContain('dc.subject = "chien"');
        wrapper.unmount();
    });

    it('ignores removed legacy Usage filter URL parameters', async () => {
        globalThis.__testRoute.query = { shelf: 'BD-A' };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/schema'
                ? { indexes: [], aliases: {} }
                : response
        ));
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue(response);
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();

        expect(post.mock.calls.some(([endpoint]) => endpoint === '/reports/usage/cql/compile')).toBe(false);
        expect(wrapper.vm.draftCqlText).toBe('');
        wrapper.unmount();
    });

    it('clears every CQL constraint when browser navigation removes the CQL URL parameter', async () => {
        const previousUseRoute = globalThis.VueRouter.useRoute;
        const route = globalThis.Vue.reactive({
            path: '/reports/usage',
            query: { cql: 'dc.creator exact "Ponti"' },
        });
        globalThis.VueRouter.useRoute = () => route;
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/schema'
                ? { indexes: [], aliases: {} }
                : response
        ));
        vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/compile') {
                return {
                    search_any_groups: [{ relation: '=', values: ['needle'] }],
                    search_fields_exact: { creator: ['Ponti'] },
                    publication_year_not_equal: [2020],
                };
            }
            return response;
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        try {
            await flushPromises();
            expect(wrapper.vm.draftCqlText).toContain('Ponti');

            route.query = {};
            await flushPromises();
            wrapper.vm.changeColumnSort('label');

            expect(wrapper.vm.draftCqlText).not.toContain('Ponti');
            expect(wrapper.vm.draftCqlText).not.toContain('needle');
            expect(wrapper.vm.draftCqlText).not.toContain('2020');
        } finally {
            wrapper.unmount();
            globalThis.VueRouter.useRoute = previousUseRoute;
        }
    });

    it('clears transfer selection when a CQL text-field constraint changes', async () => {
        globalThis.__testRoute.query = { group_by: 'item', cql: 'dc.publisher == "A"' };
        const row = { key: 'I-42', item_id: 'I-42', title_id: 42, label: 'Book' };
        const reportResponse = { ...response, groups: [row] };
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/schema') {
                return {
                    indexes: [{ index: 'dc.publisher', searchKey: 'publisher' }],
                    aliases: {},
                };
            }
            if (endpoint === '/reports/usage') return reportResponse;
            return { options: [] };
        });
        vi.spyOn(apiClient, 'post').mockImplementation(async (endpoint, params) => {
            if (endpoint === '/reports/usage/cql/compile') {
                const value = params.cql.includes('"B"') ? 'B' : 'A';
                return { search_fields_exact: { publisher: [value] } };
            }
            if (endpoint === '/reports/usage/query') return reportResponse;
            return { options: [] };
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        wrapper.vm.toggleUsageRow(row, true);
        expect(wrapper.vm.selectedUsageRowCount).toBe(1);

        await wrapper.vm.applyCql('dc.publisher == "B"');
        await flushPromises();

        expect(wrapper.vm.selectedUsageRowCount).toBe(0);
        wrapper.unmount();
    });

    it('drops not-equal metrics that become unsupported after grouping or comparison changes', async () => {
        vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/schema'
                ? { indexes: [], aliases: {} }
                : response
        ));
        vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => {
            if (endpoint === '/reports/usage/cql/compile') {
                return {
                    metric_not_equal: {
                        rotation: [2],
                        copy_count: [1],
                        loan_count_730d: [1],
                        loan_count_all: [2],
                        rotation_730d: [3],
                    },
                };
            }
            return response;
        });
        const wrapper = mount(UsageReport, {
            global: { stubs: { ReportHeader: ReportHeaderActionsStub } },
        });
        await flushPromises();
        await wrapper.vm.applyCql(
            'stats.rotation <> 2 AND stats.copyCount <> 1 '
            + 'AND stats.loanCount730d <> 1 AND stats.loanCountAll <> 2 '
            + 'AND stats.rotation730d <> 3',
        );
        wrapper.vm.groupBy = 'shelf';
        wrapper.vm.changeGroupBy();
        expect(wrapper.vm.draftCqlText).not.toMatch(/stats\.rotation\s*<>/);
        expect(wrapper.vm.draftCqlText).toContain('stats.copyCount');
        expect(wrapper.vm.draftCqlText).toContain('stats.loanCount730d');
        expect(wrapper.vm.draftCqlText).toContain('stats.loanCountAll');
        expect(wrapper.vm.draftCqlText).toContain('stats.rotation730d');

        wrapper.vm.comparisonMode = 'same_period_last_year';
        wrapper.vm.changeComparison();
        for (const index of [
            'stats.copyCount',
            'stats.loanCount730d',
            'stats.loanCountAll',
            'stats.rotation730d',
        ]) {
            expect(wrapper.vm.draftCqlText).not.toContain(index);
        }
        wrapper.unmount();
    });

    it('rejects invalid date ranges from copied links without issuing a report request', async () => {
        globalThis.__testRoute.query = {
            report_period: 'custom',
            start_date: '2026-02-31',
            end_date: '2026-01-01',
        };
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(response);
        const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
        await flushPromises();

        expect(wrapper.vm.dateError).toBe(true);
        expect(wrapper.text()).toContain('reports.usage.invalidDateRange');
        expect(get.mock.calls.filter(([path]) => path === '/reports/usage')).toHaveLength(0);
        wrapper.unmount();
    });

    it('loads copied CQL ranking intervals through the shared report-period contract', async () => {
        const previousUseRoute = globalThis.VueRouter.useRoute;
        const route = globalThis.Vue.reactive({
            path: '/reports/usage',
            query: {
                report_period: 'last_30_days',
                cql: 'dc.type == "Bande dessinée" AND stats.loanCount >= "1"',
            },
        });
        globalThis.VueRouter.useRoute = () => route;
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue(response);
        vi.spyOn(apiClient, 'post').mockImplementation(async endpoint => (
            endpoint === '/reports/usage/cql/compile'
                ? { medium_type: ['Bande dessinée'], loan_count_min: 1 }
                : response
        ));
        try {
            const wrapper = mount(UsageReport, { global: { stubs: { ReportHeader: ReportHeaderActionsStub } } });
            await flushPromises();

            expect(wrapper.vm.period).toBe('last_30_days');
            expect(get).toHaveBeenCalledWith('/reports/usage', expect.objectContaining({
                report_period: 'last_30_days',
                cql: 'dc.type == "Bande dessinée" AND stats.loanCount >= "1"',
            }), expect.anything());
            expect(get.mock.calls.some(([path]) => path.startsWith('/reports/usage-facets/'))).toBe(false);
            await openFocusCollection(wrapper);
            expect(get).toHaveBeenCalledWith('/reports/usage-facets/medium_type', expect.objectContaining({
                report_period: 'last_30_days',
                group_by: 'title',
                cql: 'stats.loanCount >= "1" sortBy stats.loanCount/sort.descending',
            }), expect.anything());
            wrapper.unmount();
        } finally {
            globalThis.VueRouter.useRoute = previousUseRoute;
        }
    });
});
