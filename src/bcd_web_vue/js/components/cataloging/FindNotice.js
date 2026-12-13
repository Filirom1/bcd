/**
 * Find-a-notice component.
 *
 * Searches the local database first, then combines local notices and applicable
 * external proposals into one review surface without merging their identities.
 */

const { defineComponent, ref, computed, onMounted, nextTick, watch } = Vue;
const { useI18n } = VueI18n;
import { apiClient } from '../../api/client.js';
import { getLocalizedErrorMessage } from '../../models/error.js';
import { useNotification } from '../../composables/useNotification.js';
import NoticeEnrichmentReviewModal from '../catalog/NoticeEnrichmentReviewModal.js';
import SearchProgressPanel from '../ui/SearchProgressPanel.js';
import { resolveNoticeEnrichmentField } from '../../utils/noticeEnrichment.js';

const ENRICHMENT_REVIEW_FIELDS = [
    'subtitle', 'authors', 'illustrators', 'publisher', 'publication_year', 'collection',
    'series_number', 'medium_type', 'language', 'country_code', 'binding_type',
    'page_count', 'has_illustrations', 'dimensions', 'physical_size', 'keywords', 'description',
    'external_links'
];
const ENRICHMENT_LIST_FIELDS = new Set(['authors', 'illustrators', 'keywords']);
const TITLE_SEARCH_STOPWORDS = new Set([
    'le', 'la', 'les', 'un', 'une', 'des', 'de', 'du', 'et', 'en', 'au', 'aux',
    'l', 'd', 'a', 'sur', 'dans', 'j', 'the', 'an', 'and', 'of', 'in', 'on'
]);

