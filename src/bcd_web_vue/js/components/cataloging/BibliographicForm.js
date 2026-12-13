/**
 * Bibliographic Form Component
 * Form for creating/editing bibliographic records with BNF auto-fill
 */

const { defineComponent, ref, reactive, watch, computed, onMounted } = Vue;
const { useI18n } = VueI18n;
import BibliographicFields from '../catalog/BibliographicFields.js';
import CoverPickerModal from './CoverPickerModal.js';
import { apiClient } from '../../api/client.js';
import { useAppState } from '../../composables/useAppState.js';
import { parseCsv } from '../../utils/domain.js';
import { useNotification } from '../../composables/useNotification.js';
import { useErrorHandler } from '../../composables/useErrorHandler.js';
import {
    constraintUnavailableMessage,
    reportConstraintErrors,
    useRequestConstraints
} from '../../composables/useRequestConstraints.js';

export default defineComponent({
    name: 'BibliographicForm',
    components: { BibliographicFields, CoverPickerModal },

    props: {
        bnfData: {
            type: Object,
            default: null
        },
        isbn: {
            type: String,
            default: ''
        },
        originalInput: {
            type: String,
            default: ''
        },
        inputType: {
            type: String,
            default: 'text'
        },
        initialTitle: {
            type: String,
            default: ''
        },
        existingRecord: {
            type: Object,
            default: null
        },
        sessionKey: { type: Number, default: 0 },
        showCompare: { type: Boolean, default: false }
    },

    emits: ['record-created', 'cancel', 'compare'],

    setup(props, { emit }) {
        const { t, locale } = useI18n();
        const { settings } = useAppState();
        const { success, error: showError } = useNotification();
        const { handleError } = useErrorHandler(t);
        const createConstraints = useRequestConstraints('POST', '/catalog/bibliographic');
        const updateConstraints = useRequestConstraints(
            'PATCH',
            () => `/catalog/records/${props.existingRecord?.id || props.existingRecord?.record_id || ''}`
        );
        const constraintErrors = ref({});
        const activeConstraints = () => props.existingRecord ? updateConstraints : createConstraints;
        const fieldMaxLength = field => activeConstraints().fieldMaxLength(field);

        // Form state: one factory keeps initial values and workflow resets in sync.
        const createInitialFormData = () => ({
            isbn: '',
            title: '',
            subtitle: '',
            authors: [],
            illustrators: [],
            publisher: '',
            publication_year: null,
            collection: '',
            series_number: '',
            language: '',
            country_code: '',
            binding_type: null,
            level: '',
            medium_type: 'Livre',
            target_audience: 'child',
            keywords: [],
            description: '',
            dewey_number: '',
            page_count: null,
            has_illustrations: null,
            dimensions: '',
            physical_size: '',
            cover_image: '',
            external_links: ''
        });
        const formData = reactive(createInitialFormData());
        const selectedCover = ref(null);
        const coverPickerOpen = ref(false);
        const coverAttribution = computed(() => {
            if (selectedCover.value?.source !== 'bnf') return '';
            const date = selectedCover.value.retrieved_at
                ? new Date(selectedCover.value.retrieved_at)
                : new Date();
            return t('cataloging.bnf_cover_attribution', {
                date: new Intl.DateTimeFormat(locale.value || undefined, { dateStyle: 'medium' }).format(date)
            });
        });

        const formBaseline = ref({});
        const cloneFormData = () => Object.fromEntries(Object.entries(formData).map(([field, value]) => [
            field, Array.isArray(value) ? [...value] : value
        ]));
        const getManualEdits = () => Object.fromEntries(
            Object.entries(formData).filter(([field, value]) => {
                const initial = formBaseline.value[field];
                return Array.isArray(value) || Array.isArray(initial)
                    ? JSON.stringify(value) !== JSON.stringify(initial)
                    : value !== initial;
            }).map(([field, value]) => [field, Array.isArray(value) ? [...value] : value])
        );

        // UI state
        const loading = ref(false);
        /**
         * Normalize ISBN (remove dashes and spaces)
         */
        const normalizeISBN = (isbn) => {
            if (!isbn) return '';
            const value = String(isbn).trim();
            const isIssn = value.toLowerCase().startsWith('issn:') || /^\d{4}-?\d{3}[\dXx]$/.test(value.replace(/\s/g, ''));
            const bare = value.replace(/^(isbn:|issn:)/i, '').replace(/[\s-]/g, '');
            if (isIssn && /^\d{8}$/.test(bare)) {
                return `${bare.slice(0, 4)}-${bare.slice(4).toUpperCase()}`;
            }
            return bare;
        };

        const resetFormData = () => Object.assign(formData, createInitialFormData());

        // Reset before every prefill so omitted fields from a new scan can never
        // inherit values left by the previously mounted cataloging form.
        const prefillForm = () => {
            selectedCover.value = null;
            coverPickerOpen.value = false;
            resetFormData();
            if (props.existingRecord) {
                const rec = props.existingRecord;
                formData.isbn = normalizeISBN(rec.isbn_value || rec.isbn || props.isbn);
                formData.title = rec.title || '';
                formData.subtitle = rec.subtitle || '';
                formData.publisher = rec.publisher || '';
                formData.publication_year = rec.publication_year || null;
                formData.collection = rec.collection || '';
                formData.series_number = rec.series_number || '';
                formData.language = rec.language || '';
                formData.country_code = rec.country_code || '';
                formData.binding_type = rec.binding_type || null;
                formData.level = rec.level || '';
                formData.medium_type = rec.medium_type || 'Livre';
                formData.target_audience = rec.target_audience || 'child';
                formData.description = rec.description || '';
                formData.dewey_number = rec.dewey_number || '';
                formData.page_count = rec.page_count || null;
                formData.has_illustrations = rec.has_illustrations ?? false;
                formData.dimensions = rec.dimensions || '';
                formData.physical_size = rec.physical_size || '';
                formData.cover_image = rec.cover_image || '';
                formData.external_links = rec.external_links || '';

                // Handle arrays
                formData.authors = Array.isArray(rec.authors) ? rec.authors : [];
                formData.illustrators = Array.isArray(rec.illustrators) ? rec.illustrators : [];
                formData.keywords = Array.isArray(rec.keywords) ? rec.keywords : [];

            } else if (props.bnfData) {
                const bnf = props.bnfData;
                formData.isbn = normalizeISBN(bnf.isbn || props.isbn);
                formData.title = bnf.title || '';
                formData.subtitle = bnf.subtitle || '';
                formData.publisher = bnf.publisher || '';
                formData.publication_year = bnf.publication_year || null;
                formData.collection = bnf.collection || '';
                formData.series_number = bnf.series_number || '';
                formData.language = bnf.language || '';
                formData.country_code = bnf.country_code || '';
                formData.binding_type = bnf.binding_type || null;
                formData.level = bnf.level || '';
                formData.medium_type = bnf.medium_type || 'Livre';
                formData.target_audience = bnf.target_audience || 'child';
                formData.description = bnf.description || '';
                formData.dewey_number = bnf.dewey_number || '';
                formData.page_count = bnf.page_count || null;
                formData.has_illustrations = bnf.has_illustrations ?? false;
                formData.dimensions = bnf.dimensions || '';
                formData.physical_size = bnf.physical_size || '';
                formData.cover_image = bnf.cover_image || '';
                formData.external_links = bnf.external_links || bnf.reference_url || '';

                // Handle arrays
                formData.authors = bnf.authors || [];
                formData.illustrators = bnf.illustrators || [];
                formData.keywords = bnf.keywords || [];

            } else {
                // Preserve supported identifiers for manual entry.  An
                // unsupported press barcode is shown as a hint only and must
                // never be written to the ISBN field.
                formData.isbn = props.inputType === 'unsupported_barcode'
                    ? '' : normalizeISBN(props.isbn);
                formData.title = props.initialTitle || '';
            }
            formBaseline.value = cloneFormData();
        };

        // Watchers/Lifecycle
        watch(() => props.existingRecord, prefillForm, { immediate: true });
        watch(() => props.bnfData, prefillForm, { immediate: true });
        watch(() => props.sessionKey, prefillForm);
        watch(() => [props.isbn, props.originalInput, props.inputType, props.initialTitle], prefillForm);
        onMounted(prefillForm);

        /**
         * Submit bibliographic record
         */
        const submitRecord = async () => {
            // Validate required fields
            if (!formData.title.trim()) {
                showError(t('cataloging.error_title_required'));
                return;
            }

            try {
                loading.value = true;
                constraintErrors.value = {};

                let record;
                if (props.existingRecord) {
                    const recordId = props.existingRecord.id || props.existingRecord.record_id;
                    const payload = { ...formData };
                    delete payload.cover_image;
                    delete payload.external_links;
                    if (selectedCover.value) payload.cover_selection = selectedCover.value;
                    if (payload.publication_year === '') payload.publication_year = null;
                    if (payload.page_count === '') payload.page_count = null;

                    const validation = await updateConstraints.validatePayload(payload);
                    if (!validation.valid) {
                        constraintErrors.value = reportConstraintErrors(validation, t);
                        return;
                    }

                    record = await apiClient.patch(`/catalog/records/${recordId}`, payload);
                    success(t('cataloging.record_updated', { title: record.title }));
                } else {
                    // Create record via API
                    const validation = await createConstraints.validatePayload(formData);
                    if (!validation.valid) {
                        constraintErrors.value = reportConstraintErrors(validation, t);
                        return;
                    }
                    record = await apiClient.post('/catalog/bibliographic', formData);
                    success(t('cataloging.record_created', { title: record.title }));
                }

                // Emit success with created record
                emit('record-created', record);

            } catch (err) {
                if (err.name === 'RequestConstraintError') {
                    constraintErrors.value = { general: constraintUnavailableMessage(t) };
                } else {
                    handleError(err);
                }
            } finally {
                loading.value = false;
            }
        };

        /**
         * Cancel and reset
         */
        const cancel = () => {
            emit('cancel');
        };

        // Computed
        const isBnfData = computed(() => props.bnfData !== null);
        const lookupSource = computed(() => props.bnfData?._source || 'bnf');
        const coverPreviewUrl = computed(() => {
            if (selectedCover.value?.cover_url) return selectedCover.value.cover_url;
            // Local cover pre-downloaded during lookup (most reliable)
            const coverImage = props.bnfData?.cover_image || props.existingRecord?.cover_image;
            if (coverImage) {
                if (/^(?:https?:|\/)/i.test(coverImage)) return coverImage;
                return `/covers/${coverImage}`;
            }
            // Google Books thumbnail (already fetched)
            const coverUrl = props.bnfData?.cover_url || props.existingRecord?.cover_url;
            if (coverUrl) return coverUrl;
            // Open Library direct URL as last resort
            const isbn = normalizeISBN(formData.isbn || props.isbn);
            if (isbn) return `https://covers.openlibrary.org/b/isbn/${isbn}-M.jpg?default=false`;
            return null;
        });
        const coverPreviewLoaded = ref(false);
        watch(coverPreviewUrl, () => {
            coverPreviewLoaded.value = false;
        });
        const markCoverLoaded = () => {
            coverPreviewLoaded.value = true;
        };
        const openCoverPicker = () => {
            if (props.existingRecord) coverPickerOpen.value = true;
        };
        const applyCoverSelection = selection => {
            selectedCover.value = selection;
            coverPreviewLoaded.value = false;
            coverPickerOpen.value = false;
        };

        const handleCoverError = (event) => {
            const image = event.target;
            const src = image.getAttribute('src') || '';
            const remoteCover = props.bnfData?.cover_url || props.existingRecord?.cover_url;
            coverPreviewLoaded.value = false;
            if (src.includes('/covers/') && remoteCover && src !== remoteCover) {
                image.src = remoteCover;
                return;
            }
            // If local cover failed, try Open Library before giving up
            if (src.includes('/covers/')) {
                const isbn = normalizeISBN(formData.isbn || props.isbn);
                if (isbn) {
                    image.src = `https://covers.openlibrary.org/b/isbn/${isbn}-M.jpg?default=false`;
                    return;
                }
            }
            coverPreviewLoaded.value = false;
        };

        // Reactive wrapper so BibliographicFields v-model can spread-merge updates
        const formDataModel = computed({
            get: () => ({ ...formData }),
            set: (val) => Object.assign(formData, val)
        });

        return {
            formData,
            formDataModel,
            getManualEdits,
            loading,
            settings,
            constraintErrors,
            fieldMaxLength,
            submitRecord,
            cancel,
            isBnfData,
            lookupSource,
            coverPreviewUrl,
            coverPreviewLoaded,
            coverAttribution,
            markCoverLoaded,
            handleCoverError,
            coverPickerOpen,
            openCoverPicker,
            applyCoverSelection,
            existingRecord: computed(() => props.existingRecord)
        };
    },


    template: `
        <div class="bibliographic-form">
            <!-- Unsupported input / preserved scan -->
            <div v-if="!existingRecord && originalInput && inputType === 'unsupported_barcode'" class="alert alert-warning mb-4">
                <strong>{{ $t('cataloging.unsupported_barcode_title') }}</strong>
                <div class="small mt-1">{{ $t('cataloging.original_barcode', { barcode: originalInput }) }}</div>
                <div class="small mt-1">{{ $t('cataloging.original_barcode_not_identifier') }}</div>
            </div>

            <!-- Existing Record Banner -->
            <div v-if="existingRecord" class="alert alert-warning mb-4 d-flex gap-3 align-items-start">
                <div class="flex-grow-1">
                    <h6 class="mb-2">
                        <i class="bi bi-exclamation-triangle"></i>
                        {{ $t('cataloging.editing_existing_record') }}
                    </h6>
                    <p class="mb-0 small">{{ $t('cataloging.editing_existing_record_help') }}</p>
                </div>
            </div>

            <form @submit.prevent="submitRecord">
                <div v-if="constraintErrors.general" class="alert alert-danger" role="alert">
                    {{ constraintErrors.general }}
                </div>
                <bibliographic-fields
                    v-model="formDataModel"
                    :edit-mode="true"
                    :settings="settings"
                    :errors="constraintErrors"
                    :field-max-length="fieldMaxLength"
                    :focus-isbn="true"
                >
                    <template #basic-info-message>
                        <div v-if="isBnfData" class="alert alert-success py-2 mb-3" data-testid="cataloging-source-message">
                            <div class="fw-semibold mb-1">
                                <i class="bi bi-check-circle me-1"></i>
                                {{ $t('cataloging.' + lookupSource + '_data_found') }}
                            </div>
                            <p class="small mb-0">{{ $t('cataloging.' + lookupSource + '_data_help') }}</p>
                        </div>
                    </template>
                    <template #basic-info-aside>
                        <div class="d-flex align-items-start justify-content-lg-end"
                            data-testid="cataloging-cover-preview">
                            <div data-testid="cataloging-cover-frame" style="width:9rem;"
                                :role="existingRecord ? 'button' : null"
                                :tabindex="existingRecord ? 0 : null"
                                :aria-label="existingRecord ? $t('cataloging.choose_cover_title') : null"
                                :aria-haspopup="existingRecord ? 'dialog' : null"
                                :title="existingRecord ? $t('cataloging.choose_cover_help') : null"
                                @click="openCoverPicker"
                                @keydown.enter.prevent="openCoverPicker"
                                @keydown.space.prevent="openCoverPicker">
                                <div class="position-relative overflow-hidden rounded" style="aspect-ratio:3 / 4;">
                                    <div v-if="!coverPreviewLoaded"
                                        class="position-absolute top-0 start-0 w-100 h-100 d-flex flex-column align-items-center justify-content-center gap-2 rounded bg-light text-center text-muted"
                                        data-testid="cataloging-cover-placeholder"
                                        role="img"
                                        :aria-label="$t('cataloging.cover_preview')">
                                        <i class="bi bi-book-half fs-2" aria-hidden="true"></i>
                                        <span class="small">{{ $t('cataloging.cover_preview') }}</span>
                                    </div>
                                    <img v-if="coverPreviewUrl" :src="coverPreviewUrl" alt=""
                                        class="position-absolute top-0 start-0 w-100 h-100 rounded"
                                        :class="{ invisible: !coverPreviewLoaded }"
                                        style="object-fit:contain;"
                                        data-testid="cataloging-cover-image"
                                        @load="markCoverLoaded"
                                        @error="handleCoverError" />
                                </div>
                                <div v-if="coverAttribution" class="small text-muted mt-1"
                                    data-testid="selected-bnf-cover-attribution">
                                    {{ coverAttribution }}
                                </div>
                            </div>
                        </div>
                    </template>
                </bibliographic-fields>

                <div class="position-sticky bottom-0 mt-4 d-flex gap-2 border-top bg-white py-2" style="z-index: 1">
                    <button v-if="showCompare" type="button" class="btn btn-outline-primary me-auto"
                        :disabled="loading" data-testid="return-to-compare" @click="$emit('compare')">
                        <i class="bi bi-arrow-left-right me-2" aria-hidden="true"></i>{{ $t('cataloging.back_to_compare') }}
                    </button>
                    <button type="submit" class="btn btn-primary" :disabled="loading">
                        <span v-if="loading" class="spinner-border spinner-border-sm me-2"></span>
                        <i v-else class="bi bi-save me-2"></i>
                        {{ loading ? $t('common.saving') : $t('cataloging.save_record') }}
                    </button>
                    <button type="button" class="btn btn-secondary" :disabled="loading" @click="cancel">
                        <i class="bi bi-x-circle me-2"></i>
                        {{ $t('common.cancel') }}
                    </button>
                </div>
            </form>
            <cover-picker-modal
                v-if="existingRecord"
                :open="coverPickerOpen"
                :record-id="existingRecord.id || existingRecord.record_id"
                @close="coverPickerOpen = false"
                @select="applyCoverSelection" />
        </div>
    `
});
