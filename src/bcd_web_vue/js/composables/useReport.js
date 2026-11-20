// @ts-check
/**
 * Reusable Report Composable
 * Handles data fetching and class filtering for the loan reports.
 */

const { ref, computed, watch, onBeforeUnmount, getCurrentInstance } = Vue;
import { apiClient } from '../api/client.js';
import { normalizeCollection } from '../models/pagination.js';
import { usePagination } from './usePagination.js';
import { printPaginatedSelection } from '../utils/printSelection.js';

/** @type {Record<string, (response: any) => import('../models/pagination.js').PaginatedResponse<any>>} */
const REPORT_ADAPTERS = {
    'active-loans': response => normalizeCollection(response, {
        fallbackItemsKey: 'items',
        fallbackTotalKey: 'total_active_loans',
        defaultPageSize: 10,
    }),
    overdue: response => normalizeCollection(response, {
        fallbackItemsKey: 'items',
        fallbackTotalKey: 'total_overdue',
        defaultPageSize: 10,
    }),
    holds: response => normalizeCollection(response, {
        fallbackItemsKey: 'items',
        fallbackTotalKey: 'total_holds',
        defaultPageSize: 10,
    }),
};

/**
 * @param {string} reportType - API report endpoint segment (e.g. 'active-loans')
 * @param {{ syncUrl?: boolean }} [options]
 */
