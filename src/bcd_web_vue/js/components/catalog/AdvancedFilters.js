/**
 * AdvancedFilters Component
 * Availability, language, medium type filters for catalog
 */

const { defineComponent, ref, reactive, computed, watch } = Vue;
const { useI18n } = VueI18n;
import { parseCsv } from '../../utils/domain.js';
import {
    CATALOG_NOTICE_TEXT_FILTERS,
    DEFAULT_CATALOG_FILTERS,
} from '../../utils/catalogCqlFilters.js';
import FilterSelect from '../ui/FilterSelect.js';
import SuggestionInput from '../ui/SuggestionInput.js';
import ColumnSelector from './ColumnSelector.js';

export default defineComponent({
    name: 'AdvancedFilters',

    components: {
        FilterSelect,
        SuggestionInput,
        ColumnSelector
    },

    props: {
        filters: {
            type: Object,
            required: true
        },
        settings: {
            type: Object,
            default: null
        },
        shelfLocations: {
            type: Array,
            default: () => []
        },
        viewMode: {
            type: String,
            default: 'table'
        },
        visibleColumns: {
            type: Array,
            default: () => []
        },
        valueLoader: { type: Function, default: null },
        query: { type: String, default: '' }
    },

    emits: ['apply', 'update:view-mode', 'toggle-column', 'reset-columns'],

    setup(props, { emit }) {
        const { t } = useI18n();
        const showAdvanced = ref(false);
        const draftFilters = reactive({ ...props.filters });
        watch(() => props.filters, value => Object.assign(draftFilters, value), { deep: true });

        const availabilityOptions = [
            { value: 'all', label: t('catalog.all_items') },
            { value: 'available', label: t('catalog.available_only') },
            { value: 'borrowed', label: t('catalog.borrowed_only') },
            { value: 'reserved', label: t('catalog.reserved_only') }
        ];

        const statusOptions = [
            { value: 'available', label: t('item.status_available') },
            { value: 'on_loan', label: t('item.status_on_loan') },
            { value: 'on_hold', label: t('item.status_on_hold') },
            { value: 'in_repair', label: t('item.status_in_repair') },
            { value: 'lost', label: t('item.status_lost') },
            { value: 'withdrawn', label: t('item.status_withdrawn') }
        ];

        const conditionOptions = [
            { value: 'good', label: t('item.condition_good') },
            { value: 'damaged', label: t('item.condition_damaged') }
        ];

        const loanableOptions = [
            { value: 'true', label: t('catalog.loanable_yes') },
            { value: 'false', label: t('catalog.loanable_no') }
        ];

        const locationOptions = computed(() =>
            props.shelfLocations.map(loc => ({ value: loc, label: loc }))
        );

        const levelSuggestions = computed(() => parseCsv(props.settings?.catalog_levels));
        const languageSuggestions = computed(() => parseCsv(props.settings?.catalog_languages));
        const mediumTypeSuggestions = computed(() => parseCsv(props.settings?.catalog_medium_types));

        const updateFilter = (key, value) => {
            draftFilters[key] = value;
        };

        const applyFilters = () => {
            const appliedFilters = { ...draftFilters };
            emit('apply', appliedFilters);
        };

        const loadNoticeTextOptions = async (field, search) => {
            if (!field.suggestions || !props.valueLoader) return [];
            return props.valueLoader(field.index, search, props.query, field.key);
        };

        const clearFilters = () => {
            const clearedFilters = { ...DEFAULT_CATALOG_FILTERS };
            Object.assign(draftFilters, clearedFilters);
            emit('apply', clearedFilters);
        };

        const toggleAdvanced = () => {
            showAdvanced.value = !showAdvanced.value;
        };

        return {
            showAdvanced,
            availabilityOptions,
            statusOptions,
            conditionOptions,
            loanableOptions,
            locationOptions,
            levelSuggestions,
            languageSuggestions,
            mediumTypeSuggestions,
            noticeTextFilters: CATALOG_NOTICE_TEXT_FILTERS,
            draftFilters,
            updateFilter,
            applyFilters,
            loadNoticeTextOptions,
            clearFilters,
            toggleAdvanced,
            t
        };
    },

    template: `
        <div class="card mb-3">
            <div class="card-body">
                <div class="row g-3 catalog-filter-controls">
                    <!-- Availability Filter -->
                    <div class="col-md-4 availability-filter">
                        <label class="form-label">{{ t('catalog.filter_availability') }}</label>
                        <filter-select
                            :model-value="draftFilters.availability"
                            :options="availabilityOptions"
                            :show-placeholder="false"
                            @update:model-value="updateFilter('availability', $event)"
                        />
                    </div>

                    <!-- Advanced Filters Toggle & View Mode -->
                    <div class="col-md-8 d-flex align-items-end justify-content-between">
                        <div class="catalog-filter-actions">
                            <button
                                type="button"
                                class="btn btn-outline-primary me-2"
                                @click="toggleAdvanced"
                            >
                                <i class="bi bi-funnel"></i>
                                {{ t('catalog.advanced_filters') }}
                                <i :class="showAdvanced ? 'bi-chevron-up' : 'bi-chevron-down'" class="ms-1"></i>
                            </button>
                            <button
                                type="button"
                                class="btn btn-outline-secondary"
                                @click="clearFilters"
                            >
                                <i class="bi bi-x-circle"></i>
                                {{ t('catalog.clear_filters') }}
                            </button>
                            <button
                                type="button"
                                class="btn btn-primary"
                                @click="applyFilters"
                            >
                                {{ t('catalog.apply_filters') }}
                            </button>
                        </div>
                        <div class="d-flex gap-2">
                            <div class="btn-group btn-group-sm" role="group">
                                <button
                                    type="button"
                                    :class="['btn', viewMode === 'table' ? 'btn-primary' : 'btn-outline-primary']"
                                    @click="$emit('update:view-mode', 'table')"
                                    :title="t('catalog.table_view') || 'Vue tableau'"
                                >
                                    <i class="bi bi-table"></i>
                                </button>
                                <button
                                    type="button"
                                    :class="['btn', viewMode === 'cards' ? 'btn-primary' : 'btn-outline-primary']"
                                    @click="$emit('update:view-mode', 'cards')"
                                    :title="t('catalog.card_view') || 'Vue cartes'"
                                >
                                    <i class="bi bi-grid-3x3-gap"></i>
                                </button>
                            </div>
                            <column-selector
                                v-if="viewMode === 'table'"
                                :visible-columns="visibleColumns"
                                @toggle-column="$emit('toggle-column', $event)"
                                @reset="$emit('reset-columns')"
                            />
                        </div>
                    </div>
                </div>

                <!-- Advanced Filters Section -->
                <div v-if="showAdvanced" class="row g-3 mt-2">
                    <!-- Copy status -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.item_status') }}</label>
                        <filter-select
                            :model-value="draftFilters.status"
                            :options="statusOptions"
                            :placeholder="t('catalog.all_items')"
                            @update:model-value="updateFilter('status', $event)"
                        />
                    </div>

                    <!-- Copy condition -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.item_condition') }}</label>
                        <filter-select
                            :model-value="draftFilters.condition"
                            :options="conditionOptions"
                            :placeholder="t('catalog.all_items')"
                            @update:model-value="updateFilter('condition', $event)"
                        />
                    </div>

                    <!-- Loanability -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.loanable') }}</label>
                        <filter-select
                            :model-value="draftFilters.loanable"
                            :options="loanableOptions"
                            :placeholder="t('catalog.all_items')"
                            @update:model-value="updateFilter('loanable', $event)"
                        />
                    </div>

                    <!-- Medium Type -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.medium_type') || 'Support' }}</label>
                        <suggestion-input
                            class="form-control"
                            :model-value="draftFilters.medium_type"
                            :options="mediumTypeSuggestions"
                            @update:model-value="updateFilter('medium_type', $event)"
                            :placeholder="t('catalog.medium_type') || 'Support'"
                        />
                    </div>

                    <!-- Level -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('bibliographic.level') }}</label>
                        <suggestion-input
                            class="form-control"
                            :model-value="draftFilters.level"
                            :options="levelSuggestions"
                            @update:model-value="updateFilter('level', $event)"
                            :placeholder="t('bibliographic.level')"
                        />
                    </div>

                    <!-- Language -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.language') }}</label>
                        <suggestion-input
                            class="form-control"
                            :model-value="draftFilters.language"
                            :options="languageSuggestions"
                            @update:model-value="updateFilter('language', $event)"
                            :placeholder="t('catalog.language')"
                        />
                    </div>

                    <!-- Acquisition dates -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.acquired_after') }}</label>
                        <input
                            type="date"
                            class="form-control"
                            :value="draftFilters.acquired_after"
                            @input="updateFilter('acquired_after', $event.target.value)"
                        />
                    </div>
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.acquired_before') }}</label>
                        <input
                            type="date"
                            class="form-control"
                            :value="draftFilters.acquired_before"
                            @input="updateFilter('acquired_before', $event.target.value)"
                        />
                    </div>

                    <!-- Publication years -->
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.publication_year_min') }}</label>
                        <input
                            type="number"
                            class="form-control"
                            min="0"
                            :value="draftFilters.publication_year_min"
                            @input="updateFilter('publication_year_min', $event.target.value)"
                        />
                    </div>
                    <div class="col-md-3">
                        <label class="form-label">{{ t('catalog.publication_year_max') }}</label>
                        <input
                            type="number"
                            class="form-control"
                            min="0"
                            :value="draftFilters.publication_year_max"
                            @input="updateFilter('publication_year_max', $event.target.value)"
                        />
                    </div>
                    <div v-for="field in noticeTextFilters" :key="field.key" class="col-md-3">
                        <label class="form-label" :for="'catalog-filter-' + field.key">
                            {{ t(field.labelKey) }}
                        </label>
                        <suggestion-input
                            v-if="field.suggestions"
                            :id="'catalog-filter-' + field.key"
                            class="form-control"
                            :model-value="draftFilters[field.key] || ''"
                            :options-loader="search => loadNoticeTextOptions(field, search)"
                            @update:model-value="updateFilter(field.key, $event)"
                        />
                        <input
                            v-else
                            :id="'catalog-filter-' + field.key"
                            type="text"
                            class="form-control"
                            :value="draftFilters[field.key] || ''"
                            @input="updateFilter(field.key, $event.target.value)"
                        />
                    </div>
                </div>
            </div>
        </div>
    `
});
