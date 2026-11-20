import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import { apiClient } from '../../../src/bcd_web_vue/js/api/client.js';
import { useReport } from '../../../src/bcd_web_vue/js/composables/useReport.js';

afterEach(() => {
    vi.restoreAllMocks();
});

const createPrintWindow = () => ({
    document: document.implementation.createHTMLDocument(''),
    close: vi.fn(),
    focus: vi.fn(),
    print: vi.fn(),
    addEventListener: vi.fn(),
});

describe('useReport', () => {
    it('loads one server page and requests the selected page and page size', async () => {
        const allItems = Array.from({ length: 501 }, (_, index) => ({ id: index + 1 }));
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (_endpoint, params) => ({
            items: allItems.slice(params.offset, params.offset + params.limit),
            total_active_loans: allItems.length,
            limit: params.limit,
            offset: params.offset,
        }));

        const report = useReport('active-loans');
        await report.loadReport();

        expect(get).toHaveBeenCalledTimes(1);
        expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
            limit: 10, offset: 0,
        }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
        expect(report.data.value).toHaveLength(10);
        expect(report.totalItems.value).toBe(501);
        expect(report.pageSize.value).toBe(10);
        expect(report.paginatedData.value).toHaveLength(10);
        await report.goToPage(2);
        expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
            limit: 10, offset: 10,
        }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
        expect(report.data.value[0].id).toBe(11);
        expect(report.paginatedData.value).toHaveLength(10);
        await report.setPageSize(25);
        expect(report.currentPage.value).toBe(1);
        expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
            limit: 25, offset: 0,
        }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
        expect(report.data.value).toHaveLength(25);
        expect(report.loading.value).toBe(false);
    });

    it('applies a selected class and omits the class parameter again for all classes', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue({
            items: [],
            total_active_loans: 0,
            limit: 500,
            offset: 0
        });
        const report = useReport('active-loans');

        report.classFilter.value = 'CM2';
        await report.loadReport();
        expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
            limit: 10,
            class_name: 'CM2',
            offset: 0
        }, expect.objectContaining({ signal: expect.any(AbortSignal) }));

        report.classFilter.value = '';
        await report.loadReport();
        expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
            limit: 10,
            offset: 0
        }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    });

    it('restores copied class and pagination state and follows browser back', async () => {
        const items = Array.from({ length: 30 }, (_, index) => ({ id: index + 1 }));
        const get = vi.spyOn(apiClient, 'get').mockImplementation(async (_endpoint, params) => ({
            items: items.slice(params.offset, params.offset + params.limit),
            total_active_loans: items.length,
            limit: params.limit,
            offset: params.offset,
        }));
        const previousUseRoute = globalThis.VueRouter.useRoute;
        const route = globalThis.Vue.reactive({
            path: '/reports/active-loans',
            query: { class_name: 'CM2', page: '2', page_size: '25', group_by: 'title' },
        });
        globalThis.VueRouter.useRoute = () => route;
        globalThis.__testRouter.push = location => {
            route.query = location.query;
            return Promise.resolve();
        };
        const Host = {
            setup: () => useReport('active-loans', { syncUrl: true }),
            template: '<div />',
        };
        try {
            const wrapper = mount(Host);
            await wrapper.vm.loadReport(false);
            await flushPromises();
            expect(wrapper.vm.classFilter).toBe('CM2');
            expect(wrapper.vm.currentPage).toBe(2);
            expect(wrapper.vm.paginatedData).toHaveLength(5);
            expect(get).toHaveBeenCalledWith('/reports/active-loans', {
                limit: 25, class_name: 'CM2', offset: 25,
            }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
            expect(route.query).not.toHaveProperty('group_by');

            route.query = { class_name: 'CP', page: '2', page_size: '10' };
            await flushPromises();
            expect(wrapper.vm.classFilter).toBe('CP');
            expect(wrapper.vm.currentPage).toBe(2);
            expect(get).toHaveBeenLastCalledWith('/reports/active-loans', {
                limit: 10, class_name: 'CP', offset: 10,
            }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
            wrapper.unmount();
        } finally {
            globalThis.VueRouter.useRoute = previousUseRoute;
        }
    });

    it('shows retryable errors without retaining stale rows', async () => {
        const get = vi.spyOn(apiClient, 'get')
            .mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValue({
                items: [{ id: 2 }],
                total_active_loans: 1,
                limit: 10,
                offset: 0,
            });
        vi.spyOn(console, 'error').mockImplementation(() => {});
        const report = useReport('active-loans');

        await report.loadReport();
        expect(report.error.value).toBe(true);
        expect(report.data.value).toEqual([]);

        await report.retryReport();
        expect(report.error.value).toBe(false);
        expect(report.data.value).toEqual([{ id: 2 }]);
        expect(get).toHaveBeenCalledTimes(2);
    });

    it('aborts replaced requests and ignores responses that arrive out of order', async () => {
        const requests = [];
        vi.spyOn(apiClient, 'get').mockImplementation((_endpoint, params, { signal }) => new Promise(resolve => {
            requests.push({ params, resolve, signal });
        }));
        const report = useReport('active-loans');

        const staleRequest = report.loadReport();
        const staleSignal = requests[0].signal;
        report.classFilter.value = 'CP';
        const currentRequest = report.loadReport(false);
        expect(staleSignal.aborted).toBe(true);

        requests[1].resolve({
            items: [{ id: 2 }],
            total_active_loans: 1,
            limit: 10,
            offset: 0,
        });
        await currentRequest;
        requests[0].resolve({
            items: [{ id: 1 }],
            total_active_loans: 1,
            limit: 10,
            offset: 0,
        });
        await staleRequest;

        expect(report.data.value).toEqual([{ id: 2 }]);
        expect(report.error.value).toBe(false);
        expect(report.loading.value).toBe(false);
    });

    it('aborts its active request when its owner unmounts', () => {
        let signal;
        vi.spyOn(apiClient, 'get').mockImplementation((_endpoint, _params, options) => {
            signal = options.signal;
            return new Promise(() => {});
        });
        const Host = {
            setup() {
                const report = useReport('active-loans');
                void report.loadReport();
                return {};
            },
            template: '<div />',
        };
        const wrapper = mount(Host);

        wrapper.unmount();
        expect(signal.aborted).toBe(true);
    });
});

