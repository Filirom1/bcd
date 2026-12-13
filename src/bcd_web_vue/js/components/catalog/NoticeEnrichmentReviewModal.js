/** Review external document candidates and field provenance before applying a lot. */

const { defineComponent, computed, nextTick, onMounted, onUnmounted, ref, watch } = Vue;
const { useI18n } = VueI18n;
import {
    formatEditableValue,
    resolveNoticeEnrichmentField,
} from '../../utils/noticeEnrichment.js';
import { BINDING_TYPE_VALUES } from '../../utils/domain.js';
import NoticeCandidateOption from './NoticeCandidateOption.js';
import { altHeld } from '../../composables/useKeyboardShortcuts.js';

const PAGE_SIZE = 10;
const CATALOGING_CANDIDATE_LIMIT = 5;

export default defineComponent({
    name: 'NoticeEnrichmentReviewModal',
    components: { NoticeCandidateOption },
    props: {
        preview: { type: Object, default: null },
        lotIndex: { type: Number, default: 0 },
        lotTotal: { type: Number, default: 0 },
        reviewSession: { type: Number, default: 0 },
        busy: { type: Boolean, default: false },
        pending: { type: Boolean, default: false },
        active: { type: Boolean, default: true },
        context: { type: String, default: 'bulk' }
    },
    emits: ['approve', 'cancel'],

    setup(props, { emit }) {
        const { t, te } = useI18n();
        const isCataloging = computed(() => props.context === 'cataloging');
        const bindingTypeOptions = computed(() => BINDING_TYPE_VALUES.map(value => ({
            value,
            label: t(`bibliographic.binding_${value}`)
        })));
        const policy = ref('fill_missing');
        const fieldChoices = ref({});
        const fieldEdits = ref({});
        const editingFieldKey = ref(null);
        const candidateSelections = ref({});
        const candidateDisplayLimits = ref({});
        const currentPage = ref(1);
        const enterPending = ref(false);
        let displayedRecordIds = (props.preview?.records || []).map(record => record.record_id);

        watch(() => props.reviewSession, () => {
            policy.value = 'fill_missing';
            candidateDisplayLimits.value = {};
        }, { immediate: true });

        watch(() => props.preview, preview => {
            const recordsInPreview = preview?.records || [];
            const nextRecordIds = recordsInPreview.map(record => record.record_id);
            const sameCatalogingReview = isCataloging.value
                && nextRecordIds.length === displayedRecordIds.length
                && nextRecordIds.every((recordId, index) => recordId === displayedRecordIds[index]);
            if (!sameCatalogingReview) {
                currentPage.value = 1;
                fieldChoices.value = {};
                fieldEdits.value = {};
                editingFieldKey.value = null;
            }
            displayedRecordIds = nextRecordIds;
            const selections = {};
            recordsInPreview.forEach(record => {
                const previousSelection = candidateSelections.value[record.record_id];
                const previousStillAvailable = (record.candidates || []).some(
                    candidate => candidate.candidate_id === previousSelection
                );
                const selectedId = previousStillAvailable
                    ? previousSelection
                    : record.selected_candidate_id;
                if (selectedId) selections[record.record_id] = selectedId;
            });
            candidateSelections.value = selections;
        });

        const getCandidateFields = candidate => Object.entries(candidate?.fields || {}).map(
            ([field, change]) => ({ field, ...change })
        );
        const records = computed(() => (props.preview?.records || []).map(record => {
            const selectedId = candidateSelections.value[record.record_id] || record.selected_candidate_id;
            const selectedCandidate = (record.candidates || []).find(item => item.candidate_id === selectedId) || null;
            const fieldRows = getCandidateFields(selectedCandidate).map(change =>
                resolveNoticeEnrichmentField(
                    record.record_id,
                    selectedCandidate,
                    change.field,
                    policy.value,
                    fieldChoices.value,
                    fieldEdits.value
                )
            );
            const allCandidateOptions = (record.candidates || []).map(candidate => {
                const scores = Object.values(candidate.fields || {})
                    .map(item => item.match_score)
                    .filter(score => typeof score === 'number' && Number.isFinite(score));
                return {
                    ...candidate,
                    selected: candidate.candidate_id === selectedId,
                    score: scores.length
                        ? Math.max(...scores)
                        : typeof candidate._score === 'number' && Number.isFinite(candidate._score)
                            ? candidate._score
                            : null,
                    criteria: candidate.search_criterion
                        || Object.values(candidate.fields || {})[0]?.identifier_type
                        || null,
                    fieldRows: getCandidateFields(candidate)
                };
            });
            const selectedIndex = allCandidateOptions.findIndex(
                candidate => candidate.candidate_id === selectedId
            );
            const displayLimit = Math.max(
                candidateDisplayLimits.value[record.record_id] || CATALOGING_CANDIDATE_LIMIT,
                selectedIndex + 1
            );
            const candidateOptions = isCataloging.value
                ? allCandidateOptions.slice(0, displayLimit)
                : allCandidateOptions;
            return { ...record, selectedCandidate, candidateOptions, fieldRows };
        }));
        const pageCount = computed(() => Math.max(1, Math.ceil(records.value.length / PAGE_SIZE)));
        const pageRecords = computed(() => records.value.slice(
            (currentPage.value - 1) * PAGE_SIZE,
            currentPage.value * PAGE_SIZE
        ));
        const applicableCount = computed(() => records.value.reduce(
            (count, record) => count + record.fieldRows.filter(field => field.willApply).length,
            0
        ));
        const hasCatalogingCandidate = computed(() => records.value.some(
            record => record.candidateOptions.length > 0
        ));
        const selectedCatalogingCandidate = computed(() => isCataloging.value
            ? records.value.find(record => record.selectedCandidate)?.selectedCandidate || null
            : null);
        const selectedCandidateIsLocal = computed(() =>
            selectedCatalogingCandidate.value?.candidate_type === 'local'
            || Boolean(selectedCatalogingCandidate.value?.matching_local_candidate_id)
        );
        const formatValue = (value, field) => {
            if (Array.isArray(value)) return value.join(', ');
            if (typeof value === 'boolean') return t(value ? 'common.yes' : 'common.no');
            if (value === null || value === undefined || value === '') return t('catalog.notice_enrichment.empty_value');
            if (field === 'binding_type' && BINDING_TYPE_VALUES.includes(value)) {
                return t(`bibliographic.binding_${value}`);
            }
            return String(value);
        };
        const hasCurrentFieldValue = value => value !== null && value !== undefined
            && !(typeof value === 'string' && value.trim() === '')
            && (!Array.isArray(value) || value.length > 0);
        const coverImageSource = value => {
            if (typeof value !== 'string' || !value.trim()) return null;
            if (/^(https?:|\/)/i.test(value)) return value;
            return `/covers/${encodeURIComponent(value)}`;
        };
        const statusLabel = status => t(`catalog.notice_enrichment.status.${status}`);
        const statusIcon = status => ({
            searching: 'bi-hourglass-split',
            found: 'bi-eye',
            no_candidates: 'bi-search',
            low_confidence: 'bi-question-circle',
            no_author: 'bi-person-x',
            missing_record: 'bi-exclamation-triangle',
            invalid_identifier: 'bi-upc',
            disabled: 'bi-slash-circle',
            error: 'bi-exclamation-circle'
        }[status] || 'bi-info-circle');
        const selectCandidate = (recordId, candidateId) => {
            candidateSelections.value = { ...candidateSelections.value, [recordId]: candidateId };
        };
        const showNextCandidates = recordId => {
            const record = records.value.find(item => item.record_id === recordId);
            if (!record) return;
            const currentLimit = candidateDisplayLimits.value[recordId] || CATALOGING_CANDIDATE_LIMIT;
            candidateDisplayLimits.value = {
                ...candidateDisplayLimits.value,
                [recordId]: Math.min(record.candidates.length, currentLimit + CATALOGING_CANDIDATE_LIMIT)
            };
        };
        const setFieldChoice = (key, choice) => {
            fieldChoices.value = { ...fieldChoices.value, [key]: choice };
        };
        const selectFieldValue = (change, choice) => {
            setFieldChoice(change.fieldChoiceKey, choice);
            const editKey = choice === 'keep_current'
                ? change.currentEditKey
                : change.proposedEditKey;
            if (fieldEdits.value[editKey] === undefined) {
                const value = choice === 'keep_current' ? change.current : change.proposed;
                fieldEdits.value = {
                    ...fieldEdits.value,
                    [editKey]: formatEditableValue(value)
                };
            }
            const value = choice === 'keep_current' ? change.current : change.proposed;
            editingFieldKey.value = isBooleanValue(value) || change.field === 'cover_image' ? null : editKey;
            if (editingFieldKey.value) {
                nextTick(() => {
                    const input = document.getElementById(editInputId(editKey));
                    input?.focus();
                    if (input?.tagName === 'TEXTAREA') resizeDescriptionTextarea(input);
                });
            }
        };
        const referenceSourceLabel = source => {
            const key = `catalog.notice_enrichment.providers.${source}`;
            return typeof te === 'function' && te(key) ? t(key) : String(source || '').toUpperCase();
        };
        const editInputId = key => `notice-enrichment-edit-${encodeURIComponent(key)}`;
        const resizeDescriptionTextarea = textarea => {
            if (!textarea) return;
            textarea.style.height = 'auto';
            textarea.style.height = `${textarea.scrollHeight}px`;
            textarea.style.overflowY = 'hidden';
            textarea.style.resize = 'none';
        };
        const setFieldEdit = (key, value) => {
            fieldEdits.value = { ...fieldEdits.value, [key]: value };
        };
        const handleDescriptionInput = (key, event) => {
            setFieldEdit(key, event.target.value);
            resizeDescriptionTextarea(event.target);
        };
        const isBooleanValue = value => typeof value === 'boolean';
        const previousPage = () => { currentPage.value = Math.max(1, currentPage.value - 1); };
        const nextPage = () => { currentPage.value = Math.min(pageCount.value, currentPage.value + 1); };
        const approve = () => emit('approve', {
            policy: policy.value,
            fieldChoices: { ...fieldChoices.value },
            fieldEdits: { ...fieldEdits.value },
            candidateSelections: { ...candidateSelections.value }
        });
        const cancel = () => emit('cancel');
        const handleDocumentKeydown = event => {
            if (!isCataloging.value || !props.active || !hasCatalogingCandidate.value
                || event.key !== 'Enter' || event.defaultPrevented) return;
            if (event.repeat) {
                if (enterPending.value) {
                    event.preventDefault();
                    event.stopPropagation();
                }
                return;
            }
            if (props.busy) return;
            const target = event.target;
            const tagName = target?.tagName?.toLowerCase();
            const isApproveButton = target?.matches?.('[data-review-approve]');
            if (tagName === 'textarea' || tagName === 'select'
                || (tagName === 'button' && !isApproveButton)
                || (tagName === 'input' && target.type !== 'radio')
                || target?.isContentEditable) return;
            event.preventDefault();
            event.stopPropagation();
            enterPending.value = true;
        };
        const handleDocumentKeyup = event => {
            if (event.key !== 'Enter' || !enterPending.value) return;
            enterPending.value = false;
            if (!props.active) return;
            event.preventDefault();
            event.stopPropagation();
            if (!props.busy) approve();
        };
        onMounted(() => {
            document.addEventListener('keydown', handleDocumentKeydown);
            document.addEventListener('keyup', handleDocumentKeyup);
        });
        onUnmounted(() => {
            document.removeEventListener('keydown', handleDocumentKeydown);
            document.removeEventListener('keyup', handleDocumentKeyup);
        });

        return {
            t, isCataloging, altHeld, policy, fieldChoices, fieldEdits, editingFieldKey, candidateSelections, currentPage,
            records, pageRecords, pageCount, applicableCount, hasCatalogingCandidate,
            selectedCandidateIsLocal,
            bindingTypeOptions, formatValue, formatEditableValue, statusLabel, statusIcon,
            hasCurrentFieldValue, coverImageSource,
            selectCandidate, showNextCandidates, setFieldChoice, selectFieldValue,
            referenceSourceLabel, editInputId, setFieldEdit,
            resizeDescriptionTextarea, handleDescriptionInput, isBooleanValue,
            previousPage, nextPage, approve, cancel, PAGE_SIZE
        };
    },

    template: `
        <div class="notice-enrichment-review">
            <fieldset v-if="!isCataloging" class="border rounded p-2 mb-2" :disabled="busy"
                :aria-label="t('catalog.notice_enrichment.policy_title')">
                <div class="d-flex flex-wrap align-items-center gap-2">
                    <div class="form-check mb-0">
                        <input id="enrichment-policy-overwrite" class="form-check-input" type="checkbox"
                            :checked="policy === 'overwrite'"
                            @change="policy = $event.target.checked ? 'overwrite' : 'fill_missing'" />
                        <label class="form-check-label" for="enrichment-policy-overwrite">
                            <i class="bi bi-arrow-repeat me-1" aria-hidden="true"></i>{{ t('catalog.notice_enrichment.policy_overwrite') }}
                        </label>
                    </div>
                    <span class="small text-muted" role="img"
                        :title="t('catalog.notice_enrichment.policy_field_help')"
                        :aria-label="t('catalog.notice_enrichment.policy_field_help')"
                        data-testid="policy-help-icon">
                        <i class="bi bi-info-circle" aria-hidden="true"></i>
                    </span>
                </div>
            </fieldset>

            <div v-if="!isCataloging && pageCount > 1" class="small text-muted mb-2">
                {{ t('catalog.notice_enrichment.page_summary', {
                    first: records.length ? ((currentPage - 1) * PAGE_SIZE + 1) : 0,
                    last: Math.min(currentPage * PAGE_SIZE, records.length),
                    total: records.length
                }) }}
            </div>
            <div class="d-flex flex-column gap-2">
                <article v-for="record in pageRecords" :key="record.record_id" class="card">
                    <header v-if="!isCataloging && !record.candidateOptions.length"
                        class="card-header py-2 d-flex justify-content-between align-items-center gap-2 flex-wrap">
                        <div class="min-w-0">
                            <strong class="d-block text-break">{{ record.title || ('#' + record.record_id) }}</strong>
                            <span v-if="record.identifier" class="badge text-bg-light border text-secondary mt-1">
                                <i class="bi bi-upc-scan me-1" aria-hidden="true"></i>{{ record.identifier }}
                            </span>
                        </div>
                        <span class="badge text-bg-secondary">
                            <i :class="['bi', statusIcon(record.status), 'me-1']" aria-hidden="true"></i>{{ statusLabel(record.status) }}
                        </span>
                    </header>
                    <div v-if="record.candidateOptions.length" class="card-body py-2">
                        <div class="d-flex flex-column gap-1" :class="isCataloging ? 'mb-2' : 'mb-3'">
                            <template v-for="(candidate, index) in record.candidateOptions"
                                :key="candidate.candidate_id">
                                <div v-if="isCataloging && index === 0 && candidate.candidate_type === 'local'"
                                    class="small fw-semibold text-muted mt-1 mb-1"
                                    data-testid="local-candidate-group-heading">
                                    {{ t('cataloging.local_results_title') }}
                                </div>
                                <div v-if="isCataloging && candidate.candidate_type === 'external'
                                    && (index === 0 || record.candidateOptions[index - 1].candidate_type !== 'external')"
                                    class="small fw-semibold text-muted border-top pt-2 mt-2 mb-1"
                                    data-testid="external-candidate-group-heading">
                                    {{ t('cataloging.external_results_title') }}
                                </div>
                                <NoticeCandidateOption
                                    mode="radio"
                                    :candidate="candidate"
                                    :selected="candidate.selected"
                                    :disabled="busy"
                                    :input-name="'candidate-' + record.record_id"
                                    @select="selectCandidate(record.record_id, $event.candidate_id)">
                                    <template #details="{ candidate: option }">
                                        <span v-if="option.criteria || option.score !== null" data-testid="candidate-match-details">
                                            <template v-if="option.criteria">
                                                · {{ t('catalog.notice_enrichment.criteria.' + option.criteria) }}
                                            </template>
                                            <template v-if="option.score !== null">
                                                · {{ t('catalog.notice_enrichment.match_score', { score: Math.round(option.score * 100) }) }}
                                            </template>
                                        </span>
                                    </template>
                                    <template #trailing="{ candidate: option }">
                                        <a v-if="option.reference_url" :href="option.reference_url"
                                            class="link-secondary flex-shrink-0 p-1 align-self-center"
                                            target="_blank" rel="noopener noreferrer"
                                            :aria-label="t('catalog.notice_enrichment.open_reference', {
                                                source: referenceSourceLabel(option.source)
                                            })"
                                            :title="t('catalog.notice_enrichment.open_reference', {
                                                source: referenceSourceLabel(option.source)
                                            })"
                                            data-testid="candidate-reference-link"
                                            @click.stop>
                                            <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i>
                                        </a>
                                    </template>
                                </NoticeCandidateOption>
                            </template>
                        </div>
                        <button v-if="isCataloging && record.candidates.length > record.candidateOptions.length"
                            type="button" class="btn btn-sm btn-link text-decoration-none px-0 py-1"
                            data-testid="show-next-candidates" @click="showNextCandidates(record.record_id)">
                            <i class="bi bi-chevron-down me-1" aria-hidden="true"></i>
                            {{ t('cataloging.show_next_candidates') }}
                        </button>

                        <div v-if="(!pending || isCataloging) && record.fieldRows.length"
                            class="border-top pt-2" data-testid="proposed-field-review">
                            <div class="d-flex align-items-center gap-1 small fw-bold mb-1">
                                {{ t('catalog.notice_enrichment.proposed_fields') }}
                                <span class="text-muted" role="img"
                                    :title="t('catalog.notice_enrichment.field_value_help')"
                                    :aria-label="t('catalog.notice_enrichment.field_value_help')">
                                    <i class="bi bi-info-circle" aria-hidden="true"></i>
                                </span>
                            </div>
                            <div v-for="change in record.fieldRows" :key="change.field" class="row g-2 py-2 border-bottom align-items-center">
                                <div class="col-12 col-md-2 fw-semibold small">{{ t('catalog.notice_enrichment.fields.' + change.field) }}</div>
                                <div v-if="!isCataloging || hasCurrentFieldValue(change.current)"
                                    class="col-12 col-md-5" data-testid="current-field-value">
                                    <div :class="['border rounded p-2 h-100', change.choice === 'keep_current' ? 'enrichment-choice-selected' : 'enrichment-choice-unselected']">
                                        <div class="small text-muted mb-1">{{ t('catalog.notice_enrichment.current_value') }}</div>
                                        <button v-if="editingFieldKey !== change.currentEditKey" type="button"
                                            :class="['btn btn-sm w-100 text-start text-break p-0', change.choice === 'keep_current' ? 'enrichment-choice-value-selected fw-semibold' : 'text-body']"
                                            :disabled="busy"
                                            :aria-pressed="change.choice === 'keep_current'"
                                            @click="selectFieldValue(change, 'keep_current')">
                                            <template v-if="change.field === 'cover_image'">
                                                <span class="d-flex justify-content-center align-items-center">
                                                    <i v-if="!coverImageSource(change.current)" class="bi bi-image text-muted" aria-hidden="true"></i>
                                                    <img v-else :src="coverImageSource(change.current)"
                                                        :alt="t('catalog.notice_enrichment.current_value') + ' — ' + t('catalog.notice_enrichment.fields.cover_image')"
                                                        style="width: 4rem; height: 5.5rem; object-fit: contain;" />
                                                </span>
                                            </template>
                                            <template v-else>{{ formatValue(change.current, change.field) }}</template>
                                        </button>
                                        <textarea v-else-if="change.field === 'description' || change.field === 'external_links'"
                                            :id="editInputId(change.currentEditKey)"
                                            class="form-control form-control-sm border-0 bg-transparent shadow-none p-0"
                                            :rows="change.field === 'external_links' ? 3 : 1"
                                            style="overflow-y: hidden; resize: none;"
                                            :aria-label="t('catalog.notice_enrichment.current_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.currentEditKey]"
                                            :disabled="busy"
                                            @input="handleDescriptionInput(change.currentEditKey, $event)"></textarea>
                                        <select v-else-if="change.field === 'has_illustrations'"
                                            :id="editInputId(change.currentEditKey)"
                                            class="form-select form-select-sm"
                                            :aria-label="t('catalog.notice_enrichment.current_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.currentEditKey]"
                                            :disabled="busy"
                                            @change="setFieldEdit(change.currentEditKey, $event.target.value)">
                                            <option value="">{{ t('catalog.notice_enrichment.empty_value') }}</option>
                                            <option value="true">{{ t('common.yes') }}</option>
                                            <option value="false">{{ t('common.no') }}</option>
                                        </select>
                                        <select v-else-if="change.field === 'binding_type'"
                                            :id="editInputId(change.currentEditKey)"
                                            class="form-select form-select-sm"
                                            :aria-label="t('catalog.notice_enrichment.current_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.currentEditKey]"
                                            :disabled="busy"
                                            @change="setFieldEdit(change.currentEditKey, $event.target.value)">
                                            <option value="">{{ t('catalog.notice_enrichment.empty_value') }}</option>
                                            <option v-for="binding in bindingTypeOptions" :key="binding.value" :value="binding.value">
                                                {{ binding.label }}
                                            </option>
                                        </select>
                                        <input v-else-if="!isBooleanValue(change.current)"
                                            :id="editInputId(change.currentEditKey)"
                                            class="form-control form-control-sm border-0 bg-transparent shadow-none p-0"
                                            :type="['publication_year', 'page_count'].includes(change.field) ? 'number' : 'text'"
                                            :aria-label="t('catalog.notice_enrichment.current_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.currentEditKey]"
                                            :disabled="busy"
                                            @input="setFieldEdit(change.currentEditKey, $event.target.value)" />
                                    </div>
                                </div>
                                <div :class="['col-12', !isCataloging || hasCurrentFieldValue(change.current) ? 'col-md-5' : 'col-md-10']"
                                    data-testid="proposed-field-value">
                                    <div :class="['border rounded p-2 h-100', change.choice === 'use_proposed' ? 'enrichment-choice-selected' : 'enrichment-choice-unselected']">
                                        <div class="small text-muted mb-1">{{ t('catalog.notice_enrichment.proposed_value') }}</div>
                                        <button v-if="editingFieldKey !== change.proposedEditKey" type="button"
                                            :class="['btn btn-sm w-100 text-start text-break p-0', change.choice === 'use_proposed' ? 'enrichment-choice-value-selected fw-semibold' : 'text-body']"
                                            :disabled="busy"
                                            :aria-pressed="change.choice === 'use_proposed'"
                                            @click="selectFieldValue(change, 'use_proposed')">
                                            <template v-if="change.field === 'cover_image'">
                                                <span class="d-flex justify-content-center align-items-center">
                                                    <i v-if="!coverImageSource(change.proposed)" class="bi bi-image text-muted" aria-hidden="true"></i>
                                                    <img v-else :src="coverImageSource(change.proposed)"
                                                        :alt="t('catalog.notice_enrichment.proposed_value') + ' — ' + t('catalog.notice_enrichment.fields.cover_image')"
                                                        style="width: 4rem; height: 5.5rem; object-fit: contain;" />
                                                </span>
                                            </template>
                                            <template v-else>{{ formatValue(change.proposed, change.field) }}</template>
                                        </button>
                                        <textarea v-else-if="change.field === 'description' || change.field === 'external_links'"
                                            :id="editInputId(change.proposedEditKey)"
                                            class="form-control form-control-sm border-0 bg-transparent shadow-none p-0"
                                            :rows="change.field === 'external_links' ? 3 : 1"
                                            style="overflow-y: hidden; resize: none;"
                                            :aria-label="t('catalog.notice_enrichment.proposed_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.proposedEditKey]"
                                            :disabled="busy"
                                            @input="handleDescriptionInput(change.proposedEditKey, $event)"></textarea>
                                        <select v-else-if="change.field === 'has_illustrations'"
                                            :id="editInputId(change.proposedEditKey)"
                                            class="form-select form-select-sm"
                                            :aria-label="t('catalog.notice_enrichment.proposed_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.proposedEditKey]"
                                            :disabled="busy"
                                            @change="setFieldEdit(change.proposedEditKey, $event.target.value)">
                                            <option value="">{{ t('catalog.notice_enrichment.empty_value') }}</option>
                                            <option value="true">{{ t('common.yes') }}</option>
                                            <option value="false">{{ t('common.no') }}</option>
                                        </select>
                                        <select v-else-if="change.field === 'binding_type'"
                                            :id="editInputId(change.proposedEditKey)"
                                            class="form-select form-select-sm"
                                            :aria-label="t('catalog.notice_enrichment.proposed_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.proposedEditKey]"
                                            :disabled="busy"
                                            @change="setFieldEdit(change.proposedEditKey, $event.target.value)">
                                            <option value="">{{ t('catalog.notice_enrichment.empty_value') }}</option>
                                            <option v-for="binding in bindingTypeOptions" :key="binding.value" :value="binding.value">
                                                {{ binding.label }}
                                            </option>
                                        </select>
                                        <input v-else-if="!isBooleanValue(change.proposed)"
                                            :id="editInputId(change.proposedEditKey)"
                                            class="form-control form-control-sm border-0 bg-transparent shadow-none p-0"
                                            :type="['publication_year', 'page_count'].includes(change.field) ? 'number' : 'text'"
                                            :aria-label="t('catalog.notice_enrichment.proposed_value') + ' — ' + t('catalog.notice_enrichment.fields.' + change.field)"
                                            :value="fieldEdits[change.proposedEditKey]"
                                            :disabled="busy"
                                            @input="setFieldEdit(change.proposedEditKey, $event.target.value)" />
                                    </div>
                                </div>
                            </div>
                        </div>
                        <div v-else-if="(!pending || isCataloging) && record.selectedCandidate?.candidate_type !== 'local'" class="small text-muted">
                            {{ t('catalog.notice_enrichment.no_selected_fields') }}
                        </div>
                    </div>
                    <div v-else-if="isCataloging && record.status === 'searching'"
                        class="card-body py-3 d-flex align-items-center gap-2 small text-muted"
                        data-testid="candidate-waiting">
                        <span class="spinner-border spinner-border-sm text-primary" aria-hidden="true"></span>
                        <span>{{ t('cataloging.external_waiting_first') }}</span>
                    </div>
                    <div v-else class="card-body py-2 small text-muted"
                        :aria-label="record.error ? statusLabel(record.status) + ': ' + t('catalog.notice_enrichment.lookup_error') : statusLabel(record.status)"
                        :title="record.error ? t('catalog.notice_enrichment.lookup_error') : undefined">
                        <i :class="['bi', statusIcon(record.status), 'me-1']" aria-hidden="true"></i>
                        {{ statusLabel(record.status) }}
                    </div>
                </article>
            </div>

            <div v-if="!isCataloging && pageCount > 1" class="d-flex justify-content-between align-items-center mt-3">
                <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="currentPage <= 1 || busy" @click="previousPage">
                    <i class="bi bi-chevron-left me-1"></i>{{ t('common.previous') }}
                </button>
                <span class="small text-muted">{{ t('catalog.notice_enrichment.page_indicator', { current: currentPage, total: pageCount }) }}</span>
                <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="currentPage >= pageCount || busy" @click="nextPage">
                    {{ t('common.next') }}<i class="bi bi-chevron-right ms-1"></i>
                </button>
            </div>
            <div class="d-flex justify-content-end align-items-center gap-2 border-top bg-white"
                :class="isCataloging ? 'mt-2 pt-2' : 'mt-4 pt-3'"
                style="position: sticky; bottom: 0; z-index: 2;">
                <button type="button" class="btn btn-outline-secondary" :disabled="busy" @click="cancel"
                    :title="t(isCataloging ? 'cataloging.enrichment_cancel' : 'common.cancel')"
                    :aria-label="t(isCataloging ? 'cataloging.enrichment_cancel' : 'common.cancel')">
                    {{ t(isCataloging ? 'cataloging.enrichment_cancel' : 'common.cancel') }}
                </button>
                <button type="button" :class="['btn', selectedCandidateIsLocal ? 'btn-success' : 'btn-primary']" data-review-approve
                    :disabled="busy || (isCataloging && !hasCatalogingCandidate) || (pending && !isCataloging)" @click="approve">
                    <span v-if="busy" class="spinner-border spinner-border-sm me-1"></span>
                    <i v-else-if="isCataloging && selectedCandidateIsLocal" class="bi bi-box-arrow-in-down me-1" aria-hidden="true"></i>
                    {{ isCataloging
                        ? t(selectedCandidateIsLocal ? 'cataloging.enrichment_add_copies' : 'cataloging.enrichment_use_candidate')
                        : t('common.save') }}
                    <kbd v-if="isCataloging && altHeld" class="admin-shortcut ms-2" aria-hidden="true">N</kbd>
                </button>
            </div>
        </div>
    `
});