function normalizeNoticeText(value) {
    return String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function titleSearchScore(query, title) {
    const queryTokens = [...new Set(normalizeNoticeText(query).split(' '))]
        .filter(token => token && !TITLE_SEARCH_STOPWORDS.has(token));
    const titleTokens = [...new Set(normalizeNoticeText(title).split(' '))]
        .filter(token => token && !TITLE_SEARCH_STOPWORDS.has(token));
    if (!queryTokens.length || !titleTokens.length) return 0;

    const overlap = queryTokens.filter(token => titleTokens.includes(token)).length;
    if (!overlap) return 0;
    const recall = overlap / queryTokens.length;
    const precision = overlap / titleTokens.length;
    return Math.round((2 * precision * recall / (precision + recall)) * 1000) / 1000;
}

function candidateIdentifierKey(candidate) {
    const raw = String(candidate?.isbn || candidate?.issn || candidate?.identifier || '').trim();
    if (!raw) return null;
    const explicitType = raw.match(/^(isbn|issn):/i)?.[1]?.toLowerCase();
    const type = explicitType || candidate?.identifier_type || (candidate?.issn ? 'issn' : 'isbn');
    const value = raw.replace(/^(isbn|issn):/i, '').replace(/[\s-]/g, '').toUpperCase();
    return value ? `${type}:${value}` : null;
}

function normalizedAuthors(candidate) {
    const authors = Array.isArray(candidate?.authors)
        ? candidate.authors
        : typeof candidate?.authors === 'string'
            ? candidate.authors.split(/[;,]/)
            : [];
    return authors.map(normalizeNoticeText).filter(Boolean);
}

function findMatchingLocalCandidate(externalCandidate, localCandidates) {
    const external = externalCandidate.cataloging_data || externalCandidate;
    return localCandidates.find(localCandidate => {
        const local = localCandidate.cataloging_data || localCandidate;
        const externalIdentifier = candidateIdentifierKey(external);
        const localIdentifier = candidateIdentifierKey(local);
        if (externalIdentifier && localIdentifier) {
            return externalIdentifier === localIdentifier;
        }

        const externalTitle = normalizeNoticeText(external.title);
        if (!externalTitle || externalTitle !== normalizeNoticeText(local.title)) return false;
        const externalAuthors = normalizedAuthors(external);
        const localAuthors = normalizedAuthors(local);
        if (externalAuthors.length && localAuthors.length
            && !externalAuthors.some(author => localAuthors.includes(author))) return false;
        const externalYear = external.publication_year;
        const localYear = local.publication_year;
        return externalYear == null || localYear == null || String(externalYear) === String(localYear);
    });
}

function classifyInput(value, providers = []) {
    const activeProviders = providers.filter(provider =>
        provider.enabled !== false && provider.has_enabled_endpoints !== false
    );
    const sourcesFor = identifierType => activeProviders
        .filter(provider => (provider.enabled_identifier_types || provider.identifier_types)?.includes(identifierType))
        .map(provider => provider.source);
    const raw = (value || '').trim();
    if (!raw) return { kind: 'text', identifierType: null, normalized: null, sources: [] };

    const explicit = raw.toLowerCase();
    let candidate = raw;
    if (explicit.startsWith('isbn:') || explicit.startsWith('issn:')) candidate = raw.slice(5);
    if (explicit.startsWith('issn:')) {
        const digits = candidate.replace(/[-\s]/g, '');
        if (/^\d{7}[\dXx]$/.test(digits)) {
            const issn = `${digits.slice(0, 4)}-${digits.slice(4).toUpperCase()}`;
            return { kind: 'issn', identifierType: 'issn', normalized: `issn:${issn}`, sources: sourcesFor('issn') };
        }
    }

    const compact = candidate.replace(/[\s-]/g, '');
    if (/^\d{13}$/.test(compact) && compact.startsWith('977')) {
        return { kind: 'ean977', identifierType: 'issn', normalized: null, sources: sourcesFor('issn') };
    }
    if (/^\d{7}[\dXx]$/.test(compact)) {
        const issn = `${compact.slice(0, 4)}-${compact.slice(4).toUpperCase()}`;
        return { kind: 'issn', identifierType: 'issn', normalized: `issn:${issn}`, sources: sourcesFor('issn') };
    }
    if (/^(?:\d{9}[\dXx]|(?:978|979)\d{10})$/.test(compact)) {
        return { kind: 'isbn', identifierType: 'isbn', normalized: `isbn:${compact.toUpperCase()}`, sources: sourcesFor('isbn') };
    }
    if (/^[\d-]{8,20}$/.test(raw.replace(/\s/g, ''))) {
        return { kind: 'unsupported_barcode', identifierType: null, normalized: null, sources: [] };
    }
    return { kind: 'text', identifierType: null, normalized: null, sources: activeProviders.map(provider => provider.source) };
}

export default defineComponent({
    name: 'FindNotice',
    components: { NoticeEnrichmentReviewModal, SearchProgressPanel },

    props: {
        initialQuery: {
            type: String,
            default: ''
        }
    },

    emits: [
        'lookup-success',
        'lookup-not-found',
        'manual-entry',
        'local-results',
        'notice-selected',
        'unsupported-barcode',
        'review-state',
        'review-available',
        'search-state',
        'progress-view',
        'provider-status'
    ],

    setup(props, { emit }) {
        const { t } = useI18n();
        const { error: showError } = useNotification();

        const query = ref(props.initialQuery);
        const providerSources = ref([]);
        const providerOrder = ref([]);
        const orderSources = sources => [...(sources || [])].sort((left, right) => {
            const leftIndex = providerOrder.value.indexOf(left);
            const rightIndex = providerOrder.value.indexOf(right);
            return (leftIndex < 0 ? Number.MAX_SAFE_INTEGER : leftIndex)
                - (rightIndex < 0 ? Number.MAX_SAFE_INTEGER : rightIndex);
        });
        const classifyOrderedInput = value => {
            const classified = classifyInput(value, providerSources.value);
            return { ...classified, sources: orderSources(classified.sources) };
        };
        const titleQuery = ref('');
        const queryInput = ref(null);
        const titleInput = ref(null);
        const loading = ref(false);
        const searchingLocal = ref(false);
        const localResults = ref([]);
        const localTotal = ref(0);
        const classification = ref(classifyOrderedInput(''));
        const originalInput = ref('');
        const sourceStates = ref([]);
        const remoteResults = ref([]);
        watch(() => props.initialQuery, value => { query.value = value || ''; });
        const showCandidateReview = ref(false);
        const showSearchProgress = ref(false);
        const externalSearchVisible = ref(false);
        const providerActionRequested = ref(false);
        watch(showCandidateReview, visible => emit('review-state', visible));
        watch(showSearchProgress, visible => emit('progress-view', visible));
        watch(() => searchingLocal.value || externalSearchVisible.value,
            visible => emit('search-state', visible), { immediate: true });
        const candidateReview = ref(null);
        const comparisonCurrentRecord = ref(null);
        watch(candidateReview, review => emit('review-available', Boolean(review)));
        const reviewSession = ref(0);
        const sourceRequests = new Map();
        let parallelLookupGeneration = null;
        let lookupResolvedGeneration = null;
        let externalLookupGeneration = null;
        let searchGeneration = 0;
        let autoAdvancedSearchGeneration = null;

        const normalizeISBN = (value) => {
            const trimmed = (value || '').trim();
            const stripped = trimmed.replace(/[\s-]/g, '');
            if (/^\d{13}$/.test(stripped) && stripped.startsWith('977')) return stripped;
            if (/^\d{7}[\dXx]$/.test(stripped)) {
                return `${stripped.slice(0, 4)}-${stripped.slice(4).toUpperCase()}`;
            }
            return stripped;
        };

        const isbn = computed({
            get: () => query.value,
            set: (value) => { query.value = value; }
        });

        watch(sourceStates, states => emit('provider-status', states.map(state => ({ ...state }))), {
            deep: true,
            immediate: true
        });

        const sourceLabel = source => {
            const labelKey = providerSources.value.find(item => item.source === source)?.label;
            return labelKey ? t(labelKey) : source;
        };
        const sourceIcon = source => ({
            local: 'bi-house',
            bnf: 'bi-bank',
            google_books: 'bi-book',
            sudoc: 'bi-journal-bookmark'
        }[source] || 'bi-globe2');
        const sourceStatusLabel = status => ({
            searching: 'cataloging.external_searching',
            waiting: 'cataloging.external_waiting',
            skipped: 'cataloging.external_skipped',
            found: 'cataloging.external_found',
            error: 'cataloging.external_error',
            disabled: 'cataloging.external_disabled',
            not_found: 'cataloging.external_not_found'
        }[status] || 'cataloging.external_not_found');
        const isUnsupportedBarcode = computed(() => classification.value.kind === 'unsupported_barcode');
        const canUseExternal = computed(() => classification.value.sources.length > 0);
        const externalSourceSteps = computed(() => sourceStates.value.map(state => {
            const canRetry = ['found', 'not_found', 'error', 'skipped'].includes(state.status);
            const actionLabel = state.source === 'local' ? ''
                : state.status === 'searching' ? t('cataloging.skip_source')
                    : state.status === 'waiting' ? t('cataloging.start_source')
                        : canRetry ? t('cataloging.retry_source') : '';
            return {
                id: state.source,
                label: sourceLabel(state.source),
                icon: state.source === 'local' ? 'bi-house' : sourceIcon(state.source),
                status: state.status,
                count: state.resultCount || 0,
                detail: [
                    t(sourceStatusLabel(state.status)),
                    t('cataloging.result_count', { count: state.resultCount || 0 }),
                    state.error || ''
                ].filter(Boolean).join(' · '),
                actionLabel,
                actionIcon: state.status === 'searching' ? 'bi-skip-forward' : 'bi-arrow-repeat'
            };
        }));
        const candidateResults = computed(() => {
            const localCandidates = localResults.value.map((record, index) => ({
                candidate_id: `local:${record.notice_id || record.id || index}`,
                candidate_type: 'local',
                source: 'local',
                title: record.title,
                authors: record.authors || [],
                publication_year: record.publication_year || null,
                external_identifier: record.identifier || record.isbn || record.issn || null,
                local_copies: record.copies ?? record.total_items ?? 0,
                fields: {},
                field_count: 0,
                cataloging_data: record
            }));
            const externalCandidates = [];
            const sourceCandidateIndexes = new Map();
            const sortedRemoteResults = [...remoteResults.value].sort((left, right) => {
                if (classification.value.kind === 'text') {
                    const scoreDifference = titleSearchScore(query.value, right.title)
                        - titleSearchScore(query.value, left.title);
                    if (scoreDifference) return scoreDifference;
                }
                return providerOrder.value.indexOf(left._source || left.source)
                    - providerOrder.value.indexOf(right._source || right.source);
            });
            sortedRemoteResults.forEach(candidate => {
                const source = candidate._source || candidate.source || '';
                const sourceIndex = sourceCandidateIndexes.get(source) || 0;
                sourceCandidateIndexes.set(source, sourceIndex + 1);
                const matchingLocalCandidate = findMatchingLocalCandidate(candidate, localCandidates);
                externalCandidates.push({
                    ...candidate,
                    ...(classification.value.kind === 'text'
                        ? { _score: titleSearchScore(query.value, candidate.title) }
                        : {}),
                    candidate_id: `${source}:${encodeURIComponent(candidate.isbn || candidate.issn || candidate.identifier || candidate.title)}:${sourceIndex}`,
                    candidate_type: 'external',
                    source,
                    external_identifier: candidate.isbn || candidate.issn || candidate.identifier || null,
                    matching_local_candidate_id: matchingLocalCandidate?.candidate_id || null,
                    fields: {},
                    cataloging_data: candidate
                });
            });
            return [...localCandidates, ...externalCandidates];
        });

        const abortSourceRequests = () => {
            sourceRequests.forEach(controller => controller.abort());
            sourceRequests.clear();
        };

        const resetResults = () => {
            localResults.value = [];
            localTotal.value = 0;
            sourceStates.value = [];
            remoteResults.value = [];
            showCandidateReview.value = false;
            showSearchProgress.value = false;
            candidateReview.value = null;
            comparisonCurrentRecord.value = null;
            externalSearchVisible.value = false;
            providerActionRequested.value = false;
        };

        const resetSearch = () => {
            searchGeneration += 1;
            autoAdvancedSearchGeneration = null;
            abortSourceRequests();
            parallelLookupGeneration = null;
            lookupResolvedGeneration = null;
            loading.value = false;
            searchingLocal.value = false;
            query.value = '';
            titleQuery.value = '';
            originalInput.value = '';
            classification.value = classifyOrderedInput('');
            resetResults();
        };

        const emitManualEntry = (value = query.value, kind = classification.value.kind) => {
            emit('manual-entry', {
                value: (value || '').trim(),
                originalInput: originalInput.value || query.value.trim(),
                inputType: kind,
                title: kind === 'unsupported_barcode' ? titleQuery.value.trim() : (value || '').trim()
            });
        };

        const focusQuery = () => {
            return nextTick(() => queryInput.value?.focus());
        };

        const handleLocalResults = (response, generation, searchedValue) => {
            if (generation !== searchGeneration) return;
            const items = Array.isArray(response?.items) ? response.items : [];
            localResults.value = items;
            localTotal.value = typeof response?.total === 'number' ? response.total : items.length;
            classification.value = {
                ...classifyOrderedInput(searchedValue),
                kind: response?.input_type || classifyInput(searchedValue, providerSources.value).kind,
                identifierType: response?.identifier_type || classifyInput(searchedValue, providerSources.value).identifierType,
                normalized: response?.normalized_identifier || classifyInput(searchedValue, providerSources.value).normalized,
                sources: orderSources(Array.isArray(response?.external_sources)
                    ? response.external_sources : classifyInput(searchedValue, providerSources.value).sources)
            };
            initialiseSources();
            emit('local-results', {
                items,
                total: localTotal.value,
                query: searchedValue,
                inputType: classification.value.kind,
                normalizedIdentifier: classification.value.normalized
            });
        };

        const initialiseSources = () => {
            sourceStates.value = [
                { source: 'local', status: 'searching', resultCount: 0, elapsedMs: null, error: null },
                ...classification.value.sources.map(source => ({
                    source,
                    status: 'waiting',
                    resultCount: 0,
                    elapsedMs: null,
                    error: null
                }))
            ];
        };

        const buildPendingCandidateReview = () => ({
            requested_records: 1,
            records: [{
                record_id: 'cataloging-lookup',
                title: query.value.trim(),
                identifier: classification.value.normalized || query.value.trim(),
                status: 'searching',
                candidates: [],
                selected_candidate_id: null
            }]
        });

        const buildCandidateReview = candidates => {
            const reviewCandidates = candidates.map((candidate, index) => {
                if (candidate.candidate_type === 'local') return candidate;
                const external = candidate.cataloging_data || candidate;
                const source = candidate._source || candidate.source || '';
                const identifierType = classification.value.kind === 'text'
                    ? null
                    : external.identifier_type || classification.value.identifierType || null;
                const fields = {};
                ENRICHMENT_REVIEW_FIELDS.forEach(field => {
                    const proposed = field === 'external_links'
                        ? external.external_links || external.reference_url
                        : external[field];
                    const hasValue = proposed !== null && proposed !== undefined && proposed !== ''
                        && (!Array.isArray(proposed) || proposed.length > 0);
                    if (!hasValue) return;
                    fields[field] = {
                        current: comparisonCurrentRecord.value
                            ? comparisonCurrentRecord.value[field]
                                ?? (ENRICHMENT_LIST_FIELDS.has(field) ? [] : null)
                            : (ENRICHMENT_LIST_FIELDS.has(field) ? [] : null),
                        proposed,
                        source,
                        identifier_type: identifierType,
                        match_score: classification.value.kind === 'text'
                            ? (typeof candidate._score === 'number' ? candidate._score : null)
                            : 1
                    };
                });
                const externalIdentifier = external.isbn || external.issn || external.identifier || query.value.trim();
                return {
                    ...candidate,
                    candidate_id: candidate.candidate_id || `${source}:${externalIdentifier}:${index}`,
                    candidate_type: 'external',
                    title: external.title,
                    authors: Array.isArray(external.authors)
                        ? external.authors
                        : typeof external.authors === 'string'
                            ? external.authors.split(/[;,]/).map(author => author.trim()).filter(Boolean)
                            : [],
                    publication_year: external.publication_year || null,
                    external_identifier: externalIdentifier,
                    search_criterion: classification.value.kind === 'text' ? 'title' : identifierType,
                    source,
                    fields,
                    field_count: Object.keys(fields).length,
                    cataloging_data: external
                };
            });
            const recordId = 'cataloging-lookup';
            const previousSelectedId = candidateReview.value?.records?.[0]?.selected_candidate_id;
            const selectedCandidate = reviewCandidates.find(
                candidate => candidate.candidate_id === previousSelectedId
            ) || reviewCandidates.find(candidate => candidate.candidate_type === 'local')
                || reviewCandidates[0];
            return {
                requested_records: 1,
                records: [{
                    record_id: recordId,
                    title: query.value.trim(),
                    identifier: classification.value.normalized || query.value.trim(),
                    status: 'found',
                    has_current_record: Boolean(comparisonCurrentRecord.value),
                    candidates: reviewCandidates,
                    selected_candidate_id: selectedCandidate?.candidate_id || null
                }]
            };
        };

        const refreshCandidateReview = () => {
            const candidates = candidateResults.value;
            if (!candidates.length) return;
            candidateReview.value = buildCandidateReview(candidates);
        };

        const selectedCandidateData = (candidate, reviewChoice = {}) => {
            const selectedData = { ...(candidate.cataloging_data || candidate) };
            delete selectedData._catalog_protocol;
            const reviewedFields = {};
            Object.keys(candidate.fields || {}).forEach(field => {
                const decision = resolveNoticeEnrichmentField(
                    candidateReview.value?.records?.[0]?.record_id || 'cataloging-lookup',
                    candidate,
                    field,
                    reviewChoice.policy || 'fill_missing',
                    reviewChoice.fieldChoices || {},
                    reviewChoice.fieldEdits || {}
                );
                if (decision) {
                    selectedData[field] = decision.value;
                    reviewedFields[field] = decision.value;
                }
            });
            selectedData._reviewed_fields = reviewedFields;
            selectedData._source = candidate.source;
            return selectedData;
        };

        const advanceWithDefaultExternalCandidate = generation => {
            if (generation !== searchGeneration
                || autoAdvancedSearchGeneration === generation
                || localResults.value.length
                || showCandidateReview.value) return;
            const record = candidateReview.value?.records?.[0];
            const candidate = record?.candidates.find(
                item => item.candidate_id === record.selected_candidate_id
            );
            if (!candidate || candidate.candidate_type === 'local') return;
            autoAdvancedSearchGeneration = generation;
            stopExternalLookups();
            emit('lookup-success', selectedCandidateData(candidate));
        };

        const openCandidateReview = () => {
            if (!candidateReview.value) return false;
            showSearchProgress.value = false;
            showCandidateReview.value = true;
            if (localResults.value.length && ['isbn', 'issn'].includes(classification.value.kind)) {
                void startExternalLookups(searchGeneration);
            }
            return true;
        };

        const openSearchProgress = () => {
            if (!sourceStates.value.length) return false;
            showCandidateReview.value = false;
            showSearchProgress.value = true;
            return true;
        };

        const openLookupPage = () => {
            showCandidateReview.value = false;
            showSearchProgress.value = false;
        };

        const setComparisonCurrentRecord = currentRecord => {
            if (!candidateReview.value || !currentRecord) return false;
            comparisonCurrentRecord.value = { ...currentRecord };
            candidateReview.value = {
                ...candidateReview.value,
                records: candidateReview.value.records.map(record => ({
                    ...record,
                    has_current_record: true,
                    candidates: record.candidates.map(candidate => {
                        if (candidate.candidate_type !== 'external') return candidate;
                        const fields = { ...candidate.fields };
                        Object.keys(fields).forEach(field => {
                            fields[field] = {
                                ...fields[field],
                                current: currentRecord[field] ?? (ENRICHMENT_LIST_FIELDS.has(field) ? [] : null)
                            };
                        });
                        return { ...candidate, fields };
                    })
                }))
            };
            return true;
        };

        const finishLookupIfReady = generation => {
            if (generation !== searchGeneration || parallelLookupGeneration !== generation
                || lookupResolvedGeneration === generation) return;
            const pending = sourceStates.value.some(state => ['waiting', 'searching'].includes(state.status));
            if (pending) return;
            lookupResolvedGeneration = generation;
            externalSearchVisible.value = false;
            loading.value = false;
            const candidates = candidateResults.value;
            if (candidates.length) {
                refreshCandidateReview();
                if (classification.value.kind === 'text' && !providerActionRequested.value) {
                    showSearchProgress.value = false;
                    showCandidateReview.value = true;
                } else if (!localResults.value.length && !providerActionRequested.value) {
                    advanceWithDefaultExternalCandidate(generation);
                }
            } else {
                showSearchProgress.value = true;
                showCandidateReview.value = false;
            }
        };

        const startExternalLookups = generation => {
            if (generation !== searchGeneration || externalLookupGeneration === generation
                || !canUseExternal.value) return Promise.resolve();
            externalLookupGeneration = generation;
            parallelLookupGeneration = generation;
            externalSearchVisible.value = true;
            loading.value = true;
            return Promise.all(sourceStates.value
                .filter(state => state.source !== 'local' && state.status === 'waiting')
                .map(state => runExternalSource(generation, state)));
        };

        const runExternalSource = async (generation, state) => {
            if (generation !== searchGeneration || state.status === 'skipped') return;
            const controller = new AbortController();
            sourceRequests.set(state.source, controller);
            state.status = 'searching';
            state.error = null;
            externalSearchVisible.value = true;
            loading.value = true;

            try {
                const response = await apiClient.post(
                    '/catalog/notices/lookup',
                    {
                        query: query.value.trim(),
                        source: state.source,
                        include_external_on_local_match: true
                    },
                    {},
                    { signal: controller.signal, skipGlobalLoading: true }
                );
                if (generation !== searchGeneration) return;

                state.elapsedMs = response?.elapsed_ms ?? null;
                const candidates = response?.status === 'found'
                    ? [response.data || response.items?.[0]].filter(candidate => candidate?.title)
                    : response?.status === 'results' && Array.isArray(response.items)
                        ? response.items.filter(candidate => candidate?.title)
                        : [];
                candidates.forEach(candidate => {
                    remoteResults.value.push({
                        ...candidate,
                        _source: candidate._source || response.source || state.source
                    });
                });
                state.resultCount = Math.max(
                    typeof response?.total === 'number' ? response.total : 0,
                    candidates.length
                );
                state.status = candidates.length
                    ? 'found'
                    : ['disabled', 'error'].includes(response?.status)
                        ? response.status
                        : 'not_found';
                if (response?.error) {
                    state.error = response.error;
                }
                if (candidateResults.value.length) {
                    refreshCandidateReview();
                    if (classification.value.kind === 'text' && !providerActionRequested.value) {
                        showSearchProgress.value = false;
                        showCandidateReview.value = true;
                    } else if (!localResults.value.length && !providerActionRequested.value
                        && state.source === classification.value.sources[0]) {
                        advanceWithDefaultExternalCandidate(generation);
                    }
                }
            } catch (error) {
                if (generation !== searchGeneration) return;
                if (error?.name === 'AbortError') {
                    if (state.status !== 'skipped') state.status = 'skipped';
                } else {
                    state.status = 'error';
                    state.error = getLocalizedErrorMessage(
                        error,
                        t,
                        'cataloging.external_lookup_error'
                    );
                }
            } finally {
                if (sourceRequests.get(state.source) === controller) sourceRequests.delete(state.source);
                finishLookupIfReady(generation);
            }
        };

        const approveCandidateReview = reviewChoice => {
            const record = candidateReview.value?.records?.[0];
            if (!record) return;
            const selectedId = reviewChoice?.candidateSelections?.[record.record_id]
                || record.selected_candidate_id;
            const candidate = record.candidates.find(item => item.candidate_id === selectedId);
            if (!candidate) return;
            stopExternalLookups();
            record.selected_candidate_id = selectedId;
            showCandidateReview.value = false;
            showSearchProgress.value = false;
            const matchingLocalCandidate = candidate.matching_local_candidate_id
                ? record.candidates.find(item => item.candidate_id === candidate.matching_local_candidate_id)
                : null;
            if (candidate.candidate_type === 'local' || matchingLocalCandidate) {
                emit('notice-selected', matchingLocalCandidate?.cataloging_data || candidate.cataloging_data);
                return;
            }
            emit('lookup-success', selectedCandidateData(candidate, reviewChoice));
        };

        const cancelCandidateReview = () => {
            showCandidateReview.value = false;
            showSearchProgress.value = false;
            stopExternalLookups();
        };

        const searchLocal = async (value, { preserveOriginal = true } = {}) => {
            const searchedValue = (value || '').trim();
            if (!searchedValue) {
                showError(t('cataloging.error_no_search_value'));
                focusQuery();
                return;
            }

            searchGeneration += 1;
            const generation = searchGeneration;
            autoAdvancedSearchGeneration = null;
            abortSourceRequests();
            parallelLookupGeneration = null;
            lookupResolvedGeneration = null;
            resetResults();
            if (preserveOriginal && !originalInput.value) originalInput.value = searchedValue;
            initialiseSources();
            showSearchProgress.value = true;
            searchingLocal.value = true;
            loading.value = true;

            try {
                const response = await apiClient.get('/catalog/notices/search', {
                    q: searchedValue,
                    limit: 20,
                    offset: 0
                }, { skipGlobalLoading: true });
                handleLocalResults(response, generation, searchedValue);
                if (generation !== searchGeneration) return;
                searchingLocal.value = false;
                const localState = sourceStates.value.find(state => state.source === 'local');
                if (localState) {
                    localState.resultCount = Math.max(localTotal.value, localResults.value.length);
                    localState.status = localResults.value.length ? 'found' : 'not_found';
                }
                const useLocalIdentifierMatch = ['isbn', 'issn'].includes(classification.value.kind)
                    && localResults.value.length > 0;
                if (localResults.value.length) {
                    refreshCandidateReview();
                    if (classification.value.kind === 'text') {
                        showSearchProgress.value = false;
                        showCandidateReview.value = true;
                    }
                    if (useLocalIdentifierMatch) {
                        const localCandidate = candidateResults.value.find(
                            candidate => candidate.candidate_type === 'local'
                        );
                        if (localCandidate) emit('notice-selected', localCandidate.cataloging_data);
                    }
                }

                if (classification.value.kind === 'unsupported_barcode') {
                    showSearchProgress.value = false;
                    titleQuery.value = '';
                    emit('unsupported-barcode', { barcode: searchedValue });
                    loading.value = false;
                    nextTick(() => titleInput.value?.focus());
                    return;
                }

                if (!canUseExternal.value) {
                    showSearchProgress.value = false;
                    loading.value = false;
                    if (!candidateResults.value.length) {
                        emit('lookup-not-found', {
                            value: searchedValue,
                            originalInput: originalInput.value || searchedValue,
                            inputType: classification.value.kind,
                            title: classification.value.kind === 'text' ? searchedValue : ''
                        });
                    }
                    return;
                }

                if (!candidateReview.value) candidateReview.value = buildPendingCandidateReview();
                if (useLocalIdentifierMatch) {
                    // Keep ISBN/ISSN provider calls deferred until the librarian opens Compare.
                    externalLookupGeneration = null;
                    loading.value = false;
                    externalSearchVisible.value = false;
                } else {
                    await startExternalLookups(generation);
                }
            } catch (error) {
                if (generation !== searchGeneration) return;
                // A failed local query must not silently turn into an external
                // request: the librarian can retry or continue manually.
                const localState = sourceStates.value.find(state => state.source === 'local');
                if (localState) {
                    localState.status = 'error';
                    localState.error = getLocalizedErrorMessage(error, t, 'cataloging.local_search_error');
                }
                sourceStates.value = sourceStates.value.filter(state => state.source === 'local');
                loading.value = false;
                showError(getLocalizedErrorMessage(error, t, 'cataloging.local_search_error'));
            } finally {
                if (generation === searchGeneration) searchingLocal.value = false;
            }
        };

        const search = async () => {
            originalInput.value = query.value.trim();
            classification.value = classifyOrderedInput(query.value);
            await searchLocal(query.value, { preserveOriginal: false });
        };

        const searchTitle = async () => {
            query.value = titleQuery.value.trim();
            classification.value = classifyOrderedInput(query.value);
            await searchLocal(query.value, { preserveOriginal: false });
        };

        const stopExternalLookups = () => {
            const pending = sourceStates.value.some(state => ['waiting', 'searching'].includes(state.status));
            if (!pending) return;
            searchGeneration += 1;
            abortSourceRequests();
            sourceStates.value.forEach(state => {
                if (['waiting', 'searching'].includes(state.status)) state.status = 'skipped';
            });
            parallelLookupGeneration = null;
            lookupResolvedGeneration = null;
            searchingLocal.value = false;
            loading.value = false;
            externalSearchVisible.value = false;
        };

        const skipCurrentSource = source => {
            if (!source || source.status !== 'searching') return;
            providerActionRequested.value = true;
            source.status = 'skipped';
            sourceRequests.get(source.source)?.abort();
            finishLookupIfReady(searchGeneration);
        };

        const handleSourceAction = sourceName => {
            const state = sourceStates.value.find(item => item.source === sourceName);
            if (!state || state.source === 'local') return;
            if (state.status === 'searching') {
                skipCurrentSource(state);
                return;
            }
            if (!['waiting', 'found', 'not_found', 'error', 'skipped'].includes(state.status)) return;

            const generation = searchGeneration;
            providerActionRequested.value = true;
            remoteResults.value = remoteResults.value.filter(candidate =>
                (candidate._source || candidate.source) !== state.source
            );
            state.resultCount = 0;
            state.elapsedMs = null;
            state.error = null;
            state.status = 'waiting';
            parallelLookupGeneration = generation;
            lookupResolvedGeneration = null;
            externalSearchVisible.value = true;
            loading.value = true;
            refreshCandidateReview();
            void runExternalSource(generation, state);
        };

        const continueNow = () => {
            if (!candidateResults.value.length) {
                switchToManualEntry();
                return;
            }
            if (classification.value.kind === 'text') {
                stopExternalLookups();
                refreshCandidateReview();
                showSearchProgress.value = false;
                showCandidateReview.value = true;
                return;
            }
            approveCandidateReview();
        };

        const switchToManualEntry = () => {
            stopExternalLookups();
            searchGeneration += 1;
            abortSourceRequests();
            parallelLookupGeneration = null;
            lookupResolvedGeneration = null;
            searchingLocal.value = false;
            loading.value = false;
            externalSearchVisible.value = false;
            showCandidateReview.value = false;
            showSearchProgress.value = false;
            candidateReview.value = null;
            emitManualEntry();
        };

        onMounted(() => {
            apiClient.get('/catalog/external-sources', {}, { skipGlobalLoading: true })
                .then(response => {
                    providerSources.value = response?.sources || [];
                    const configuredOrder = providerSources.value
                        .slice().sort((left, right) => (left.order ?? 0) - (right.order ?? 0))
                        .map(source => source.source);
                    providerOrder.value = configuredOrder;
                    classification.value = classifyOrderedInput(query.value);
                })
                .catch(() => {});
            nextTick(() => queryInput.value?.focus());
        });

        return {
            query,
            isbn,
            titleQuery,
            queryInput,
            titleInput,
            loading,
            searchingLocal,
            localResults,
            localTotal,
            remoteResults,
            showCandidateReview,
            showSearchProgress,
            candidateReview,
            reviewSession,
            classification,
            originalInput,
            sourceStates,
            externalSearchVisible,
            isUnsupportedBarcode,
            canUseExternal,
            sourceLabel,
            sourceIcon,
            sourceStatusLabel,
            externalSourceSteps,
            candidateResults,
            normalizeISBN,
            classifyInput,
            search,
            searchTitle,
            skipCurrentSource,
            handleSourceAction,
            approveCandidateReview,
            cancelCandidateReview,
            openCandidateReview,
            openSearchProgress,
            openLookupPage,
            setComparisonCurrentRecord,
            resetSearch,
            switchToManualEntry,
            continueNow,
            emitManualEntry,
            focusQuery
        };
    },

    template: `
        <div class="find-notice">
            <div v-show="!showCandidateReview && !showSearchProgress">
            <h5 class="mb-3">
                <i class="bi bi-search me-2"></i>
                {{ $t('cataloging.find_notice_title') }}
            </h5>
            <p class="text-muted mb-3">{{ $t('cataloging.find_notice_help') }}</p>

            <form @submit.prevent="search">
                <label for="notice-search-input" class="form-label">
                    {{ $t('cataloging.find_notice_label') }}
                </label>
                <div class="input-group input-group-lg cataloging-search-actions">
                    <span class="input-group-text"><i class="bi bi-upc-scan"></i></span>
                    <input
                        id="notice-search-input"
                        ref="queryInput"
                        v-model="query"
                        type="text"
                        class="form-control"
                        :placeholder="$t('cataloging.find_notice_placeholder')"
                        :disabled="loading"
                        @keydown.enter.prevent="search"
                    />
                    <button type="submit" class="btn btn-primary" :disabled="loading || !query.trim()">
                        <span v-if="searchingLocal" class="spinner-border spinner-border-sm me-2"></span>
                        <i v-else class="bi bi-search me-2"></i>
                        {{ searchingLocal ? $t('common.searching') : $t('cataloging.lookup_button') }}
                    </button>
                </div>
            </form>

            <div v-if="isUnsupportedBarcode" class="alert alert-warning mt-4" data-testid="unsupported-barcode-message">
                <p class="mb-2"><strong>{{ $t('cataloging.unsupported_barcode_title') }}</strong></p>
                <p class="mb-2 small">{{ $t('cataloging.unsupported_barcode_help') }}</p>
                <form @submit.prevent="searchTitle">
                    <label for="title-search-input" class="form-label">{{ $t('cataloging.search_by_title') }}</label>
                    <div class="input-group">
                        <input id="title-search-input" ref="titleInput" v-model="titleQuery" class="form-control" :placeholder="$t('cataloging.title_search_placeholder')" @keydown.enter.prevent="searchTitle" />
                        <button type="submit" class="btn btn-outline-primary" :disabled="!titleQuery.trim()">
                            <i class="bi bi-search me-1"></i>{{ $t('cataloging.lookup_button') }}
                        </button>
                    </div>
                    <div class="small text-muted mt-2">{{ $t('cataloging.original_barcode', { barcode: originalInput }) }}</div>
                </form>
            </div>

            <div class="mt-3 d-flex flex-wrap gap-3 align-items-center">
                <button v-if="!externalSearchVisible" type="button" class="btn btn-link text-decoration-none p-0" @click="switchToManualEntry">
                    <i class="bi bi-pencil-square me-1"></i>{{ $t('cataloging.create_notice_manually') }}
                </button>
                <button v-if="externalSearchVisible" type="button" class="btn btn-link text-decoration-none p-0" @click="switchToManualEntry">
                    {{ $t('cataloging.continue_manual_entry') }}
                </button>
            </div>
            </div>
            <section v-if="showSearchProgress && sourceStates.length" class="mb-3" data-testid="search-progress-page">
                <SearchProgressPanel
                    data-testid="external-search-status"
                    stepper-test-id="external-search-stepper"
                    :busy="searchingLocal || externalSearchVisible"
                    :description="$t('cataloging.search_progress_description')"
                    :steps="externalSourceSteps"
                    :warning="sourceStates.some(state => state.status === 'error' || state.status === 'disabled')"
                    @step-action="handleSourceAction">
                    <template v-if="externalSearchVisible && !searchingLocal" #actions>
                        <button type="button" class="btn btn-sm btn-outline-primary" data-testid="force-continue-search"
                            @click="continueNow">
                            <i class="bi bi-fast-forward me-1" aria-hidden="true"></i>{{ $t('cataloging.continue_now') }}
                        </button>
                    </template>
                </SearchProgressPanel>
                <div class="d-flex justify-content-between gap-2 mt-3">
                    <button type="button" class="btn btn-sm btn-outline-secondary" data-testid="back-to-notice-lookup"
                        @click="openLookupPage">
                        <i class="bi bi-arrow-left me-1" aria-hidden="true"></i>{{ $t('cataloging.step_lookup') }}
                    </button>
                    <button v-if="!searchingLocal && !externalSearchVisible && candidateResults.length" type="button"
                        class="btn btn-sm btn-primary" data-testid="back-to-compare"
                        @click="openCandidateReview">
                        <i class="bi bi-arrow-left me-1" aria-hidden="true"></i>{{ $t('cataloging.back_to_compare') }}
                    </button>
                    <button v-if="!searchingLocal && !externalSearchVisible && !candidateResults.length"
                        type="button" class="btn btn-sm btn-primary" data-testid="continue-manual-from-progress"
                        @click="switchToManualEntry">
                        <i class="bi bi-pencil-square me-1" aria-hidden="true"></i>{{ $t('cataloging.continue_manual_entry') }}
                    </button>
                </div>
            </section>
            <section v-show="showCandidateReview" class="cataloging-notice-review" data-testid="notice-review-stage">
                <NoticeEnrichmentReviewModal
                    v-if="candidateReview"
                    v-show="showCandidateReview"
                    :key="reviewSession"
                    :preview="candidateReview"
                    :active="showCandidateReview"
                    :review-session="reviewSession"
                    :pending="externalSearchVisible"
                    context="cataloging"
                    @approve="approveCandidateReview"
                    @cancel="cancelCandidateReview"
                />
            </section>
        </div>
    `
});
