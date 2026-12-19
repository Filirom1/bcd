/**
 * Catalog Page Component
 * Search and browse bibliographic records
 */

const { defineComponent, ref, reactive, computed, onMounted, watch, onBeforeUnmount } = Vue;
const { useI18n } = VueI18n;
const { useRoute, useRouter } = VueRouter;
import { apiClient } from '../api/client.js';
import { getLocalizedErrorMessage } from '../models/error.js';
import { events } from '../utils/events.js';
import { normalizeCollection } from '../models/pagination.js';
import { useAppState } from '../composables/useAppState.js';
import { useNotification } from '../composables/useNotification.js';
import { useAdminShortcuts, altHeld } from '../composables/useKeyboardShortcuts.js';
import { useErrorHandler } from '../composables/useErrorHandler.js';
import { usePagination } from '../composables/usePagination.js';
import { useColumnSettings } from '../composables/useColumnSettings.js';
import { useSelection } from '../composables/useSelection.js';
import {
    navigateWithSelectionTransfer, consumeSelectionTransfer, withoutSelectionTransfer,
    SELECTION_RECORD_BATCH_LIMIT, splitSelectionIntoBatches,
} from '../composables/useSelectionTransfer.js';
import { useBulkOperations } from '../composables/useBulkOperations.js';
import CqlQueryEditor from '../components/reports/CqlQueryEditor.js';
import AdvancedFilters from '../components/catalog/AdvancedFilters.js';
import SearchResults from '../components/catalog/SearchResults.js';
import CatalogImport from '../components/catalog/CatalogImport.js';
import CatalogExport from '../components/catalog/CatalogExport.js';
import { useGlobalModal } from '../composables/useGlobalModal.js';
import AdminDropdown from '../components/admin/AdminDropdown.js';
import Pagination from '../components/ui/Pagination.js';
import Modal from '../components/ui/Modal.js';
import BulkEditModal from '../components/catalog/BulkEditModal.js';
import NoticeEnrichmentSetupModal from '../components/catalog/NoticeEnrichmentSetupModal.js';
import NoticeEnrichmentReviewModal from '../components/catalog/NoticeEnrichmentReviewModal.js';
import {
    buildNoticeEnrichmentApplyPayload,
    NOTICE_ENRICHMENT_FIELDS,
    splitRecordIdsIntoLots,
} from '../utils/noticeEnrichment.js';
import {
    buildCatalogCql,
    CATALOG_NOTICE_TEXT_FILTERS,
    DEFAULT_CATALOG_FILTERS,
    parseCatalogCqlState,
} from '../utils/catalogCqlFilters.js';
import { readRouteQuery, writeRouteQuery } from '../utils/routeQueryState.js';
import MergeRecordsModal from '../components/catalog/MergeRecordsModal.js';
import RecordDetail from '../components/catalog/RecordDetail.js';
import ProgressIndicator from '../components/admin/ProgressIndicator.js';
import HelpPanel from '../components/ui/HelpPanel.js';
import SearchProgressPanel from '../components/ui/SearchProgressPanel.js';
import WorkflowStatusStepper from '../components/ui/WorkflowStatusStepper.js';

import PageHeader from '../components/ui/PageHeader.js';

const CATALOG_CQL_FILTER_KEYS = Object.fromEntries(
    CATALOG_NOTICE_TEXT_FILTERS.map(({ index, key }) => [index, [key]])
);
Object.assign(CATALOG_CQL_FILTER_KEYS, {
    'dc.type': ['medium_type'],
    'dc.language': ['language'],
    'bcd.level': ['level'],
    'bcd.status': ['status'],
    'bcd.condition': ['condition'],
    'bcd.loanable': ['loanable'],
    'bcd.availability': ['availability'],
    'dc.date': ['publication_year_min', 'publication_year_max'],
    'bcd.acquired': ['acquired_after', 'acquired_before'],
});

