/** Configure search methods and candidate-field priorities for selected catalog notices. */

const { defineComponent, ref, computed, watch } = Vue;
const { useI18n } = VueI18n;
import { getSessionJSON, setSessionJSON } from '../../utils/storage.js';
import { NOTICE_ENRICHMENT_FIELDS } from '../../utils/noticeEnrichment.js';

const PREFERENCES_STORAGE_KEY = 'catalog_notice_enrichment_preferences';

export default defineComponent({
    name: 'NoticeEnrichmentSetupModal',
    props: {
        show: { type: Boolean, default: false },
        selectedCount: { type: Number, required: true },
        busy: { type: Boolean, default: false },
        settings: { type: Object, default: () => ({}) }
    },
    emits: ['close', 'start'],

    setup(props, { emit }) {
        const { t, locale } = useI18n();
        const savedPreferences = getSessionJSON(PREFERENCES_STORAGE_KEY, {});
        const providerOptions = computed(() => {
            const providerSettings = props.settings?.catalog_provider_settings || {};
            const order = props.settings?.catalog_provider_order || Object.keys(providerSettings);
            return Object.entries(providerSettings)
                .filter(([, settings]) => settings?.enabled !== false)
                .sort(([left], [right]) => order.indexOf(left) - order.indexOf(right))
                .map(([source]) => ({
                    value: source,
                    label: t(`cataloging.source_${source}`)
                }));
        });
        const availableFields = new Set(NOTICE_ENRICHMENT_FIELDS);
        const storedFields = Array.isArray(savedPreferences?.preferredFields)
            ? [...new Set(savedPreferences.preferredFields.filter(field => availableFields.has(field)))]
            : [];
        const fields = ref(storedFields);
        const selectedProviders = ref(Array.isArray(savedPreferences?.providers)
            ? [...new Set(savedPreferences.providers)] : []);
        const providerSelectionInitialized = ref(false);
        watch(providerOptions, options => {
            if (providerSelectionInitialized.value || !options.length) return;
            const available = new Set(options.map(provider => provider.value));
            const stored = Array.isArray(savedPreferences?.providers)
                ? [...new Set(savedPreferences.providers)].filter(source => available.has(source))
                : [];
            selectedProviders.value = stored.length
                ? stored
                : options.map(provider => provider.value);
            providerSelectionInitialized.value = true;
        }, { immediate: true });
        const hasSelectedProvider = computed(() => selectedProviders.value.length > 0);
        const useIdentifiers = ref(typeof savedPreferences?.useIdentifiers === 'boolean'
            ? savedPreferences.useIdentifiers : true);
        const useTitleAuthor = ref(typeof savedPreferences?.useTitleAuthor === 'boolean'
            ? savedPreferences.useTitleAuthor : true);
        const storedScore = Number(savedPreferences?.minimumMatchScore);
        const minimumMatchScore = ref(Number.isFinite(storedScore) && storedScore >= 50 && storedScore <= 100
            ? 50 + Math.round((storedScore - 50) / 5) * 5 : 75);
        const hasSearchMethod = computed(() => useIdentifiers.value || useTitleAuthor.value);
        const fieldOptions = computed(() => NOTICE_ENRICHMENT_FIELDS.map(value => ({
            value,
            label: t(`catalog.notice_enrichment.fields.${value}`)
        })).sort((left, right) => left.label.localeCompare(
            right.label,
            locale.value || undefined,
            { sensitivity: 'base' }
        )));
        const allFieldsSelected = computed(() => fields.value.length === NOTICE_ENRICHMENT_FIELDS.length);
        const toggleFields = () => {
            fields.value = allFieldsSelected.value ? [] : fieldOptions.value.map(field => field.value);
        };

        watch(
            [fields, selectedProviders, useIdentifiers, useTitleAuthor, minimumMatchScore],
            () => setSessionJSON(PREFERENCES_STORAGE_KEY, {
                preferredFields: fields.value,
                providers: selectedProviders.value,
                useIdentifiers: useIdentifiers.value,
                useTitleAuthor: useTitleAuthor.value,
                minimumMatchScore: minimumMatchScore.value
            }),
            { deep: true }
        );

        const start = () => {
            if (props.busy || !props.selectedCount || !hasSearchMethod.value || !hasSelectedProvider.value) return;
            emit('start', [...fields.value], {
                providers: [...selectedProviders.value],
                useIdentifiers: useIdentifiers.value,
                useTitleAuthor: useTitleAuthor.value,
                minimumMatchScore: minimumMatchScore.value
            });
        };

        return {
            t, fields, selectedProviders, providerOptions, hasSelectedProvider,
            useIdentifiers, useTitleAuthor, minimumMatchScore, hasSearchMethod,
            fieldOptions, allFieldsSelected, toggleFields, start
        };
    },

    template: `
        <div>
            <p class="text-muted">{{ t('catalog.notice_enrichment.selection_help', { count: selectedCount }) }}</p>
            <fieldset class="border rounded p-2 mb-2" :disabled="busy">
                <legend class="fs-6 fw-semibold mb-1">{{ t('catalog.notice_enrichment.search_methods_title') }}</legend>
                <div class="d-flex flex-wrap column-gap-3 row-gap-1">
                    <div class="form-check form-check-inline mb-0">
                        <input id="enrichment-use-identifiers" v-model="useIdentifiers" class="form-check-input"
                            type="checkbox" data-testid="enrichment-use-identifiers" />
                        <label class="form-check-label" for="enrichment-use-identifiers">
                            {{ t('catalog.notice_enrichment.search_identifiers') }}
                        </label>
                    </div>
                    <div class="form-check form-check-inline mb-0">
                        <input id="enrichment-use-title-author" v-model="useTitleAuthor" class="form-check-input"
                            type="checkbox" data-testid="enrichment-use-title-author" />
                        <label class="form-check-label" for="enrichment-use-title-author">
                            {{ t('catalog.notice_enrichment.search_title_author') }}
                        </label>
                    </div>
                </div>
                <div v-if="useTitleAuthor" class="d-flex flex-wrap align-items-center gap-2 mt-1">
                    <label for="enrichment-minimum-match-score" class="form-label small text-nowrap mb-0">
                        {{ t('catalog.notice_enrichment.minimum_match_score') }}
                    </label>
                    <div class="d-flex align-items-center flex-nowrap gap-2 flex-grow-1 min-w-0">
                        <input id="enrichment-minimum-match-score" v-model.number="minimumMatchScore"
                            class="form-range my-0 flex-grow-1 min-w-0" type="range" min="50" max="100" step="5"
                            :aria-valuetext="t('catalog.notice_enrichment.minimum_match_value', { score: minimumMatchScore })"
                            data-testid="enrichment-minimum-match-score" />
                        <output class="small text-nowrap flex-shrink-0" for="enrichment-minimum-match-score"
                            data-testid="enrichment-minimum-match-value">
                            {{ t('catalog.notice_enrichment.minimum_match_value', { score: minimumMatchScore }) }}
                        </output>
                    </div>
                </div>
                <p v-if="!hasSearchMethod" class="small text-danger mb-0" data-testid="enrichment-search-method-required">
                    {{ t('catalog.notice_enrichment.search_method_required') }}
                </p>
            </fieldset>
            <fieldset class="border rounded p-2 mb-2" :disabled="busy">
                <legend class="fs-6 fw-semibold mb-1">{{ t('catalog.notice_enrichment.providers_legend') }}</legend>
                <div v-if="providerOptions.length" class="d-flex flex-wrap column-gap-3 row-gap-1">
                    <div v-for="provider in providerOptions" :key="provider.value" class="form-check form-check-inline mb-0">
                        <input :id="'enrichment-provider-' + provider.value" v-model="selectedProviders"
                            class="form-check-input" type="checkbox" :value="provider.value"
                            :data-testid="'enrichment-provider-' + provider.value" />
                        <label class="form-check-label" :for="'enrichment-provider-' + provider.value">{{ provider.label }}</label>
                    </div>
                </div>
                <p v-else class="small text-muted mb-0" data-testid="enrichment-no-providers">
                    {{ t('catalog.notice_enrichment.no_providers_enabled') }}
                </p>
                <p class="small text-muted mb-0 mt-1" data-testid="enrichment-provider-help">
                    {{ t('catalog.notice_enrichment.provider_usage_help') }}
                </p>
                <p v-if="providerOptions.length && !hasSelectedProvider" class="small text-danger mb-0" data-testid="enrichment-provider-required">
                    {{ t('catalog.notice_enrichment.provider_required') }}
                </p>
            </fieldset>
            <fieldset :disabled="busy">
                <legend class="visually-hidden">{{ t('catalog.notice_enrichment.fields_legend') }}</legend>
                <div class="d-flex align-items-center justify-content-between gap-2 mb-1"
                    data-testid="preferred-fields-header">
                    <span class="fs-6 fw-semibold">{{ t('catalog.notice_enrichment.fields_legend') }}</span>
                    <button type="button" class="btn btn-sm btn-outline-primary flex-shrink-0" data-testid="toggle-enrichment-fields"
                        @click="toggleFields">
                        {{ t(allFieldsSelected ? 'catalog.notice_enrichment.deselect_all' : 'catalog.notice_enrichment.select_all') }}
                    </button>
                </div>
                <label class="visually-hidden" for="catalog-enrichment-preferred-fields">
                    {{ t('catalog.notice_enrichment.fields_legend') }}
                </label>
                <small class="form-text d-block mb-1">{{ t('catalog.notice_enrichment.fields_multiselect_help') }}</small>
                <select id="catalog-enrichment-preferred-fields" v-model="fields" class="form-select form-select-sm"
                    multiple size="5" data-testid="enrichment-preferred-fields">
                    <option v-for="field in fieldOptions" :key="field.value" :value="field.value">{{ field.label }}</option>
                </select>
            </fieldset>
            <div class="d-flex justify-content-end gap-2 mt-4">
                <button type="button" class="btn btn-outline-secondary" :disabled="busy" @click="$emit('close')">
                    {{ t('common.cancel') }}
                </button>
                <button type="button" class="btn btn-primary" data-testid="start-notice-enrichment"
                    :disabled="busy || !selectedCount || !hasSearchMethod || !hasSelectedProvider" @click="start">
                    <span v-if="busy" class="spinner-border spinner-border-sm me-1"></span>
                    <i v-else class="bi bi-cloud-download me-1"></i>{{ t('catalog.notice_enrichment.preview_button') }}
                </button>
            </div>
        </div>
    `
});
