/**
 * RecordDetail Component
 * Modal displaying detailed bibliographic record information with support for Edit Mode.
 * Unifies view and edit layouts using read-only plaintext inputs to minimize code size.
 */

const { defineComponent, ref, watch, computed, onBeforeUnmount } = Vue;
const { useI18n } = VueI18n;
const { useRouter } = VueRouter;
import Modal from '../ui/Modal.js';
import { formatCivilDate } from '../../utils/date.js';
import LoadingSpinner from '../ui/LoadingSpinner.js';
import Pagination from '../ui/Pagination.js';
import DataTable from '../ui/DataTable.js';
import HoldsTable from '../circulation/HoldsTable.js';
import ItemEditForm from './ItemEditForm.js';
import CopiesList from './CopiesList.js';
import RecordDeleteDialog from './RecordDeleteDialog.js';
import BibliographicFields from './BibliographicFields.js';
import CoverPickerModal from '../cataloging/CoverPickerModal.js';
import { getLocalizedErrorMessage } from '../../models/error.js';
import { isPeriodicalRecord } from '../../utils/domain.js';
import { useErrorHandler } from '../../composables/useErrorHandler.js';
import { useNotification } from '../../composables/useNotification.js';
import { useAppState } from '../../composables/useAppState.js';
import { useItemBadge } from '../../composables/useItemBadge.js';
import {
    constraintUnavailableMessage,
    reportConstraintErrors,
    useRequestConstraints
} from '../../composables/useRequestConstraints.js';
import { getItemStatusBadge, getItemConditionLabel } from '../../utils/itemPresentation.js';
import { useGlobalModal } from '../../composables/useGlobalModal.js';
import { apiClient } from '../../api/client.js';
import { normalizeCollection } from '../../models/pagination.js';
import { events } from '../../utils/events.js';