export default defineComponent({
    name: 'CatalogPage',

    components: {
        PageHeader,
        CqlQueryEditor,
        AdvancedFilters,
        SearchResults,
        CatalogImport,
        CatalogExport,
        AdminDropdown,
        Pagination,
        Modal,
        BulkEditModal,
        NoticeEnrichmentSetupModal,
        NoticeEnrichmentReviewModal,
        MergeRecordsModal,
        RecordDetail,
        ProgressIndicator,
        HelpPanel,
        SearchProgressPanel,
        WorkflowStatusStepper
    },

    setup() {
        const { t } = useI18n();
        const { settings } = useAppState();
        const route = useRoute();
        const router = useRouter();
        const { success, error: showError, warning } = useNotification();
        const { handleError } = useErrorHandler(t);

        // Search state
        const cqlQuery = ref('');
        const manualCqlQuery = ref('');
        const cqlEditorRef = ref(null);
        const effectiveCql = ref('');
        const filters = reactive({ ...DEFAULT_CATALOG_FILTERS });
        const cqlSchema = ref({ indexes: [], aliases: {}, barcodePrefixes: [] });
        const results = ref([]);
        const loading = ref(false);

        // View mode (table or cards)
        const viewMode = ref('table'); // Default to table view like mockup

        // Selection state (useSelection composable)
        const {
            selectedIds,
            selectedCount,
            isSelected,
            toggleSelection,
            selectAll,
            clearSelection: clearPageSelection,
            toggleSelectAll,
            getSelectedIds,
            isAllSelected
        } = useSelection();
        const transferredRecords = ref([]);
        const selectionTransferSummary = ref(null);
        const transferResultsActive = ref(false);
        const clearSelection = () => {
            clearPageSelection();
            transferredRecords.value = [];
            selectionTransferSummary.value = null;
        };
        const preserveTransferredSelection = () => {
            const transferredIds = new Set(transferredRecords.value
                .map(record => Number(record.id))
                .filter(id => selectedIds.value.has(id)));
            clearPageSelection();
            selectedIds.value = transferredIds;
        };

        // Bulk operations (useBulkOperations composable)
        const {
            loading: bulkLoading,
            progress: bulkProgress,
            showProgress: bulkShowProgress,
            bulkEditRecords,
            bulkDeleteRecords,
            mergeRecords,
            catalogFieldMaxLength,
            mergeFieldMaxLength,
            updateRecord
        } = useBulkOperations('catalog', t);

        // Column settings (with localStorage persistence)
        const { visibleColumns, isColumnVisible, toggleColumn, resetToDefaults } = useColumnSettings();

        // Pagination
        const {
            currentPage,
            pageSize,
            totalItems,
            totalPages,
            offset,
            limit,
            hasNextPage,
            hasPreviousPage,
            goToPage,
            nextPage,
            previousPage,
            setPageSize
        } = usePagination();
        const displayResults = computed(() => transferResultsActive.value
            ? transferredRecords.value.slice(offset.value, offset.value + limit.value)
            : results.value);

        const {
            openRecord,
            openBorrower,
            closeRecord,
            pendingNoticeEnrichment,
            consumeNoticeEnrichment,
        } = useGlobalModal();

        // Refresh search results when signaled by the event bus
        const unsubscribe = events.on('catalog:refresh', () => performSearch());
        onBeforeUnmount(unsubscribe);

        // Initialize from URL params
        onMounted(async () => {
            const routeQuery = readRouteQuery(route);
            const transferToken = routeQuery.selection_transfer;
            const transfer = consumeSelectionTransfer(transferToken, 'catalog');
            if (transferToken) {
                void router.replace({
                    path: route.path,
                    query: withoutSelectionTransfer(routeQuery),
                });
            }
            const hasCqlQuery = typeof routeQuery.cql === 'string';
            if (hasCqlQuery) {
                const restored = parseCatalogCqlState(routeQuery.cql);
                cqlQuery.value = routeQuery.cql;
                manualCqlQuery.value = restored.query;
                Object.assign(filters, restored.filters);
            }
            if (routeQuery.page) {
                currentPage.value = parseInt(routeQuery.page);
            }
            if (routeQuery.limit) {
                pageSize.value = parseInt(routeQuery.limit);
            }

            try {
                cqlSchema.value = await apiClient.get('/catalog/cql/schema');
            } catch (error) {
                handleError(error);
            }
            // Complete the initial search before replacing it with a transferred-selection view.
            await performSearch();

            if (transfer?.record_ids?.length) {
                let hydrated = [];
                try {
                    const batches = splitSelectionIntoBatches(
                        transfer.record_ids, SELECTION_RECORD_BATCH_LIMIT
                    );
                    const responses = await Promise.all(batches.map(record_ids => apiClient.post(
                        '/catalog/bibliographic/batch',
                        { record_ids },
                        {},
                        { skipGlobalLoading: true }
                    )));
                    hydrated = responses.flatMap(response => Array.isArray(response) ? response : []);
                } catch (error) {
                    handleError(error, 'catalog.selection.transfer_error');
                }
                transferredRecords.value = hydrated;
                selectedIds.value = new Set(transferredRecords.value.map(record => Number(record.id)));
                currentPage.value = 1;
                totalItems.value = transferredRecords.value.length;
                transferResultsActive.value = transferredRecords.value.length > 0;
                selectionTransferSummary.value = {
                    source: transfer.source,
                    requested: transfer.record_ids.length,
                    received: transferredRecords.value.length,
                };
                if (transferredRecords.value.length < transfer.record_ids.length) {
                    warning(t('catalog.selection.transfer_partial', {
                        received: transferredRecords.value.length,
                        requested: transfer.record_ids.length,
                    }));
                }
            }
        });

        // Update URL when search parameters change
        // This ensures filters persist when navigating to/from detail view
        const updateURL = cql => {
            const query = {};
            if (cql) query.cql = cql;
            if (currentPage.value > 1) query.page = currentPage.value;
            if (pageSize.value !== 10) query.limit = pageSize.value;

            writeRouteQuery(route, router, query)?.catch(() => {
                // Navigation may be cancelled by a newer filter update.
            });
        };

        const buildPageCql = (query, selectedFilters = filters) => buildCatalogCql(
            query,
            selectedFilters,
            {
                barcodePrefixes: cqlSchema.value.barcodePrefixes || [],
                knownFields: [
                    ...(cqlSchema.value.indexes || []).map(({ index }) => index),
                    ...Object.keys(cqlSchema.value.aliases || {}),
                ],
            },
        );

        /**
         * Perform catalog search
         */
        const performSearch = async (resetPage = false) => {
            if (transferResultsActive.value) clearSelection();
            transferResultsActive.value = false;
            if (resetPage) {
                currentPage.value = 1;
            }

            try {
                loading.value = true;

                const cql = cqlQuery.value || buildPageCql(manualCqlQuery.value, filters);
                effectiveCql.value = cql;
                const request = {
                    cql: cql || null,
                    limit: limit.value,
                    offset: offset.value
                };
                const data = await apiClient.post('/catalog/bibliographic/search', request);

                const normalized = normalizeCollection(data);
                results.value = normalized.items;
                totalItems.value = normalized.pagination.total_items;

                // Update URL
                updateURL(cql);

            } catch (err) {
                handleError(err);
                results.value = [];
                totalItems.value = 0;
            } finally {
                loading.value = false;
            }
        };

        /**
         * Handle search input
         */
        const handleSearch = (query) => {
            cqlQuery.value = query ?? cqlQuery.value;
            const restored = parseCatalogCqlState(cqlQuery.value);
            manualCqlQuery.value = restored.query;
            Object.assign(filters, restored.filters);
            performSearch(true); // Reset to page 1
        };

        const submitCqlSearch = () => cqlEditorRef.value.applyQuery();

        const handleFilter = async newFilters => {
            if (String(cqlQuery.value || '') !== String(effectiveCql.value || '')) {
                const previousFilters = { ...filters };
                const pendingQuery = String(cqlQuery.value || '');
                const restored = parseCatalogCqlState(pendingQuery);
                manualCqlQuery.value = restored.query;
                Object.assign(filters, restored.filters);
                Object.entries(newFilters || {}).forEach(([field, value]) => {
                    if (String(value ?? '') !== String(previousFilters[field] ?? '')) {
                        filters[field] = value;
                    }
                });
            } else if (newFilters) {
                Object.assign(filters, newFilters);
            }
            const hasActiveFilters = Object.entries(filters).some(([field, value]) => (
                field === 'availability'
                    ? Boolean(value && value !== 'all')
                    : Boolean(String(value || '').trim())
            ));
            let query = manualCqlQuery.value;
            if (query && hasActiveFilters) {
                try {
                    const translated = await apiClient.post('/catalog/cql/translate', { query });
                    query = translated.cql;
                    manualCqlQuery.value = query;
                } catch (error) {
                    handleError(error);
                    return;
                }
            }
            cqlQuery.value = buildPageCql(query, filters);
            performSearch(true);
        };

        const clearSearch = () => {
            manualCqlQuery.value = '';
            cqlQuery.value = buildPageCql('', filters);
            performSearch(true);
        };

        const loadCqlValues = async (index, search = '', contextCql = '', omittedFilterKey = '') => {
            const keysToOmit = omittedFilterKey
                ? [omittedFilterKey]
                : CATALOG_CQL_FILTER_KEYS[index] || [];
            const contextualFilters = { ...filters };
            keysToOmit.forEach(key => { contextualFilters[key] = ''; });
            const activeFiltersCql = buildPageCql('', contextualFilters);
            const translatedContext = contextCql
                ? (await apiClient.post('/catalog/cql/translate', { query: contextCql })).cql
                : '';
            const cql = [translatedContext ? `(${translatedContext})` : '', activeFiltersCql]
                .filter(Boolean)
                .join(' AND ');
            const params = { index, search };
            if (cql) params.cql = cql;
            const response = await apiClient.get('/catalog/cql/values', params);
            return response.values || [];
        };

        /**
         * Handle record click - navigate to detail route
         */
        const handleRecordClick = (record) => {
            openRecord(record.id);
        };

        /**
         * Handle page change
         */
        const handlePageChange = (page) => {
            preserveTransferredSelection();
            goToPage(page);
            if (transferResultsActive.value) return;
            performSearch();
        };

        /**
         * Handle page size change
         */
        const handlePageSizeChange = (size) => {
            preserveTransferredSelection();
            setPageSize(size);
            if (transferResultsActive.value) return;
            performSearch(true); // Reset to page 1
        };

        /**
         * Toggle view mode between table and cards
         */
        const toggleViewMode = () => {
            viewMode.value = viewMode.value === 'table' ? 'cards' : 'table';
        };



        /**
         * Handle catalog import complete
         */
        const handleCatalogImportComplete = (result) => {
            // Refresh search results to show newly imported records
            performSearch();
        };

        /**
         * Handle import button click (from admin dropdown)
         */
        const showCatalogImport = ref(false);
        const handleImportClick = () => { showCatalogImport.value = true; };

        // Bulk edit modal state
        const showBulkEditModal = ref(false);
        const showMergeRecordsModal = ref(false);
        const showEnrichmentModal = ref(false);
        const enrichmentStage = ref('fields');
        const enrichmentLoadingAction = ref('preview');
        const enrichmentStepIndex = computed(() => ({ fields: 0, loading: 1, review: 2 }[enrichmentStage.value] ?? 0));
        const enrichmentWorkflowSteps = computed(() => [
            ['fields', t('catalog.notice_enrichment.step_fields'), 'bi-1-circle'],
            ['loading', t('catalog.notice_enrichment.step_searching'), 'bi-2-circle'],
            ['review', t('catalog.notice_enrichment.step_review'), 'bi-3-circle']
        ].map(([id, label, icon], index) => ({
            id,
            label,
            icon,
            status: index !== enrichmentStepIndex.value
                ? 'pending'
                : id === 'loading' ? 'searching' : 'active',
            disabled: enrichmentBusy.value || (id === 'loading'
                ? !enrichmentPreview.value && !enrichmentProgressRows.value.length
                : id === 'review' && !enrichmentPreview.value)
        })));
        const enrichmentBusy = ref(false);
        const enrichmentPreview = ref(null);
        const enrichmentProgressRows = ref([]);
        const enrichmentPreviewController = ref(null);
        const enrichmentProgressGroups = computed(() => ['identifier', 'title_author']
            .map(phase => {
                const rows = enrichmentProgressRows.value.filter(
                    row => row.phase === phase && row.status !== 'disabled'
                );
                const steps = rows.map(row => {
                    const detail = [
                        t(`cataloging.external_${row.status}`),
                        row.total ? `${row.completed || 0} / ${row.total}` : '',
                        row.found ? t('catalog.notice_enrichment.progress_found', { count: row.found }) : '',
                        row.error || ''
                    ].filter(Boolean).join(' · ');
                    return {
                        id: `${row.phase}-${row.provider}`,
                        label: t(`cataloging.source_${row.provider}`),
                        icon: 'bi-globe2',
                        status: row.status,
                        detail
                    };
                });
                return { phase, rows, steps };
            })
            .filter(group => group.rows.length));
        const enrichmentProgressHasIssues = computed(() => enrichmentProgressRows.value
            .some(row => row.status === 'error'));
        const updateEnrichmentProgress = event => {
            if (!event?.phase || !event?.provider) return;
            const rows = [...enrichmentProgressRows.value];
            const index = rows.findIndex(row => row.phase === event.phase && row.provider === event.provider);
            if (index < 0) rows.push(event);
            else rows[index] = {
                ...rows[index],
                ...event,
                total: Math.max(rows[index].total || 0, event.total || 0),
                completed: Math.max(rows[index].completed || 0, event.completed || 0),
            };
            enrichmentProgressRows.value = rows;
        };
        const enrichmentFields = ref([...NOTICE_ENRICHMENT_FIELDS]);
        const enrichmentPreferredFields = ref([]);
        const enrichmentProviders = ref(null);
        const enrichmentUseIdentifiers = ref(true);
        const enrichmentUseTitleAuthor = ref(true);
        const enrichmentMinimumMatchScore = ref(0.75);
        const enrichmentLots = ref([]);
        const enrichmentLotIndex = ref(0);
        const enrichmentSession = ref(0);
        const enrichmentSummary = ref({
            recordsUpdated: 0,
            fieldsUpdated: 0,
            recordsNotFound: 0,
            fieldsSkippedChanged: 0,
            fieldsSkippedExisting: 0,
            rejected: [],
            errors: 0,
        });
        const selectedTransferredRecords = computed(() => transferredRecords.value
            .filter(record => selectedIds.value.has(Number(record.id))));
        const selectedRecords = computed(() => {
            const recordsById = new Map([...results.value, ...transferredRecords.value]
                .map(record => [Number(record.id), record]));
            return [...selectedIds.value]
                .map(id => recordsById.get(Number(id)))
                .filter(Boolean);
        });
        const enrichmentRecordIds = ref(null);
        const selectedNoticeIds = computed(() => enrichmentRecordIds.value
            ? enrichmentRecordIds.value
            : [...new Set(selectedRecords.value
                .map(record => Number(record.id))
                .filter(id => Number.isInteger(id) && id > 0))]);

        // Record edit modal state
        const showRecordEditModal = ref(false);
        const editingRecord = ref(null);
        const recordDetailRef = ref(null);

        /**
         * Handle bulk edit (from admin dropdown)
         */
        const handleBulkEdit = () => {
            if (selectedCount.value === 0) {
                showError(t('admin.select_at_least_one'));
                return;
            }
            showBulkEditModal.value = true;
        };

        const handleEnrichNotices = () => {
            enrichmentRecordIds.value = null;
            if (selectedNoticeIds.value.length === 0) {
                showError(t('admin.select_at_least_one'));
                return;
            }
            enrichmentStage.value = 'fields';
            showEnrichmentModal.value = true;
        };

        const handleEnrichNotice = recordId => {
            const id = Number(recordId);
            if (!Number.isInteger(id) || id <= 0) return;
            enrichmentRecordIds.value = [id];
            enrichmentStage.value = 'fields';
            showEnrichmentModal.value = true;
        };

        watch(pendingNoticeEnrichment, request => {
            if (!request) return;
            handleEnrichNotice(request.recordId);
            consumeNoticeEnrichment(request);
        }, { immediate: true });

        const updateSearchResultsFromEnrichment = (appliedRecords) => {
            const updates = new Map(appliedRecords.map(record => [Number(record.record_id), record.values || {}]));
            if (!updates.size) return;
            const applyUpdates = record => ({
                ...record,
                ...(updates.get(Number(record.id)) || {}),
            });
            results.value = results.value.map(applyUpdates);
            transferredRecords.value = transferredRecords.value.map(applyUpdates);
            const editedValues = updates.get(Number(editingRecord.value?.id));
            if (editedValues) {
                Object.assign(editingRecord.value, editedValues);
                recordDetailRef.value?.applyEnrichedValues?.(editedValues);
            }
        };

        const finishEnrichment = (stopped = false) => {
            showEnrichmentModal.value = false;
            enrichmentRecordIds.value = null;
            enrichmentStage.value = 'fields';
            enrichmentPreview.value = null;
            enrichmentFields.value = [...NOTICE_ENRICHMENT_FIELDS];
            enrichmentPreferredFields.value = [];
            enrichmentProviders.value = null;
            enrichmentUseIdentifiers.value = true;
            enrichmentUseTitleAuthor.value = true;
            enrichmentMinimumMatchScore.value = 0.75;
            enrichmentLots.value = [];
            enrichmentLotIndex.value = 0;
            enrichmentPreviewController.value = null;
            const hasSummary = enrichmentSummary.value.recordsUpdated || enrichmentSummary.value.errors
                || enrichmentSummary.value.recordsNotFound || enrichmentSummary.value.fieldsSkippedChanged
                || enrichmentSummary.value.fieldsSkippedExisting || enrichmentSummary.value.rejected.length;
            if (hasSummary) {
                const message = t(`catalog.notice_enrichment.${stopped ? 'stopped' : 'completed'}`, {
                    records: enrichmentSummary.value.recordsUpdated,
                    fields: enrichmentSummary.value.fieldsUpdated,
                    errors: enrichmentSummary.value.errors,
                    recordsNotFound: enrichmentSummary.value.recordsNotFound,
                    fieldsSkippedChanged: enrichmentSummary.value.fieldsSkippedChanged,
                    fieldsSkippedExisting: enrichmentSummary.value.fieldsSkippedExisting,
                    rejected: enrichmentSummary.value.rejected.length,
                });
                if (stopped || enrichmentSummary.value.errors || enrichmentSummary.value.recordsNotFound
                    || enrichmentSummary.value.fieldsSkippedChanged || enrichmentSummary.value.fieldsSkippedExisting
                    || enrichmentSummary.value.rejected.length) {
                    warning(message);
                } else {
                    success(message);
                }
            }
        };

        const prepareEnrichmentLot = async () => {
            if (enrichmentLotIndex.value >= enrichmentLots.value.length) {
                finishEnrichment();
                return;
            }
            enrichmentStage.value = 'loading';
            enrichmentLoadingAction.value = 'preview';
            enrichmentProgressRows.value = [];
            enrichmentBusy.value = true;
            const controller = new AbortController();
            enrichmentPreviewController.value = controller;
            try {
                enrichmentPreview.value = await apiClient.postEventStream(
                    '/catalog/notices/enrichment/preview/stream',
                    {
                        record_ids: enrichmentLots.value[enrichmentLotIndex.value],
                        fields: enrichmentFields.value,
                        preferred_fields: enrichmentPreferredFields.value,
                        providers: enrichmentProviders.value,
                        use_identifiers: enrichmentUseIdentifiers.value,
                        use_title_author: enrichmentUseTitleAuthor.value,
                        minimum_match_score: enrichmentMinimumMatchScore.value,
                    },
                    {},
                    { skipGlobalLoading: true, onEvent: updateEnrichmentProgress, signal: controller.signal }
                );
                enrichmentStage.value = 'review';
            } catch (error) {
                if (controller.signal.aborted) {
                    finishEnrichment(true);
                } else {
                    handleError(error, 'catalog.notice_enrichment.error');
                    enrichmentSummary.value.errors += 1;
                    finishEnrichment(true);
                }
            } finally {
                if (enrichmentPreviewController.value === controller) enrichmentPreviewController.value = null;
                enrichmentBusy.value = false;
            }
        };

        const startNoticeEnrichment = (preferredFields = [], searchMethods = {}) => {
            if (enrichmentStage.value !== 'fields' || enrichmentBusy.value) return;
            if (!selectedNoticeIds.value.length) {
                showError(t('admin.select_at_least_one'));
                return;
            }
            const useIdentifiers = searchMethods.useIdentifiers ?? true;
            const useTitleAuthor = searchMethods.useTitleAuthor ?? true;
            if (!useIdentifiers && !useTitleAuthor) {
                showError(t('catalog.notice_enrichment.search_method_required'));
                return;
            }
            enrichmentLots.value = splitRecordIdsIntoLots(selectedNoticeIds.value);
            enrichmentFields.value = [...NOTICE_ENRICHMENT_FIELDS];
            enrichmentPreferredFields.value = [...preferredFields];
            enrichmentProviders.value = searchMethods.providers ? [...searchMethods.providers] : null;
            enrichmentUseIdentifiers.value = useIdentifiers;
            enrichmentUseTitleAuthor.value = useTitleAuthor;
            enrichmentMinimumMatchScore.value = Number(searchMethods.minimumMatchScore ?? 75) / 100;
            enrichmentSession.value += 1;
            enrichmentLotIndex.value = 0;
            enrichmentSummary.value = {
                recordsUpdated: 0,
                fieldsUpdated: 0,
                recordsNotFound: 0,
                fieldsSkippedChanged: 0,
                fieldsSkippedExisting: 0,
                rejected: [],
                errors: 0,
            };
            prepareEnrichmentLot();
        };

        const approveEnrichmentLot = async (reviewChoice = {}) => {
            const preview = enrichmentPreview.value;
            if (!preview || enrichmentBusy.value) return;
            const payload = buildNoticeEnrichmentApplyPayload(
                preview,
                enrichmentFields.value,
                reviewChoice.policy || 'fill_missing',
                reviewChoice.candidateSelections || {},
                reviewChoice.fieldChoices || {},
                reviewChoice.fieldEdits || {}
            );
            enrichmentSummary.value.errors += (preview.records || []).filter(record => record.status === 'error').length;
            enrichmentSummary.value.recordsNotFound += (preview.records || [])
                .filter(record => record.status === 'missing_record').length;
            enrichmentBusy.value = true;
            enrichmentStage.value = 'loading';
            enrichmentLoadingAction.value = 'apply';
            try {
                if (payload.records.length) {
                    const result = await apiClient.post(
                        '/catalog/notices/enrichment/apply', payload, {}, { skipGlobalLoading: true }
                    );
                    enrichmentSummary.value.recordsUpdated += result.records_updated || 0;
                    enrichmentSummary.value.fieldsUpdated += result.fields_updated || 0;
                    enrichmentSummary.value.recordsNotFound += result.records_not_found || 0;
                    enrichmentSummary.value.fieldsSkippedChanged += result.fields_skipped_changed || 0;
                    enrichmentSummary.value.fieldsSkippedExisting += result.fields_skipped_existing || 0;
                    enrichmentSummary.value.rejected.push(...(result.rejected || []));
                    if (result.rejected?.length) {
                        const details = result.rejected.slice(0, 3).map(item => t(
                            'catalog.notice_enrichment.rejected_field',
                            {
                                record: item.record_id,
                                field: t(`catalog.notice_enrichment.fields.${item.field}`),
                                reason: t(`catalog.notice_enrichment.rejected_reasons.${item.reason}`),
                            }
                        )).join(' · ');
                        warning(t('catalog.notice_enrichment.apply_rejected', {
                            count: result.rejected.length,
                            details,
                        }));
                    }
                    updateSearchResultsFromEnrichment(result.applied || []);
                }
                enrichmentPreview.value = null;
                enrichmentLotIndex.value += 1;
                await prepareEnrichmentLot();
            } catch (error) {
                handleError(error, 'catalog.notice_enrichment.error');
                finishEnrichment(true);
            } finally {
                enrichmentBusy.value = false;
            }
        };

        const handleEnrichmentStepAction = stage => {
            if (enrichmentBusy.value) return;
            if (stage === 'fields') enrichmentStage.value = 'fields';
            if (stage === 'loading' && (enrichmentPreview.value || enrichmentProgressRows.value.length)) {
                enrichmentStage.value = 'loading';
            }
            if (stage === 'review' && enrichmentPreview.value) enrichmentStage.value = 'review';
        };

        const retryEnrichmentSearch = () => {
            if (enrichmentBusy.value || !enrichmentLots.value[enrichmentLotIndex.value]) return;
            void prepareEnrichmentLot();
        };

        const cancelNoticeEnrichment = () => {
            if (enrichmentBusy.value) {
                if (enrichmentLoadingAction.value === 'preview') enrichmentPreviewController.value?.abort();
                return;
            }
            finishEnrichment(enrichmentStage.value === 'review');
        };

        const handleMergeRecords = () => {
            if (selectedCount.value < 2) {
                showError(t('admin.select_at_least_two'));
                return;
            }
            showMergeRecordsModal.value = true;
        };

        const executeMergeRecords = async ({ targetId, sourceIds, itemUpdates = [] }) => {
            try {
                await mergeRecords(
                    sourceIds,
                    targetId,
                    itemUpdates.map(({ itemId, shelfLocation, callNumber }) => ({
                        item_id: itemId,
                        shelf_location: shelfLocation,
                        call_number: callNumber
                    }))
                );
                showMergeRecordsModal.value = false;
                clearSelection();
                await performSearch();
                success(t('admin.merge_records_success', {
                    count: sourceIds.length
                }));
            } catch (err) {
                handleError(err);
            }
        };

        /**
         * Handle edit selected (from admin dropdown)
         */
        const handleEditSelected = () => {
            if (selectedCount.value === 0) {
                showError(t('admin.select_at_least_one'));
                return;
            }
            if (selectedCount.value > 1) {
                showError(t('admin.select_exactly_one'));
                return;
            }

            // Use hydrated transfer records as well as rows in the current search page.
            const record = selectedRecords.value[0];
            if (record) {
                editingRecord.value = record;
                showRecordEditModal.value = true;
            }
        };

        /**
         * Execute bulk operation from BulkEditModal
         */
        const handleExecuteBulkOperation = async (payload) => {
            showBulkEditModal.value = false;

            try {
                if (payload.operation === 'bulk_edit') {
                    // Bulk edit metadata
                    await bulkEditRecords(getSelectedIds(), payload.fields);
                    success(t('admin.operation_success', {
                        operation: t('admin.updated'),
                        count: selectedCount.value,
                        type: t('admin.records')
                    }));
                } else if (payload.operation === 'delete') {
                    // Bulk delete records
                    await bulkDeleteRecords(getSelectedIds());
                    success(t('admin.operation_success', {
                        operation: t('admin.deleted'),
                        count: selectedCount.value,
                        type: t('admin.records')
                    }));
                }

                // Clear selection and refresh results
                clearSelection();
                performSearch();
            } catch (err) {
                handleError(err);
            }
        };

        /**
         * Handle record edit save
         */
        const handleRecordSaved = (updatedRecord) => {
            success(t('admin.record_updated'));
            // Refresh the results to show updated data
            performSearch();
        };

        /**
         * Handle record deleted from edit modal
         */
        const handleRecordDeleted = () => {
            success(t('admin.record_deleted'));

            // This page only owns the edit modal. Global record-detail modals
            // are hosted by App, so there is no local selectedRecordId to close.
            showRecordEditModal.value = false;
            editingRecord.value = null;

            // Refresh search results to reflect deletion.
            performSearch();
        };

        /**
         * Handle selection toggle
         */
        const handleToggleSelection = (recordId) => {
            toggleSelection(recordId);
        };

        const removeTransferredRecord = recordId => {
            const numericId = Number(recordId);
            if (selectedIds.value.has(numericId)) toggleSelection(numericId);
            transferredRecords.value = transferredRecords.value.filter(record => Number(record.id) !== numericId);
            if (transferResultsActive.value && transferredRecords.value.length) {
                totalItems.value = transferredRecords.value.length;
                if (currentPage.value > totalPages.value) currentPage.value = totalPages.value;
            }
            if (!transferredRecords.value.length) {
                const restoreDefaultResults = transferResultsActive.value;
                selectionTransferSummary.value = null;
                transferResultsActive.value = false;
                if (restoreDefaultResults) void performSearch(true);
            }
        };

        const clearTransferredSelection = () => {
            const restoreDefaultResults = transferResultsActive.value;
            clearSelection();
            transferResultsActive.value = false;
            if (restoreDefaultResults) void performSearch(true);
        };

        const handleTransferToInventory = async () => {
            if (!selectedNoticeIds.value.length) {
                showError(t('admin.select_at_least_one'));
                return;
            }
            try {
                await navigateWithSelectionTransfer(router, {
                    target: 'inventory',
                    source: 'catalog',
                    record_ids: selectedNoticeIds.value,
                });
            } catch (error) {
                handleError(error, 'catalog.selection.transfer_error');
            }
        };

        /**
         * Handle select all toggle
         */
        const handleToggleSelectAll = () => {
            toggleSelectAll(displayResults.value);
        };

        // Computed: check if all visible records are selected
        const selectAllChecked = computed(() => {
            return isAllSelected(displayResults.value);
        });

        // Export state
        const exportLoading = ref(false);

        /** Download a catalog export in the chosen format. */
        const exportFormats = {
            csv: { extension: 'csv', accept: 'text/csv' },
            marc21: { extension: 'mrc', accept: 'application/marc' },
            unimarc: { extension: 'mrc', accept: 'application/marc' }
        };

        const notifyCatalogExportResult = (headers, recordIds) => {
            const skippedCount = Number(headers?.get?.('X-BCD-Skipped-Count') || 0);
            if (!Number.isInteger(skippedCount) || skippedCount <= 0) {
                success(t(recordIds ? 'catalog.export_selection_success' : 'catalog.export_success', {
                    count: recordIds?.length
                }));
                return;
            }

            let samples = [];
            const encodedSamples = headers.get('X-BCD-Skipped-Samples');
            if (encodedSamples) {
                try {
                    samples = JSON.parse(decodeURIComponent(encodedSamples));
                } catch (err) {
                    console.error('Failed to parse skipped MARC export records:', err);
                }
            }
            const recordLabels = samples
                .map(({ record_id, title }) => `${record_id}: ${title}`)
                .join(', ');
            warning(t('catalog.export_partial_warning', {
                count: skippedCount,
                records: recordLabels || t('catalog.export_partial_no_samples')
            }));
        };

        const downloadCatalogExport = async (format, recordIds = null) => {
            exportLoading.value = true;
            try {
                const options = exportFormats[format];
                if (!options) throw new Error(`Unsupported catalog export format: ${format}`);
                const query = format === 'csv' ? '' : `?format=${format}`;
                const formatSuffix = format === 'csv' ? '' : `_${format}`;
                const filename = `catalog_export${recordIds ? '_selection' : ''}${formatSuffix}.${options.extension}`;
                if (recordIds !== null) {
                    const headers = await apiClient.downloadPost(
                        `/catalog/export/selected${query}`,
                        { record_ids: recordIds },
                        filename,
                        {},
                        { headers: { 'Accept': options.accept }, returnHeaders: true }
                    );
                    notifyCatalogExportResult(headers, recordIds);
                } else {
                    const headers = await apiClient.download(`/catalog/export${query}`, filename, {}, {
                        headers: { 'Accept': options.accept },
                        returnHeaders: true
                    });
                    notifyCatalogExportResult(headers, recordIds);
                }
            } catch (err) {
                console.error(recordIds ? 'Selected catalog export failed:' : 'Export failed:', err);
                showError(getLocalizedErrorMessage(err, t, 'catalog.export_failed'));
            } finally {
                exportLoading.value = false;
            }
        };

        const showCatalogExport = ref(false);
        const handleExportCatalog = () => { showCatalogExport.value = true; };

        const handleExportSelectedCatalog = async (format = 'csv') => {
            const recordIds = [...selectedIds.value].map(Number).filter(id => Number.isInteger(id) && id > 0);
            if (!recordIds.length) return;

            return downloadCatalogExport(format, recordIds);
        };

        const handleCatalogExport = ({ format, scope }) => {
            showCatalogExport.value = false;
            if (scope === 'selection') return handleExportSelectedCatalog(format);
            return downloadCatalogExport(format);
        };

        // Handle print item labels (from admin dropdown) in a separate tab,
        // matching the borrower printing workflows.
        const handlePrintLabels = () => {
            window.open('#/print/catalog/labels', '_blank');
        };

        useAdminShortcuts({
            N: () => { window.location.hash = '/cataloging'; },
            H: () => { if (!showEnrichmentModal.value) handleEnrichNotices(); }
        });

        return {
            cqlQuery,
            manualCqlQuery,
            cqlEditorRef,
            effectiveCql,
            filters,
            cqlSchema,
            loadCqlValues,
            results,
            loading,
            exportLoading,
            selectedCount,
            viewMode,
            visibleColumns,
            toggleColumn,
            resetToDefaults,
            currentPage,
            pageSize,
            totalItems,
            totalPages,
            hasNextPage,
            hasPreviousPage,
            handleSearch,
            submitCqlSearch,
            handleFilter,
            clearSearch,
            handleExportCatalog,
            handleCatalogExport,
            handlePrintLabels,
            showCatalogExport,
            showCatalogImport,
            handleImportClick,
            handleBulkEdit,
            handleMergeRecords,
            handleEnrichNotices,
            handleEnrichNotice,
            handleEditSelected,
            handleRecordClick,
            handlePageChange,
            handlePageSizeChange,
            toggleViewMode,
            handleCatalogImportComplete,
            // Selection & Bulk Operations
            selectedIds,
            selectedRecords,
            clearSelection,
            selectedTransferredRecords,
            selectionTransferSummary,
            clearTransferredSelection,
            displayResults,
            removeTransferredRecord,
            handleTransferToInventory,
            selectAllChecked,
            handleToggleSelection,
            handleToggleSelectAll,
            showBulkEditModal,
            showMergeRecordsModal,
            showEnrichmentModal,
            enrichmentStage,
            enrichmentLoadingAction,
            enrichmentProgressRows,
            enrichmentProgressGroups,
            enrichmentProgressHasIssues,
            enrichmentStepIndex,
            enrichmentWorkflowSteps,
            handleEnrichmentStepAction,
            retryEnrichmentSearch,
            enrichmentBusy,
            enrichmentPreview,
            enrichmentLots,
            enrichmentLotIndex,
            enrichmentSession,
            selectedNoticeIds,
            startNoticeEnrichment,
            approveEnrichmentLot,
            cancelNoticeEnrichment,
            executeMergeRecords,
            showRecordEditModal,
            editingRecord,
            recordDetailRef,
            handleExecuteBulkOperation,
            handleRecordSaved,
            handleRecordDeleted,
            bulkLoading,
            catalogFieldMaxLength,
            mergeFieldMaxLength,
            bulkProgress,
            bulkShowProgress,
            settings,
            openBorrower,
            t,
            altHeld
        };
    },

    template: `
        <div>
            <page-header>
                <template #heading>
                    <h1 class="page-title">
                        <i class="bi bi-book me-2"></i>
                        {{ t('navigation.catalog') }}
                    </h1>
                </template>
                <template #actions>
                    <div class="d-flex gap-2">
                    <!-- Add Book button (remains separate) -->
                    <a href="#/cataloging" class="btn btn-primary">
                        <i class="bi bi-plus-circle me-1"></i>
                        {{ t('catalog.add_record') || 'Add Book' }}
                        <kbd v-if="altHeld" class="admin-shortcut ms-2">N</kbd>
                        <kbd v-else class="admin-shortcut ms-2" style="visibility: hidden;">N</kbd>
                    </a>

                    <!-- Admin Dropdown (replaces individual Import/Export buttons) -->
                    <admin-dropdown
                        :selected-count="selectedCount"
                        page="catalog"
                        @import="handleImportClick"
                        @export="handleExportCatalog"
                        @bulk-edit="handleBulkEdit"
                        @edit-selected="handleEditSelected"
                        @merge-records="handleMergeRecords"
                        @enrich-notices="handleEnrichNotices"
                        @transfer-to-inventory="handleTransferToInventory"
                        @print-labels="handlePrintLabels"
                    ></admin-dropdown>
                    <help-panel section="catalog" />
                    </div>
                </template>
            </page-header>

            <div v-if="selectionTransferSummary" class="alert alert-info" role="status" data-testid="catalog-selection-transfer">
                <div class="d-flex justify-content-between align-items-start gap-2">
                    <div>
                        <strong>{{ t('catalog.selection.transferred_summary', {
                            count: selectionTransferSummary.received,
                            source: t('catalog.selection.sources.' + selectionTransferSummary.source)
                        }) }}</strong>
                        <div v-if="selectionTransferSummary.received < selectionTransferSummary.requested" class="small mt-1">
                            {{ t('catalog.selection.transfer_partial', {
                                received: selectionTransferSummary.received,
                                requested: selectionTransferSummary.requested
                            }) }}
                        </div>
                    </div>
                    <button type="button" class="btn-close" :aria-label="t('catalog.selection.clear_transfer')"
                        @click="clearTransferredSelection"></button>
                </div>
                <div v-if="selectedTransferredRecords.length" class="d-flex flex-wrap gap-2 mt-2">
                    <span v-for="record in selectedTransferredRecords" :key="record.id"
                        class="badge bg-white text-dark border d-inline-flex align-items-center gap-2">
                        {{ record.title }}
                        <button type="button" class="btn-close" style="font-size:.55rem"
                            :aria-label="t('catalog.selection.remove_transferred', { title: record.title })"
                            @click="removeTransferredRecord(record.id)"></button>
                    </span>
                </div>
            </div>

            <div class="card mb-3">
                <div class="card-body">
                    <form @submit.prevent="submitCqlSearch">
                        <div class="input-group">
                            <cql-query-editor
                                ref="cqlEditorRef"
                                v-model="cqlQuery"
                                :schema="cqlSchema"
                                :value-loader="loadCqlValues"
                                :placeholder="t('catalog.search_placeholder')"
                                input-id="catalog-cql-query"
                                test-id="catalog-cql-query"
                                :enable-sort="false"
                                @apply="handleSearch"
                            />
                            <button type="submit" class="btn btn-primary">
                                <i class="bi bi-search me-1"></i>
                                {{ t('common.search') }}
                            </button>
                            <button v-if="cqlQuery" type="button" class="btn btn-outline-secondary"
                                :aria-label="t('catalog.clear_filters')" @click="clearSearch">
                                <i class="bi bi-x-lg"></i>
                            </button>
                        </div>
                        <div class="form-text">{{ t('catalog.cql.help') }}</div>
                    </form>
                </div>
            </div>

            <advanced-filters
                :filters="filters"
                :settings="settings"
                :value-loader="loadCqlValues"
                :query="manualCqlQuery"
                :view-mode="viewMode"
                :visible-columns="visibleColumns"
                @apply="handleFilter"
                @update:view-mode="viewMode = $event"
                @toggle-column="toggleColumn"
                @reset-columns="resetToDefaults"
            />

            <!-- Search Results -->
            <search-results
                :results="displayResults"
                :loading="loading"
                :query="effectiveCql"
                :view-mode="viewMode"
                :visible-columns="visibleColumns"
                :selected-ids="selectedIds"
                :select-all-checked="selectAllChecked"
                @record-click="handleRecordClick"
                @toggle-selection="handleToggleSelection"
                @toggle-select-all="handleToggleSelectAll"
            />

            <!-- Pagination -->
            <pagination
                v-if="!loading && totalItems > 0"
                :current-page="currentPage"
                :total-pages="totalPages"
                :page-size="pageSize"
                :total-items="totalItems"
                @page-change="handlePageChange"
                @page-size-change="handlePageSizeChange"
                class="mt-4"
            />

            <!-- Catalog Import Modal -->
            <catalog-import
                :show="showCatalogImport"
                @close="showCatalogImport = false"
                @import-complete="handleCatalogImportComplete"
            />

            <catalog-export
                :show="showCatalogExport"
                :selected-count="selectedCount"
                @close="showCatalogExport = false"
                @export="handleCatalogExport"
            />

            <!-- Bulk Edit Modal -->
            <bulk-edit-modal
                :show="showBulkEditModal"
                :selected-records="selectedRecords"
                :settings="settings"
                :field-max-length="catalogFieldMaxLength"
                @close="showBulkEditModal = false"
                @execute="handleExecuteBulkOperation"
            />

            <modal
                :show="showEnrichmentModal"
                :size="enrichmentStage === 'review' ? 'xl' : 'lg'"
                :centered="true"
                :scrollable="true"
                :priority="true"
                :static="enrichmentBusy || enrichmentStage === 'review'"
                :show-close="enrichmentStage === 'fields' && !enrichmentBusy"
                @close="cancelNoticeEnrichment"
            >
                <template #header>
                    <i :class="['bi me-2', enrichmentStage === 'review' ? 'bi-clipboard-check' : 'bi-cloud-download']"></i>
                    {{ t(enrichmentStage === 'review' ? 'catalog.notice_enrichment.review_title' : 'catalog.notice_enrichment.title') }}
                </template>

                <WorkflowStatusStepper
                    data-testid="notice-enrichment-steps"
                    :steps="enrichmentWorkflowSteps"
                    :group-label="t('catalog.notice_enrichment.workflow_steps')"
                    @step-action="handleEnrichmentStepAction" />

                <notice-enrichment-setup-modal
                    v-if="enrichmentStage === 'fields'"
                    :show="showEnrichmentModal"
                    :selected-count="selectedNoticeIds.length"
                    :busy="enrichmentBusy"
                    :settings="settings || {}"
                    @close="cancelNoticeEnrichment"
                    @start="startNoticeEnrichment"
                />

                <div v-else-if="enrichmentStage === 'loading'" class="py-3">
                    <SearchProgressPanel
                        v-if="enrichmentLoadingAction === 'preview'"
                        data-testid="notice-enrichment-loading"
                        role="status"
                        :busy="enrichmentBusy"
                        :description="t(enrichmentBusy ? 'catalog.notice_enrichment.loading_preview'
                            : 'catalog.notice_enrichment.search_results', {
                                current: enrichmentLotIndex + 1,
                                total: enrichmentLots.length
                            })"
                        :warning="enrichmentProgressHasIssues">
                        <template #providers>
                            <div v-if="enrichmentProgressGroups.length" class="text-start"
                                data-testid="notice-enrichment-provider-progress">
                                <section v-for="group in enrichmentProgressGroups" :key="group.phase"
                                    class="d-flex flex-wrap align-items-center gap-2 mb-2 last-child-mb-0">
                                    <h6 class="small text-uppercase text-muted mb-0">
                                        {{ t(group.phase === 'identifier' ? 'catalog.notice_enrichment.identifier_search' : 'catalog.notice_enrichment.title_author_search') }}
                                    </h6>
                                    <WorkflowStatusStepper
                                        class="ms-auto"
                                        :steps="group.steps"
                                        :compact="true"
                                        :group-label="t(group.phase === 'identifier'
                                            ? 'catalog.notice_enrichment.identifier_search'
                                            : 'catalog.notice_enrichment.title_author_search')" />
                                </section>
                            </div>
                        </template>
                        <template #actions>
                            <button v-if="enrichmentBusy" type="button" class="btn btn-sm btn-outline-secondary"
                                data-testid="notice-enrichment-cancel-search" @click="cancelNoticeEnrichment">
                                {{ t('catalog.notice_enrichment.cancel_search') }}
                            </button>
                            <template v-else>
                                <button type="button" class="btn btn-sm btn-outline-secondary"
                                    data-testid="notice-enrichment-back-to-review"
                                    @click="handleEnrichmentStepAction('review')">
                                    {{ t('catalog.notice_enrichment.back_to_review') }}
                                </button>
                                <button type="button" class="btn btn-sm btn-outline-primary"
                                    data-testid="notice-enrichment-retry-search" @click="retryEnrichmentSearch">
                                    {{ t('catalog.notice_enrichment.retry_search') }}
                                </button>
                            </template>
                        </template>
                    </SearchProgressPanel>
                    <div v-else class="text-center py-5" role="status" data-testid="notice-enrichment-loading">
                        <div class="spinner-border text-primary mb-3" aria-hidden="true"></div>
                        <h6>{{ t('catalog.notice_enrichment.loading_title') }}</h6>
                        <p class="text-muted mb-0">
                            {{ t('catalog.notice_enrichment.loading_apply', {
                                current: enrichmentLotIndex + 1,
                                total: enrichmentLots.length
                            }) }}
                        </p>
                    </div>
                </div>

                <notice-enrichment-review-modal
                    v-else-if="enrichmentStage === 'review'"
                    :preview="enrichmentPreview"
                    :lot-index="enrichmentLotIndex + 1"
                    :lot-total="enrichmentLots.length"
                    :review-session="enrichmentSession"
                    :busy="enrichmentBusy"
                    @approve="approveEnrichmentLot"
                    @cancel="cancelNoticeEnrichment"
                />
            </modal>

            <merge-records-modal
                :show="showMergeRecordsModal"
                :selected-records="selectedRecords"
                :settings="settings"
                :field-max-length="mergeFieldMaxLength"
                :loading="bulkLoading"
                @close="showMergeRecordsModal = false"
                @confirm="executeMergeRecords"
            />

            <!-- Record Detail / Edit Modal -->
            <record-detail
                v-if="editingRecord"
                ref="recordDetailRef"
                :record-id="editingRecord.id"
                :record="editingRecord"
                :show="showRecordEditModal"
                :settings="settings"
                initial-mode="edit"
                @update:show="showRecordEditModal = $event"
                @saved="handleRecordSaved"
                @deleted="handleRecordDeleted"
                @enrich-notice="handleEnrichNotice"
                @view-borrower="openBorrower"
            />

            <!-- Progress Indicator (for bulk operations with 100+ records) -->
            <div v-if="bulkShowProgress" class="position-fixed top-50 start-50 translate-middle" style="z-index: 9999;">
                <div class="card shadow-lg" style="min-width: 400px;">
                    <div class="card-body">
                        <progress-indicator
                            :progress="bulkProgress"
                            :total="selectedCount"
                            :processed="Math.floor(selectedCount * bulkProgress / 100)"
                            :show-percentage="true"
                            operation="Updating catalog records..."
                            variant="primary"
                        />
                    </div>
                </div>
            </div>
        </div>
    `
});