it('prints all filtered operational rows in stable class groups over three API pages', async () => {
    const total = 1001;
    const get = vi.spyOn(apiClient, 'get').mockImplementation(async (_endpoint, params) => ({
        items: Array.from(
            { length: Math.min(params.limit, total - params.offset) },
            (_, index) => {
                const rank = params.offset + index + 1;
                return {
                    borrower_name: `Borrower ${rank}`,
                    class_name: 'CM2',
                    title: rank === total ? 'Last loan' : `Loan ${rank}`,
                };
            },
        ),
        total_active_loans: total,
        limit: params.limit,
        offset: params.offset,
    }));
    const printWindow = createPrintWindow();
    vi.spyOn(window, 'open').mockReturnValue(printWindow);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const Host = {
        setup: () => useReport('active-loans'),
        template: '<div />',
    };
    const wrapper = mount(Host);
    await wrapper.vm.loadReport();
    wrapper.vm.classFilter = 'CM2';
    await wrapper.vm.loadReport();

    await wrapper.vm.printAllReport({
        title: 'Active loans',
        headers: ['Title'],
        metadata: [['Class', 'CM2']],
        warningText: 'Large print',
        groupLabel: item => item.class_name,
        rowValues: item => [item.title],
    });

    expect(printWindow.print).toHaveBeenCalledTimes(1);
    expect(printWindow.document.querySelectorAll('tbody tr')).toHaveLength(total + 1);
    expect([...printWindow.document.querySelectorAll('tbody tr')]
        .filter(row => row.textContent.includes('Last loan'))).toHaveLength(1);
    expect(get.mock.calls.filter(([, params]) => params.limit === 500)
        .map(([, params]) => [params.offset, params.class_name]))
        .toEqual([[0, 'CM2'], [500, 'CM2'], [1000, 'CM2']]);
    wrapper.unmount();
});