export default defineComponent({
    name: 'RecordDetail',

    components: {
        Modal,
        LoadingSpinner,
        Pagination,
        DataTable,
        HoldsTable,
        ItemEditForm,
        CopiesList,
        RecordDeleteDialog,
        BibliographicFields,
        CoverPickerModal
    },

    props: {
        recordId: {
            type: Number,
            default: null
        },
        record: {
            type: Object,
            default: null
        },
        show: {
            type: Boolean,
            default: false
        },
        initialMode: {
            type: String,
            default: 'view'
        },
        settings: {
            type: Object,
            default: null
        }
    },

    emits: ['close', 'update:show', 'saved', 'deleted', 'quick-return', 'view-borrower', 'enrich-notice'],

    setup(props, { emit }) {
        const { t, locale } = useI18n();
        const router = useRouter();
        const { closeRecord } = useGlobalModal();
        const { settings: globalSettings } = useAppState();
        const settingsValue = computed(() => props.settings || globalSettings.value);
        const { getShelfBadge, getCoteBadge } = useItemBadge(settingsValue);
        const { handleError, handleValidationError } = useErrorHandler(t);
        const recordConstraints = useRequestConstraints(
            'PATCH',
            () => `/catalog/records/${record.value?.id || props.recordId || ''}`
        );
        const { success } = useNotification();

        const record = ref(null);
        const items = ref([]);
        const holds = ref([]);
        const loading = ref(false);
        const loadError = ref('');
        const itemsLoadError = ref('');
        const holdsLoadError = ref('');
        const activeTab = ref('items');
        const coverLoadFailed = ref(false);

        // Edit mode state
        const isEditMode = ref(props.initialMode === 'edit');
        const selectedCover = ref(null);
        const coverPickerOpen = ref(false);
        const isSavingCover = ref(false);
        const hasCoverIsbn = computed(() => Boolean(record.value?.isbn_value || record.value?.isbn));
        const canEditCover = computed(() => isEditMode.value && hasCoverIsbn.value);
        const canLoadMissingCover = computed(() => Boolean(
            !isEditMode.value && !record.value?.cover_image && hasCoverIsbn.value
        ));
        const canOpenCoverPicker = computed(() => (
            canEditCover.value || canLoadMissingCover.value
        ));
        const coverPreviewUrl = computed(() => {
            if (selectedCover.value?.cover_url) return selectedCover.value.cover_url;
            return record.value?.cover_image ? `/covers/${record.value.cover_image}` : '';
        });
        const coverAttribution = computed(() => {
            if (selectedCover.value?.source !== 'bnf') return '';
            const date = selectedCover.value.retrieved_at
                ? new Date(selectedCover.value.retrieved_at)
                : new Date();
            return t('cataloging.bnf_cover_attribution', {
                date: new Intl.DateTimeFormat(locale.value || undefined, { dateStyle: 'medium' }).format(date)
            });
        });
        const externalReferenceLinks = computed(() => (record.value?.external_links || '')
            .split(/\r?\n/)
            .map(value => value.trim())
            .filter(value => {
                try {
                    return ['http:', 'https:'].includes(new URL(value).protocol);
                } catch {
                    return false;
                }
            }));
        const externalReferenceLabel = value => {
            const host = new URL(value).hostname.toLowerCase();
            if (host === 'catalogue.bnf.fr') return t('catalog.notice_enrichment.providers.bnf');
            if (host === 'sudoc.fr' || host === 'www.sudoc.fr') {
                return t('catalog.notice_enrichment.providers.sudoc');
            }
            if (host === 'portal.issn.org') {
                return t('catalog.notice_enrichment.providers.issn_portal');
            }
            if (host === 'wikidata.org' || host.endsWith('.wikidata.org')) {
                return t('catalog.notice_enrichment.providers.wikidata');
            }
            return host.replace(/^www\./, '');
        };
        const openCoverPicker = () => {
            if (canOpenCoverPicker.value && !isSavingCover.value) coverPickerOpen.value = true;
        };
        const applyCoverSelection = async selection => {
            coverPickerOpen.value = false;
            coverLoadFailed.value = false;

            if (isEditMode.value) {
                selectedCover.value = selection;
                return;
            }
            if (!canLoadMissingCover.value || isSavingCover.value) return;

            isSavingCover.value = true;
            try {
                const updatedRecord = await apiClient.patch(`/catalog/records/${record.value.id}`, {
                    cover_selection: selection
                });
                record.value = updatedRecord;
                initForm(updatedRecord);
                selectedCover.value = null;
                coverLoadFailed.value = false;
                emit('saved', updatedRecord);
                events.emit('catalog:refresh');
                success(t('cataloging.cover_saved_success'));
            } catch (error) {
                handleError(error, { fallbackMessage: t('cataloging.cover_save_failed') });
            } finally {
                isSavingCover.value = false;
            }
        };

        const applyEnrichedValues = values => {
            if (!record.value || !values) return;
            const listFields = ['authors', 'illustrators', 'keywords'];
            const numberFields = ['page_count', 'publication_year'];
            const toFormValue = (field, value) => {
                if (listFields.includes(field)) return Array.isArray(value) ? value : [];
                if (field === 'has_illustrations') return Boolean(value);
                if (numberFields.includes(field)) return value || null;
                return value || '';
            };
            const sameValue = (left, right) => JSON.stringify(left) === JSON.stringify(right);

            Object.entries(values).forEach(([field, value]) => {
                if (!(field in formData.value)) return;
                const formIsUnchanged = sameValue(
                    formData.value[field],
                    toFormValue(field, record.value[field])
                );
                if (formIsUnchanged) formData.value[field] = toFormValue(field, value);
                record.value[field] = value;
            });
        };

        // Form data (all 23 editable fields from BibliographicRecordUpdate)
        const formData = ref({
            isbn: '',
            title: '',
            subtitle: '',
            authors: [],
            illustrators: [],
            publisher: '',
            publication_year: null,
            collection: '',
            series_number: '',
            level: '',
            medium_type: '',
            target_audience: '',
            language: '',
            country_code: '',
            binding_type: '',
            page_count: null,
            has_illustrations: false,
            dimensions: '',
            physical_size: '',
            keywords: [],
            description: ''
        });

        const errors = ref({});
        const isSubmitting = ref(false);

        // ItemEditForm / Item Delete states
        const showItemEditModal = ref(false);
        const editingItem = ref(null);
        const showDeleteDialog = ref(false); // for entire record deletion

        // Hold/reservation state
        const reserveBorrowerQuery = ref('');
        const reserveBorrowerResults = ref([]);
        const reserveBorrowerSearchLoading = ref(false);
        const reserveLoading = ref(false);
        const reserveMessage = ref(null); // { type: 'danger', text: '' }
        let reserveBorrowerSearchController = null;

        // Item history tab state
        const itemHistoryItems = ref([]);
        const itemHistoryPagination = ref(null);
        const itemCurrentLoan = ref(null);
        const itemHistoryLoading = ref(false);
        const itemHistoryError = ref('');
        const itemHistoryLoaded = ref(false);
        const itemHistoryPage = ref(1);
        const itemHistoryDateFrom = ref('');
        const itemHistoryDateTo = ref('');

        const initForm = (newRecord) => {
            if (!newRecord) return;
            formData.value = {
                isbn: newRecord.isbn_value || '',
                title: newRecord.title || '',
                subtitle: newRecord.subtitle || '',
                authors: Array.isArray(newRecord.authors) ? newRecord.authors : [],
                illustrators: Array.isArray(newRecord.illustrators) ? newRecord.illustrators : [],
                publisher: newRecord.publisher || '',
                publication_year: newRecord.publication_year || null,
                collection: newRecord.collection || '',
                series_number: newRecord.series_number || '',
                level: newRecord.level || '',
                medium_type: newRecord.medium_type || '',
                target_audience: newRecord.target_audience || '',
                language: newRecord.language || '',
                country_code: newRecord.country_code || '',
                binding_type: newRecord.binding_type || '',
                page_count: newRecord.page_count || null,
                has_illustrations: newRecord.has_illustrations || false,
                dimensions: newRecord.dimensions || '',
                physical_size: newRecord.physical_size || '',
                keywords: Array.isArray(newRecord.keywords) ? newRecord.keywords : [],
                description: newRecord.description || ''
            };
            errors.value = {};
        };

        const loadRecord = async (recId) => {
            try {
                loading.value = true;
                loadError.value = '';
                itemsLoadError.value = '';
                holdsLoadError.value = '';
                coverLoadFailed.value = false;
                selectedCover.value = null;
                itemHistoryLoaded.value = false;
                itemHistoryError.value = '';
                itemHistoryItems.value = [];
                itemHistoryPagination.value = null;
                itemCurrentLoan.value = null;

                // Load record details
                const recData = await apiClient.get(`/catalog/bibliographic/${recId}`);
                record.value = recData;
                initForm(recData);

                // Load items for this record
                await loadRecordItems(recId);

                // Load active holds for this record
                try {
                    holds.value = await apiClient.get(`/holds/bibliographic/${recId}`);
                    holdsLoadError.value = '';
                } catch (error) {
                    holdsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
                }

            } catch (error) {
                console.error('Error loading record:', error);
                loadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
                record.value = null;
                items.value = [];
                holds.value = [];
            } finally {
                loading.value = false;
            }
        };

        const loadRecordItems = async (recId) => {
            itemsLoadError.value = '';
            try {
                const itemsData = await apiClient.get(`/catalog/bibliographic/${recId}/items`);
                const rawItems = Array.isArray(itemsData)
                    ? itemsData
                    : (Array.isArray(itemsData?.items) ? itemsData.items : []);
                if (isPeriodicalRecord(record.value)) {
                    rawItems.sort((a, b) => {
                        const na = parseInt(a.call_number);
                        const nb = parseInt(b.call_number);
                        if (!isNaN(na) && !isNaN(nb)) return nb - na;
                        if (!isNaN(na)) return -1;
                        if (!isNaN(nb)) return 1;
                        return (b.call_number || '').localeCompare(a.call_number || '');
                    });
                }
                items.value = rawItems;
            } catch (error) {
                console.error('Error loading record items:', error);
                itemsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
            }
        };

        // Watch for initialMode or show changes to reset edit mode
        watch(
            () => [props.initialMode, props.show],
            ([newMode, newShow]) => {
                if (newShow) {
                    isEditMode.value = newMode === 'edit';
                }
            },
            { immediate: true }
        );

        // Watch for recordId, record and show changes to load data
        watch(
            () => [props.recordId, props.show, props.record],
            async ([newId, newShow, newRecord], oldValues = []) => {
                const [oldId] = oldValues;
                if (newId !== oldId) {
                    reserveBorrowerSearchController?.abort();
                    reserveBorrowerSearchController = null;
                    reserveBorrowerQuery.value = '';
                    reserveBorrowerResults.value = [];
                    reserveBorrowerSearchLoading.value = false;
                    reserveMessage.value = null;
                    holdsLoadError.value = '';
                }
                if (newShow) {
                    if (newRecord) {
                        record.value = newRecord;
                        initForm(newRecord);
                    }
                    if (newId) {
                        await loadRecord(newId);
                    }
                }
            },
            { immediate: true }
        );

        const reloadAllData = async () => {
            if (record.value && record.value.id) {
                await loadRecordItems(record.value.id);
                if (activeTab.value === 'holds') {
                    try {
                        holds.value = await apiClient.get(`/holds/bibliographic/${record.value.id}`);
                        holdsLoadError.value = '';
                    } catch (error) {
                        holdsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
                    }
                }
                if (activeTab.value === 'history' && itemHistoryLoaded.value) {
                    await loadItemHistory();
                }
            }
        };

        // Kept as a small compatibility helper for consumers of RecordDetail;
        // the rendered copy list uses the shared presentation helper directly.
        const getStatusBadge = (item) => getItemStatusBadge(t, item.status);

        const formatDate = (dateStr) => formatCivilDate(dateStr, locale.value);

        const handleQuickReturn = (itemId) => {
            emit('quick-return', itemId);
        };

        // Reuse the normal checkout page and carry the selected copy as
        // context. The librarian still selects the borrower there.
        const checkoutItem = (item) => {
            if (!item?.item_id) return;
            handleClose();
            router.push({
                name: 'checkout',
                query: { item_id: String(item.item_id) }
            });
        };

        const fetchBorrowers = async (query, signal) => {
            const data = await apiClient.get(
                '/borrowers',
                { q: query, limit: 10 },
                { signal, skipGlobalLoading: true }
            );
            const normalized = normalizeCollection(data);
            return normalized.items;
        };

        const searchBorrowersForHold = async () => {
            reserveBorrowerSearchController?.abort();
            reserveBorrowerSearchController = null;
            reserveBorrowerResults.value = [];
            reserveMessage.value = null;

            const query = reserveBorrowerQuery.value.trim();
            if (!query) {
                reserveBorrowerSearchLoading.value = false;
                return;
            }

            const controller = new AbortController();
            reserveBorrowerSearchController = controller;
            reserveBorrowerSearchLoading.value = true;
            try {
                reserveBorrowerResults.value = await fetchBorrowers(query, controller.signal);
            } catch (error) {
                if (!controller.signal.aborted) {
                    reserveMessage.value = {
                        type: 'danger',
                        text: getLocalizedErrorMessage(error, t, 'errors.generic')
                    };
                }
            } finally {
                if (reserveBorrowerSearchController === controller) {
                    reserveBorrowerSearchController = null;
                    reserveBorrowerSearchLoading.value = false;
                }
            }
        };

        const createHold = async (borrower) => {
            if (!borrower) return;
            reserveBorrowerSearchController?.abort();
            reserveBorrowerSearchController = null;
            reserveBorrowerSearchLoading.value = false;
            reserveBorrowerResults.value = [];
            reserveLoading.value = true;
            reserveMessage.value = null;
            try {
                await apiClient.post('/holds', {
                    borrower_id: borrower.id,
                    bibliographic_record_id: record.value.id,
                    created_by: 'web-ui'
                });
                success(t('holds.hold_created_for', {
                    title: record.value.title,
                    name: `${borrower.first_name} ${borrower.last_name}`
                }));
                reserveBorrowerQuery.value = '';
                try {
                    holds.value = await apiClient.get(`/holds/bibliographic/${record.value.id}`);
                } catch (error) {
                    holdsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
                }
            } catch (err) {
                reserveMessage.value = {
                    type: 'danger',
                    text: getLocalizedErrorMessage(err, t, 'errors.generic', {
                        borrower_blocked: 'holds.error_blocked'
                    })
                };
            } finally {
                reserveLoading.value = false;
            }
        };

        onBeforeUnmount(() => reserveBorrowerSearchController?.abort());

        const loadItemHistory = async () => {
            const firstItem = items.value[0];
            if (!firstItem) return;
            itemHistoryLoading.value = true;
            itemHistoryError.value = '';
            try {
                const params = {
                    page: itemHistoryPage.value,
                    page_size: 20,
                };
                if (itemHistoryDateFrom.value) params.date_from = itemHistoryDateFrom.value;
                if (itemHistoryDateTo.value) params.date_to = itemHistoryDateTo.value;
                const data = await apiClient.get(`/circulation/item/${firstItem.item_id}/history`, params);
                itemHistoryItems.value = data.history || [];
                itemHistoryPagination.value = data.pagination || null;
                itemCurrentLoan.value = data.current_loan || null;
                itemHistoryLoaded.value = true;
            } catch (error) {
                itemHistoryItems.value = [];
                itemHistoryPagination.value = null;
                itemCurrentLoan.value = null;
                itemHistoryError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
            } finally {
                itemHistoryLoading.value = false;
            }
        };

        const applyItemHistoryFilter = () => {
            itemHistoryPage.value = 1;
            loadItemHistory();
        };

        const clearItemHistoryFilter = () => {
            itemHistoryDateFrom.value = '';
            itemHistoryDateTo.value = '';
            itemHistoryPage.value = 1;
            loadItemHistory();
        };

        const onItemHistoryPageChange = (page) => {
            itemHistoryPage.value = page;
            loadItemHistory();
        };

        watch(activeTab, (tab) => {
            if (tab === 'history' && !itemHistoryLoaded.value) {
                itemHistoryPage.value = 1;
                loadItemHistory();
            }
        });

        const handleClose = () => {
            emit('close');
            emit('update:show', false);
        };

        const addItem = () => {
            const recordId = record.value?.id || props.recordId;
            if (!recordId) return;

            closeRecord();
            router.push({
                name: 'cataloging',
                query: { record_id: String(recordId) }
            });
        };

        const viewBorrower = (borrowerId) => {
            emit('view-borrower', borrowerId);
        };

        const handleCancelEdit = () => {
            selectedCover.value = null;
            coverPickerOpen.value = false;
            if (props.initialMode === 'edit') {
                handleClose();
            } else {
                isEditMode.value = false;
                if (record.value) {
                    initForm(record.value);
                }
            }
        };

        const handleEditItem = (item) => {
            editingItem.value = item;
            showItemEditModal.value = true;
        };

        const handleItemSaved = (updatedItem) => {
            reloadAllData();
            showItemEditModal.value = false;
            editingItem.value = null;
        };

        // These helpers remain exposed for existing callers/tests while the
        // shared CopiesList owns the actual copy-row rendering.
        const getConditionLabel = (condition) => getItemConditionLabel(t, condition);

        const getStatusLabel = (status) => getItemStatusBadge(t, status).text;

        const handleDeleteItem = async (item) => {
            if (!confirm(t('admin.confirm_delete_item', { item_id: item.item_id }) || `Delete item ${item.item_id}?`)) {
                return;
            }

            try {
                await apiClient.delete(`/catalog/items/${item.item_id}`);
                reloadAllData();
                events.emit('catalog:refresh');
            } catch (error) {
                console.error('Error deleting item:', error);
                handleError(error);
            }
        };

        const validateForm = () => {
            const newErrors = {};
            if (!formData.value.title || formData.value.title.trim() === '') {
                newErrors.title = t('errors.required_field');
            }
            if (formData.value.publication_year) {
                const year = parseInt(formData.value.publication_year);
                if (isNaN(year) || year < 1000 || year > 2100) {
                    newErrors.publication_year = t('errors.invalid_year_range');
                }
            }
            if (formData.value.page_count && formData.value.page_count < 0) {
                newErrors.page_count = t('errors.must_be_positive');
            }
            errors.value = newErrors;
            return Object.keys(newErrors).length === 0;
        };

        const handleSubmit = async () => {
            if (!validateForm()) {
                return;
            }
            isSubmitting.value = true;
            errors.value = {};

            try {
                const payload = {};
                Object.entries(formData.value).forEach(([key, value]) => {
                    if (value === '' || value === null) {
                        payload[key] = null;
                    } else if (key === 'publication_year' || key === 'page_count') {
                        payload[key] = value ? parseInt(value) : null;
                    } else {
                        payload[key] = value;
                    }
                });
                if (selectedCover.value) payload.cover_selection = selectedCover.value;

                const validation = await recordConstraints.validatePayload(payload);
                if (!validation.valid) {
                    errors.value = reportConstraintErrors(validation, t);
                    return;
                }

                const updatedRecord = await apiClient.patch(`/catalog/records/${record.value.id}`, payload);
                record.value = updatedRecord;
                selectedCover.value = null;
                coverLoadFailed.value = false;
                emit('saved', updatedRecord);
                events.emit('catalog:refresh');

                if (props.initialMode === 'edit') {
                    handleClose();
                } else {
                    isEditMode.value = false;
                }
            } catch (error) {
                console.error('Error updating record:', error);
                if (error.name === 'RequestConstraintError') {
                    errors.value.general = constraintUnavailableMessage(t);
                    return;
                }
                const validationErrors = handleValidationError(error);
                if (Object.keys(validationErrors).length > 0) {
                    errors.value = { ...errors.value, ...validationErrors };
                } else {
                    errors.value.general = getLocalizedErrorMessage(
                        error,
                        t,
                        error.statusCode === 400 ? 'errors.validation_failed' : 'errors.unknown_error'
                    );
                }
            } finally {
                isSubmitting.value = false;
            }
        };

        const handleDeleteClick = () => {
            showDeleteDialog.value = true;
        };

        const handleDeleteConfirm = async (recordIdValue) => {
            try {
                await apiClient.delete(`/catalog/records/${recordIdValue}`);

                showDeleteDialog.value = false;
                emit('deleted', recordIdValue);
                handleClose();
                events.emit('catalog:refresh');
            } catch (error) {
                console.error('Error deleting record:', error);
                errors.value.general = getLocalizedErrorMessage(error, t, 'errors.generic');
                showDeleteDialog.value = false;
            }
        };

        return {
            record,
            items,
            holds,
            loading,
            loadError,
            itemsLoadError,
            holdsLoadError,
            coverLoadFailed,
            activeTab,
            reserveBorrowerQuery,
            reserveBorrowerResults,
            reserveBorrowerSearchLoading,
            reserveLoading,
            reserveMessage,
            itemHistoryItems,
            itemHistoryPagination,
            itemCurrentLoan,
            itemHistoryLoading,
            itemHistoryError,
            itemHistoryDateFrom,
            itemHistoryDateTo,
            getStatusBadge,
            formatDate,
            handleQuickReturn,
            checkoutItem,
            handleClose,
            addItem,
            viewBorrower,
            fetchBorrowers,
            searchBorrowersForHold,
            createHold,
            applyItemHistoryFilter,
            clearItemHistoryFilter,
            onItemHistoryPageChange,
            settingsValue,
            fieldMaxLength: recordConstraints.fieldMaxLength,
            getShelfBadge,
            getCoteBadge,
            t,

            // Edit Mode
            isEditMode,
            formData,
            errors,
            isSubmitting,
            handleCancelEdit,
            handleEditItem,
            handleItemSaved,
            getConditionLabel,
            getStatusLabel,
            handleDeleteItem,
            handleSubmit,
            handleDeleteClick,
            handleDeleteConfirm,
            showItemEditModal,
            editingItem,
            showDeleteDialog,
            isPeriodicalRecord: computed(() => isPeriodicalRecord(record.value)),
            selectedCover,
            coverPickerOpen,
            canEditCover,
            canLoadMissingCover,
            canOpenCoverPicker,
            isSavingCover,
            coverPreviewUrl,
            coverAttribution,
            externalReferenceLinks,
            externalReferenceLabel,
            openCoverPicker,
            applyCoverSelection,
            applyEnrichedValues
        };
    },

    template: `
        <modal :show="show" size="xl" scrollable @close="handleClose">
            <template #header>
                <h5 class="modal-title mb-0">
                    <i class="bi bi-book me-2"></i>
                    {{ isEditMode ? t('admin.edit_record') : (record ? record.title : t('catalog.title')) }}
                </h5>
            </template>

            <loading-spinner v-if="loading" />
            <div v-else-if="loadError" class="alert alert-danger" data-testid="record-load-error">
                {{ loadError }}
            </div>

            <div v-else-if="record">
                <!-- General Error (only relevant in edit mode) -->
                <div v-if="isEditMode && errors.general" class="alert alert-danger mb-3" data-testid="general-error">
                  <i class="bi bi-exclamation-triangle-fill me-2"></i>
                  {{ errors.general }}
                </div>

                <div class="row">
                    <!-- Left Column: unified bibliographic fields (label left / control right) -->
                    <div class="col-md-8">
                        <form @submit.prevent="handleSubmit">
                          <bibliographic-fields
                            v-model="formData"
                            :edit-mode="isEditMode"
                            :errors="errors"
                            :field-max-length="fieldMaxLength"
                            :settings="settingsValue"
                            :hide-series-number="isPeriodicalRecord"
                          />
                        </form>
                    </div>

                    <!-- Right Column: Cover & Quick Actions -->
                    <div class="col-md-4">
                        <div class="card bg-light position-sticky" style="top: 1rem;">
                            <div class="card-body text-center">
                                <div class="mb-3"
                                    :role="canOpenCoverPicker ? 'button' : null"
                                    :tabindex="canOpenCoverPicker ? 0 : null"
                                    :aria-label="canOpenCoverPicker ? t('cataloging.choose_cover_title') : null"
                                    :aria-haspopup="canOpenCoverPicker ? 'dialog' : null"
                                    :title="canOpenCoverPicker
                                        ? t('cataloging.choose_cover_help')
                                        : (!isEditMode && record.cover_image ? t('cataloging.edit_cover_prompt') : null)"
                                    :style="canOpenCoverPicker ? { cursor: 'pointer' } : null"
                                    data-testid="record-detail-cover-trigger"
                                    @click="openCoverPicker"
                                    @keydown.enter.prevent="openCoverPicker"
                                    @keydown.space.prevent="openCoverPicker">
                                    <img
                                        v-if="coverPreviewUrl && !coverLoadFailed"
                                        :src="coverPreviewUrl"
                                        :alt="record.title"
                                        class="img-fluid rounded shadow-sm"
                                        style="max-height: 200px; object-fit: contain;"
                                        @error="coverLoadFailed = true"
                                    />
                                    <i v-else class="bi bi-book display-4 text-muted"></i>
                                </div>
                                <div v-if="isSavingCover" class="small text-muted mb-2" role="status"
                                    data-testid="saving-cover-status">
                                    <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                                    {{ t('cataloging.cover_saving') }}
                                </div>
                                <div v-if="coverAttribution" class="small text-muted mb-3"
                                    data-testid="record-detail-bnf-cover-attribution">
                                    {{ coverAttribution }}
                                </div>
                                <div v-if="externalReferenceLinks.length" class="mt-2 mb-3"
                                    data-testid="record-reference-links">
                                    <ul class="list-unstyled mb-0 d-flex flex-wrap justify-content-center gap-2">
                                        <li v-for="url in externalReferenceLinks" :key="url"
                                            class="d-inline-flex align-items-center">
                                            <a :href="url"
                                                class="btn btn-sm btn-outline-primary rounded-pill text-break"
                                                target="_blank" rel="noopener noreferrer">
                                                <i class="bi bi-journal-bookmark me-1" aria-hidden="true"></i>
                                                {{ externalReferenceLabel(url) }}
                                                <i class="bi bi-box-arrow-up-right ms-1" aria-hidden="true"></i>
                                            </a>
                                        </li>
                                    </ul>
                                </div>
                                <h6>{{ t('catalog.total_copies') }}</h6>
                                <h2 class="mb-0">{{ items.length }}</h2>
                                <small class="text-muted">
                                    {{ items.filter(i => i.status === 'available').length }} {{ t('catalog.available').toLowerCase() }}
                                </small>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Tabs (Copies, Holds, History) -->
                <div class="mt-4">
                    <ul class="nav nav-tabs mb-3">
                        <li class="nav-item">
                            <a
                                class="nav-link"
                                :class="{ active: activeTab === 'items' }"
                                @click.prevent="activeTab = 'items'"
                                href="#"
                            >
                                <i class="bi bi-list-ul"></i>
                                {{ t('catalog.copies') }}
                                <span class="badge bg-primary ms-1">{{ items.length }}</span>
                            </a>
                        </li>
                        <li class="nav-item" v-if="!isEditMode">
                            <a
                                class="nav-link"
                                :class="{ active: activeTab === 'holds' }"
                                @click.prevent="activeTab = 'holds'"
                                href="#"
                            >
                                <i class="bi bi-bookmark-fill"></i>
                                {{ t('holds.title') }}
                                <span v-if="holds.length > 0" class="badge bg-secondary ms-1">{{ holds.length }}</span>
                            </a>
                        </li>
                        <li class="nav-item" v-if="!isEditMode">
                            <a
                                class="nav-link"
                                :class="{ active: activeTab === 'history' }"
                                @click.prevent="activeTab = 'history'"
                                href="#"
                            >
                                <i class="bi bi-clock-history"></i>
                                {{ t('catalog.circulation_history') }}
                            </a>
                        </li>
                    </ul>

                    <!-- Items Tab: shared with the cataloging copy workflow so
                         copy navigation and status presentation stay consistent. -->
                    <div v-if="activeTab === 'items'">
                        <div v-if="itemsLoadError" class="alert alert-danger" data-testid="items-load-error">
                            {{ itemsLoadError }}
                        </div>
                        <copies-list
                            :items="items"
                            :settings="settingsValue"
                            :periodical="isPeriodicalRecord"
                            :editable="isEditMode"
                            :allow-delete="isEditMode"
                            :show-current-loan="!isEditMode"
                            :show-condition="isEditMode"
                            :show-quick-return="!isEditMode"
                            :show-checkout="!isEditMode"
                            :format-date="formatDate"
                            @edit="handleEditItem"
                            @delete="handleDeleteItem"
                            @quick-return="handleQuickReturn"
                            @checkout="checkoutItem"
                            @view-borrower="viewBorrower"
                        />
                    </div>

                    <!-- Holds Tab -->
                    <div v-if="!isEditMode && activeTab === 'holds'">
                        <input
                            type="text"
                            class="form-control mb-2"
                            data-testid="record-detail-borrower-search"
                            :placeholder="t('holds.search_borrower_placeholder')"
                            v-model="reserveBorrowerQuery"
                            :disabled="reserveLoading"
                            autocomplete="off"
                            @input="searchBorrowersForHold"
                        >
                        <div v-if="reserveMessage" class="alert alert-danger py-1 mb-2 small">
                            {{ reserveMessage.text }}
                        </div>
                        <div v-if="reserveBorrowerSearchLoading" class="text-muted small mb-2">
                            {{ t('common.loading') }}
                        </div>
                        <div v-if="reserveBorrowerResults.length > 0" class="list-group list-group-flush mb-2" style="max-height:200px;overflow-y:auto">
                            <button
                                type="button"
                                v-for="borrower in reserveBorrowerResults"
                                :key="borrower.id"
                                class="list-group-item list-group-item-action d-flex justify-content-between align-items-center py-1 px-2 text-start"
                                :data-testid="'record-detail-reserve-borrower-' + borrower.id"
                                :disabled="reserveLoading"
                                @click="createHold(borrower)"
                            >
                                <div>
                                    <div class="fw-bold small">{{ borrower.borrower_id }} - {{ borrower.first_name }} {{ borrower.last_name }}</div>
                                    <small class="text-muted">{{ borrower.class_name || '' }}</small>
                                    <span v-if="borrower.blocked" class="badge bg-danger ms-2">{{ t('circulation.status_blocked') }}</span>
                                    <span v-if="borrower.has_overdue" class="badge bg-warning text-dark ms-2">{{ t('circulation.overdue') }}</span>
                                </div>
                            </button>
                        </div>
                        <div v-else-if="reserveBorrowerQuery.trim() && !reserveBorrowerSearchLoading && !reserveMessage" class="text-muted small mb-2">
                            {{ t('holds.search_no_results') }}
                        </div>
                        <div v-if="holdsLoadError" class="alert alert-danger" data-testid="holds-load-error">
                            {{ holdsLoadError }}
                        </div>
                        <div v-else>
                            <holds-table
                                :holds="holds"
                                mode="record"
                                :format-date="formatDate"
                                @view="viewBorrower"
                            />
                        </div>
                    </div>

                    <!-- History Tab -->
                    <div v-if="!isEditMode && activeTab === 'history'">
                        <div v-if="itemCurrentLoan" class="alert alert-info mb-3">
                            <i class="bi bi-book me-1"></i>
                            {{ t('circulation.currently_on_loan_to', { name: itemCurrentLoan.borrower_name }) }}
                            &mdash; {{ t('circulation.due_date') }}: {{ formatDate(itemCurrentLoan.due_date) }}
                        </div>

                        <div class="d-flex align-items-center gap-2 mb-3 flex-wrap">
                            <label class="form-label mb-0 small text-muted">{{ t('circulation.date_from') }}</label>
                            <input type="date" class="form-control form-control-sm w-auto" v-model="itemHistoryDateFrom" />
                            <label class="form-label mb-0 small text-muted">{{ t('circulation.date_to') }}</label>
                            <input type="date" class="form-control form-control-sm w-auto" v-model="itemHistoryDateTo" />
                            <button class="btn btn-sm btn-primary" @click="applyItemHistoryFilter">{{ t('circulation.apply_date_filter') }}</button>
                            <button class="btn btn-sm btn-outline-secondary" @click="clearItemHistoryFilter">{{ t('circulation.clear_date_filter') }}</button>
                        </div>

                        <div v-if="itemHistoryLoading" class="text-center py-3">
                            <div class="spinner-border spinner-border-sm text-primary" role="status"></div>
                        </div>

                        <div v-else-if="itemHistoryError" class="alert alert-danger py-1 small">
                            {{ itemHistoryError }}
                        </div>
                        <div v-else-if="itemHistoryItems.length === 0" class="text-muted small">
                            <span v-if="itemHistoryDateFrom || itemHistoryDateTo">{{ t('circulation.no_history_for_period') }}</span>
                            <span v-else>{{ t('circulation.no_history') }}</span>
                        </div>

                        <div v-else class="table-responsive">
                            <data-table
                                :columns="[
                                    { key: 'borrower_name', label: t('borrowers.name') },
                                    { key: 'checkout_date', label: t('circulation.checkout_date') },
                                    { key: 'return_date', label: t('circulation.return_date') },
                                    { key: 'status', label: t('catalog.status') },
                                ]"
                                :rows="itemHistoryItems"
                                :row-key="entry => entry.borrower_name + entry.checkout_date"
                                table-class="table-sm"
                                bare
                            >
                                <template #row="{ row: entry }">
                                    <td>
                                        <a
                                            href="#"
                                            @click.prevent="viewBorrower(entry.borrower_id)"
                                            class="link-entity fw-bold"
                                        >{{ entry.borrower_name }}</a>
                                    </td>
                                    <td>{{ formatDate(entry.checkout_date) }}</td>
                                    <td>{{ formatDate(entry.return_date) }}</td>
                                    <td>
                                        <span v-if="entry.status === 'returned_late'" class="badge bg-warning text-dark">
                                            <i class="bi bi-exclamation-circle"></i>
                                            {{ t('circulation.history_returned_late') }}
                                        </span>
                                        <span v-else class="badge bg-success">
                                            <i class="bi bi-check"></i>
                                            {{ t('circulation.history_returned_on_time') }}
                                        </span>
                                    </td>
                                </template>
                            </data-table>
                        </div>

                        <pagination
                            v-if="itemHistoryPagination && itemHistoryPagination.total_pages > 1"
                            :current-page="itemHistoryPagination.page"
                            :total-pages="itemHistoryPagination.total_pages"
                            :page-size="itemHistoryPagination.page_size"
                            :total-items="itemHistoryPagination.total_items"
                            @page-change="onItemHistoryPageChange"
                        ></pagination>
                    </div>
                </div>
            </div>

            <div v-else class="alert alert-warning mb-0">
                <i class="bi bi-exclamation-triangle me-2"></i>
                Failed to load record details
            </div>

            <template #footer>
                <!-- VIEW MODE FOOTER (Close and Edit buttons next to each other) -->
                <div v-if="!isEditMode" class="d-flex justify-content-end w-100 gap-2">
                    <button type="button" class="btn btn-secondary" @click="handleClose">
                        {{ t('common.close') }}
                    </button>
                    <button type="button" class="btn btn-success" @click="addItem">
                        <i class="bi bi-plus-circle me-1"></i>
                        {{ t('cataloging.add_copy') }}
                    </button>
                    <button type="button" class="btn btn-primary" @click="isEditMode = true">
                        <i class="bi bi-pencil me-1"></i>
                        {{ t('common.edit') }}
                    </button>
                </div>

                <!-- EDIT MODE FOOTER -->
                <div v-else class="d-flex justify-content-between w-100">
                    <button
                      type="button"
                      class="btn btn-danger"
                      data-testid="button-delete"
                      @click="handleDeleteClick"
                      :disabled="isSubmitting"
                    >
                      <i class="bi bi-trash me-1"></i>
                      {{ t('common.delete') }}
                    </button>
                    <div class="d-flex flex-wrap justify-content-end gap-2">
                        <button
                          type="button"
                          class="btn btn-outline-primary"
                          data-testid="button-rerun-enrichment"
                          @click="$emit('enrich-notice', record.id)"
                          :disabled="isSubmitting"
                        >
                          <i class="bi bi-cloud-download me-1"></i>
                          {{ t('catalog.notice_enrichment.rerun_button') }}
                        </button>
                        <button
                          type="button"
                          class="btn btn-secondary"
                          data-testid="button-cancel"
                          @click="handleCancelEdit"
                          :disabled="isSubmitting"
                        >
                          {{ t('common.cancel') }}
                        </button>
                        <button
                          type="button"
                          class="btn btn-primary"
                          @click="handleSubmit"
                          :disabled="isSubmitting"
                        >
                          <span v-if="isSubmitting" class="spinner-border spinner-border-sm me-2" data-testid="saving-spinner"></span>
                          {{ isSubmitting ? t('common.saving') : t('common.save') }}
                        </button>
                    </div>
                </div>
            </template>
        </modal>

        <cover-picker-modal
            v-if="coverPickerOpen && record"
            :open="coverPickerOpen"
            :record-id="record.id"
            @close="coverPickerOpen = false"
            @select="applyCoverSelection"
        />

        <!-- Item Edit Modal -->
        <item-edit-form
          v-if="editingItem"
          :show="showItemEditModal"
          :item="editingItem"
          :record="record"
          :settings="settingsValue"
          @update:show="showItemEditModal = $event"
          @saved="handleItemSaved"
        />

        <!-- Record Delete Dialog -->
        <record-delete-dialog
          v-if="record && showDeleteDialog"
          :show="showDeleteDialog"
          :record-data="{ id: record.id, title: record.title, authors: record.authors, isbn: record.isbn, isbn_value: record.isbn_value, items: items }"
          @close="showDeleteDialog = false"
          @confirm="handleDeleteConfirm"
        />
    `
});