export function useReport(reportType, options = {}) {
    /** @type {import('vue').Ref<any[]>} */
    const data = ref([]);
    const loading = ref(false);
    const printAllLoading = ref(false);
    const printAllError = ref(false);
    const classFilter = ref('');
    const {
        currentPage,
        pageSize,
        totalItems,
        totalPages,
        offset,
        setTotalItems,
        goToPage,
        setPageSize
    } = usePagination({ pageSize: 10 });
    const paginatedData = computed(() => data.value);
    let latestRequestId = 0;
    /** @type {AbortController|null} */
    let activeController = null;
    /** @type {AbortController|null} */
    let printController = null;
    let writeUrlState = () => {};
    if (options.syncUrl) {
        const route = VueRouter.useRoute();
        const router = VueRouter.useRouter();
        /** @type {string|null} */
        let lastWrittenQuery = null;
        /** @param {import('vue-router').LocationQuery|import('vue-router').LocationQueryRaw|undefined} query */
        const queryString = query => JSON.stringify(Object.fromEntries(
            Object.keys(query || {}).sort().map(key => [key, (query || {})[key]])
        ));
        const readUrlState = () => {
            const query = route.query || {};
            const className = Array.isArray(query.class_name) ? query.class_name[0] : query.class_name;
            classFilter.value = typeof className === 'string' ? className : '';
            const requestedPage = Number(Array.isArray(query.page) ? query.page[0] : query.page);
            currentPage.value = Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
            const requestedPageSize = Number(Array.isArray(query.page_size) ? query.page_size[0] : query.page_size);
            if ([10, 25, 50, 100].includes(requestedPageSize)) setPageSize(requestedPageSize);
            currentPage.value = Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
        };
        writeUrlState = () => {
            /** @type {import('vue-router').LocationQueryRaw} */
            const query = {};
            if (classFilter.value) query.class_name = classFilter.value;
            if (currentPage.value > 1) query.page = String(currentPage.value);
            if (pageSize.value !== 10) query.page_size = String(pageSize.value);
            const serialized = queryString(query);
            if (serialized === lastWrittenQuery || serialized === queryString(route.query)) return;
            lastWrittenQuery = serialized;
            void router.push({ path: route.path || `/reports/${reportType}`, query });
        };
        readUrlState();
        watch(() => route.query, () => {
            const serialized = queryString(route.query);
            if (serialized === lastWrittenQuery) {
                lastWrittenQuery = null;
                return;
            }
            const previousState = [classFilter.value, currentPage.value, pageSize.value];
            readUrlState();
            if (
                classFilter.value !== previousState[0]
                || currentPage.value !== previousState[1]
                || pageSize.value !== previousState[2]
            ) {
                void loadReport(false);
            }
            writeUrlState();
        }, { deep: true });
        watch([classFilter, currentPage, pageSize], writeUrlState);
    }

    const loadReport = async (resetPage = true) => {
        const requestId = ++latestRequestId;
        activeController?.abort();
        const controller = new AbortController();
        activeController = controller;
        if (resetPage) currentPage.value = 1;
        writeUrlState();
        loading.value = true;
        error.value = false;
        data.value = [];
        try {
            const params = {
                limit: pageSize.value,
                offset: offset.value,
                ...(classFilter.value ? { class_name: classFilter.value } : {})
            };
            const adaptResponse = REPORT_ADAPTERS[reportType];
            if (!adaptResponse) throw new RangeError(`Unsupported report type: ${reportType}`);
            const response = await apiClient.get(`/reports/${reportType}`, params, { signal: controller.signal });
            const normalized = adaptResponse(response);
            if (requestId === latestRequestId) {
                data.value = normalized.items;
                setTotalItems(normalized.pagination.total_items);
            }
        } catch (caughtError) {
            const isAbortError = typeof caughtError === 'object'
                && caughtError !== null
                && 'name' in caughtError
                && caughtError.name === 'AbortError';
            if (requestId === latestRequestId && !isAbortError) {
                console.error(`Error loading ${reportType} report:`, caughtError);
                error.value = true;
                data.value = [];
                setTotalItems(0);
            }
        } finally {
            if (requestId === latestRequestId) {
                loading.value = false;
                if (activeController === controller) activeController = null;
            }
        }
    };

    const error = ref(false);
    /** @param {number} page */
    const changePage = page => {
        const previousPage = currentPage.value;
        goToPage(page);
        return currentPage.value === previousPage ? Promise.resolve() : loadReport(false);
    };
    /** @param {number} size */
    const changePageSize = size => {
        if (pageSize.value === size) return Promise.resolve();
        setPageSize(size);
        return loadReport(false);
    };
    const cancelPrintAll = () => printController?.abort();
    /**
     * @param {{
     *   title: string,
     *   headers: string[],
     *   metadata: Array<[string, string]>,
     *   rowValues: (item: Record<string, unknown>) => unknown[],
     *   groupLabel?: (item: Record<string, unknown>) => string,
     *   warningText: string
     * }} options
     */
    const printAllReport = async ({ title, headers, metadata, rowValues, groupLabel, warningText }) => {
        const totalCount = totalItems.value;
        const selectedClass = classFilter.value;
        const controller = new AbortController();
        printController?.abort();
        printController = controller;
        printAllError.value = false;
        printAllLoading.value = true;
        try {
            await printPaginatedSelection({
                title,
                headers,
                metadata,
                totalCount,
                pageSize: 500,
                warningText,
                groupLabel,
                rowValues,
                fetchPage: async (offset, limit) => {
                    const response = await apiClient.get(`/reports/${reportType}`, {
                        limit,
                        offset,
                        ...(selectedClass ? { class_name: selectedClass } : {}),
                    }, { signal: controller.signal });
                    const normalized = REPORT_ADAPTERS[reportType](response);
                    return {
                        items: normalized.items,
                        total: normalized.pagination.total_items,
                    };
                },
                isCurrent: () => !controller.signal.aborted
                    && classFilter.value === selectedClass
                    && totalItems.value === totalCount,
            });
        } catch (caughtError) {
            const isAbortError = typeof caughtError === 'object'
                && caughtError !== null
                && 'name' in caughtError
                && caughtError.name === 'AbortError';
            if (!isAbortError) {
                console.error(`Error printing ${reportType} report:`, caughtError);
                printAllError.value = true;
            }
        } finally {
            if (printController === controller) printController = null;
            printAllLoading.value = false;
        }
    };
    const retryReport = () => loadReport(false);

    if (getCurrentInstance()) {
        onBeforeUnmount(() => {
            latestRequestId++;
            activeController?.abort();
            printController?.abort();
            activeController = null;
            printController = null;
        });
    }
    watch(classFilter, () => printController?.abort());

    return {
        data,
        loading,
        printAllLoading,
        printAllError,
        error,
        classFilter,
        paginatedData,
        currentPage,
        pageSize,
        totalItems,
        totalPages,
        loadReport,
        retryReport,
        printAllReport,
        cancelPrintAll,
        goToPage: changePage,
        setPageSize: changePageSize
    };
}
