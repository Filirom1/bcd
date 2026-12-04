/** Filterable, grouped usage analysis for the current loanable collection. */

const { defineComponent, ref, reactive, computed, watch, onMounted, onBeforeUnmount, nextTick } = Vue;
const { useI18n } = VueI18n;
import { apiClient } from '../../api/client.js';
import AutocompleteInput from '../ui/AutocompleteInput.js';
import DataTable from '../ui/DataTable.js';
import Pagination from '../ui/Pagination.js';
import ReportHeader from '../ui/ReportHeader.js';
import RecordCell from '../catalog/RecordCell.js';
import ComparisonMetricCell from './ComparisonMetricCell.js';
import BreakdownPanel from './BreakdownPanel.js';
import PubYearPanel from './PubYearPanel.js';
import MetricDistributionPanel from './MetricDistributionPanel.js';
import { printPaginatedSelection } from '../../utils/printSelection.js';
import AdminDropdown from '../admin/AdminDropdown.js';
import {
    consumeSelectionTransfer, navigateWithSelectionTransfer, withoutSelectionTransfer,
} from '../../composables/useSelectionTransfer.js';

const FILTER_FIELDS = ['shelf', 'medium_type', 'level', 'target_audience', 'author', 'collection', 'reader_age'];
const FACET_OPTION_FIELDS = [...FILTER_FIELDS, 'language', 'condition', 'publication_year', 'acquisition_year', 'crew_score'];
const PAGE_SIZE = 25;
const SNAPSHOT_REFRESH_PROMPT_AGE_MS = 30 * 24 * 60 * 60 * 1000;
const isSnapshotOlderThanPromptAge = builtAt => {
    const builtAtMs = Date.parse(builtAt || '');
    return Number.isFinite(builtAtMs) && Date.now() - builtAtMs > SNAPSHOT_REFRESH_PROMPT_AGE_MS;
};
const COLUMN_PREFERENCES_KEY = 'bcd_usage_columns';
const FACET_PANEL_PREFERENCES_KEY = 'bcd_usage_facet_panels';
const FACET_PANEL_IDS = ['shelf', 'medium_type', 'collection', 'target_audience', 'level', 'author', 'reader_age', 'language', 'condition', 'last_inventory', 'rotation', 'publication_year', 'acquisition_year'];
const METRIC_FACET_KEYS = ['copy_count', 'loan_count', 'loan_count_730d', 'loan_count_all', 'rotation_730d', 'rotation', 'loan_share', 'holdings_share', 'inactive_proportion', 'crew_score'];
const DEFAULT_FACET_PANELS = {
    shelf: true,
    medium_type: true,
    collection: true,
    target_audience: false,
    level: false,
    author: false,
    reader_age: true,
    language: false,
    condition: false,
    last_inventory: false,
    rotation: true,
    publication_year: false,
    acquisition_year: false,
};
const USAGE_COLUMN_KEYS = [
    'title_count', 'copy_count', 'loan_count', 'rotation',
    'loan_share', 'holdings_share', 'inactive_proportion',
    'condition', 'shelf_location', 'acquisition_date', 'last_inventoried_at', 'publication_year', 'crew_score',
];
const COMPARISON_TREND_METRICS = {
    loan_count: 'loans',
    rotation: 'rotation',
    loan_share: 'loanShare',
    inactive_proportion: 'inactive',
};
const COMPARISON_COLUMN_KEYS = new Set([
    'title', 'loan_count', 'rotation', 'loan_share', 'inactive_proportion',
]);
export default defineComponent({
    name: 'UsageReport',
    components: { AdminDropdown, AutocompleteInput, BreakdownPanel, ComparisonMetricCell, DataTable, MetricDistributionPanel, Pagination, PubYearPanel, ReportHeader, RecordCell },
    setup() {
        const { t, locale } = useI18n();
        const route = VueRouter.useRoute();
        const router = VueRouter.useRouter();
        const comparisonMode = ref('none');
        const isComparison = computed(() => comparisonMode.value !== 'none');
        const groupBy = ref('title');
        const period = ref('school_year_to_date');
        const selectedColumnSets = reactive({
            usage: ['title_count', 'copy_count', 'loan_count', 'rotation'],
            comparison: ['loan_count', 'rotation', 'loan_share', 'inactive_proportion'],
        });
        let columnPreferencesCustomized = false;
        const showColumnDropdown = ref(false);
        const showFacetPanelDropdown = ref(false);
        const focusCollectionOpen = ref(false);
        const facetPanelVisibility = reactive({ ...DEFAULT_FACET_PANELS });
        const selectedMetricFacet = ref('rotation');
        const metricRangeKeys = METRIC_FACET_KEYS.flatMap(key => [`${key}_min`, `${key}_max`]);
        const facetPanelOptions = computed(() => [
            ['shelf', t('reports.usage.filter_shelf')],
            ['medium_type', t('reports.mostBorrowed.bySupport')],
            ['collection', t('reports.mostBorrowed.byGenre')],
            ['target_audience', t('reports.mostBorrowed.byAudience')],
            ['level', t('reports.usage.filter_level')],
            ['author', t('reports.usage.filter_author')],
            ['reader_age', t('reports.usage.filter_reader_age')],
            ['language', t('reports.usage.language')],
            ['condition', t('reports.usage.condition')],
            ['last_inventory', t('reports.usage.lastInventory')],
            ['rotation', t('reports.usage.quantitativeMetrics')],
            ['publication_year', t('reports.pubYear.label')],
            ['acquisition_year', t('reports.collectionReport.histoAcqYear')],
        ]);
        const visibleFacetPanels = computed(() => FACET_PANEL_IDS.filter(id =>
            facetPanelVisibility[id]
            && (id !== 'rotation' || (groupBy.value !== 'author' && !isComparison.value))
            && (id !== 'last_inventory' || groupBy.value === 'item')));
        const startDate = ref('');
        const endDate = ref('');
        const draftStartDate = ref('');
        const draftEndDate = ref('');
        const previousStartDate = ref('');
        const previousEndDate = ref('');
        const sortBy = ref('loans');
        const direction = ref('desc');
        const page = ref(0);
        const pageSize = ref(PAGE_SIZE);
        const reportSearch = ref('');
        const draftReportSearch = ref('');
        const filters = reactive({ shelf: [], medium_type: [], level: [], target_audience: [], author: [], collection: [], reader_age: [] });
        const advanced = reactive({ publication_year_min: '', publication_year_max: '', copy_count_min: '', copy_count_max: '', loan_count_min: '', loan_count_max: '', loan_count_730d_min: '', loan_count_730d_max: '', loan_count_all_min: '', loan_count_all_max: '', rotation_730d_min: '', rotation_730d_max: '', rotation_min: '', rotation_max: '', loan_share_min: '', loan_share_max: '', holdings_share_min: '', holdings_share_max: '', inactive_proportion_min: '', inactive_proportion_max: '', crew_score_min: '', crew_score_max: '', include_missing_publication_year: false, acquired_from: '', acquired_to: '', include_missing_acquisition_date: false, only_missing_last_inventoried_at: false, language: '', condition: '' });
        const draftFilters = reactive({ shelf: [], medium_type: [], level: [], target_audience: [], author: [], collection: [], reader_age: [] });
        const draftAdvanced = reactive({ publication_year_min: '', publication_year_max: '', copy_count_min: '', copy_count_max: '', loan_count_min: '', loan_count_max: '', loan_count_730d_min: '', loan_count_730d_max: '', loan_count_all_min: '', loan_count_all_max: '', rotation_730d_min: '', rotation_730d_max: '', rotation_min: '', rotation_max: '', loan_share_min: '', loan_share_max: '', holdings_share_min: '', holdings_share_max: '', inactive_proportion_min: '', inactive_proportion_max: '', crew_score_min: '', crew_score_max: '', include_missing_publication_year: false, acquired_from: '', acquired_to: '', include_missing_acquisition_date: false, only_missing_last_inventoried_at: false, language: '', condition: '' });
        const searches = reactive(Object.fromEntries(FILTER_FIELDS.map(field => [field, ''])));
        const options = reactive(Object.fromEntries(FACET_OPTION_FIELDS.map(field => [field, []])));
        const facetRequestSignatures = Object.fromEntries(FACET_OPTION_FIELDS.map(field => [field, null]));
        const facetMetric = computed(() => ({
            titles: 'title_count', copies: 'copy_count', loans: 'loan_count',
            previous_loans: 'previous_loan_count', loan_change: 'loan_change',
            rotation: 'rotation', loan_share: 'loan_share', holdings_share: 'holdings_share',
            inactive_proportion: 'inactive_proportion', crew_score: 'crew_score',
        }[sortBy.value] || 'copy_count'));
        const facetMetricLabel = computed(() => ({
            copy_count: t('reports.usage.copies'),
            title_count: t('reports.usage.titles'),
            loan_count: t('reports.usage.loans'),
            previous_loan_count: t('reports.usage.facetPreviousLoans'),
            loan_change: t('reports.usage.facetLoanChange'),
            rotation: t('reports.usage.rotation'),
            loan_share: t('reports.usage.loanShare'),
            holdings_share: t('reports.usage.holdingsShare'),
            inactive_proportion: t('reports.usage.inactive'),
            crew_score: t('reports.crew.score'),
        }[facetMetric.value] || t('reports.usage.copies')));
        const formatFacetMetricValue = value => {
            if (['loan_share', 'holdings_share', 'inactive_proportion'].includes(facetMetric.value)) {
                return formatPercent(value);
            }
            if (facetMetric.value === 'rotation') return formatRatio(value);
            return formatNumber(value);
        };
        const graphicalFacetRows = field => {
            const rows = options[field]
                .map(option => ({
                    value: option.key,
                    count: option.facet_value ?? option.copy_count,
                    copyCount: option.copy_count,
                }))
                .sort((left, right) => right.count - left.count);
            const supportsMissingFilter = ['shelf', 'medium_type', 'level', 'target_audience', 'author', 'collection', 'language'].includes(field);
            const missing = rows.find(row => row.value === '__missing__')
                || { value: '__missing__', count: 0, copyCount: 0 };
            missing.disabled = !supportsMissingFilter || missing.copyCount <= 0;
            const visible = rows.filter(row => row.value !== '__missing__');
            if (field === 'reader_age') {
                visible.sort((left, right) => Number(left.value) - Number(right.value));
            } else {
                visible.splice(10);
            }
            return [...visible, missing];
        };
        const metricFacetOptions = computed(() => METRIC_FACET_KEYS
            .filter(key => key !== 'rotation' || groupBy.value === 'title')
            .filter(key => key !== 'rotation_730d' || ['item', 'title'].includes(groupBy.value))
            .filter(key => key !== 'crew_score' || groupBy.value === 'item')
            .map(key => ({
                value: key,
                label: ({
                    copy_count: t('reports.usage.copies'),
                    loan_count: t('reports.usage.loans'),
                    loan_count_730d: t('reports.usage.loans730d'),
                    loan_count_all: t('reports.usage.loansAllTime'),
                    rotation_730d: t('reports.usage.rotation730d'),
                    rotation: t('reports.tauxRotation.label'),
                    loan_share: t('reports.usage.loanShare'),
                    holdings_share: t('reports.usage.holdingsShare'),
                    inactive_proportion: t('reports.usage.inactive'),
                    crew_score: t('reports.crew.scoreHistogram'),
                })[key],
            })));
        const crewScoreMetricHistogram = computed(() => {
            const counts = Object.fromEntries(options.crew_score
                .filter(option => /^\d+$/.test(option.key))
                .map(option => [Number(option.key), option.facet_value ?? option.copy_count]));
            const bins = Array.from({ length: 10 }, (_, score) => ({
                start: score, end: score, count: counts[score] || 0,
            }));
            return {
                min_value: 0,
                max_value: 9,
                value_count: bins.reduce((total, bin) => total + bin.count, 0),
                missing_count: 0,
                bins,
            };
        });
        const metricFacetHistogram = computed(() => selectedMetricFacet.value === 'crew_score'
            ? crewScoreMetricHistogram.value
            : report.value?.metric_histograms?.[selectedMetricFacet.value] || { bins: [], value_count: 0 });
        const metricFacetMin = computed(() => {
            const value = draftAdvanced[`${selectedMetricFacet.value}_min`];
            return value === '' ? null : Number(value);
        });
        const metricFacetMax = computed(() => {
            const value = draftAdvanced[`${selectedMetricFacet.value}_max`];
            return value === '' ? null : Number(value);
        });
        const metricFacetScale = computed(() =>
            ['loan_share', 'holdings_share', 'inactive_proportion'].includes(selectedMetricFacet.value) ? 100 : 1);
        const metricFacetSuffix = computed(() => metricFacetScale.value === 100 ? '%' : '');
        const metricFacetStep = computed(() => metricFacetScale.value === 100
            || ['copy_count', 'loan_count', 'crew_score'].includes(selectedMetricFacet.value)
            ? 1 : 0.1);
        const setMetricFacet = value => { selectedMetricFacet.value = value; };
        const setMetricFacetBound = (bound, value) => {
            const field = `${selectedMetricFacet.value}_${bound}`;
            draftAdvanced[field] = value == null ? '' : String(value);
        };
        watch(metricFacetOptions, options => {
            if (!options.some(option => option.value === selectedMetricFacet.value)) {
                selectedMetricFacet.value = options[0]?.value || 'copy_count';
            }
        }, { immediate: true });
        const publicationYearHistogram = computed(() => options.publication_year
            .filter(option => /^\d{1,4}$/.test(option.key))
            .map(option => ({ bin: Number(option.key), count: option.facet_value ?? option.copy_count }))
            .sort((left, right) => left.bin - right.bin));
        const publicationYearMissingCount = computed(() =>
            options.publication_year.find(option => option.key === '__missing__')?.facet_value
            ?? options.publication_year.find(option => option.key === '__missing__')?.copy_count ?? 0);
        const publicationYearModelMin = computed(() => draftAdvanced.publication_year_min === ''
            ? null : Number(draftAdvanced.publication_year_min));
        const publicationYearModelMax = computed(() => draftAdvanced.publication_year_max === ''
            ? null : Number(draftAdvanced.publication_year_max));
        const acquisitionYearHistogram = computed(() => options.acquisition_year
            .filter(option => /^\d{4}$/.test(option.key))
            .map(option => ({ bin: Number(option.key), count: option.facet_value ?? option.copy_count }))
            .sort((left, right) => left.bin - right.bin));
        const acquisitionYearMissingCount = computed(() => options.acquisition_year
            .find(option => option.key === '__missing__')?.facet_value
            ?? options.acquisition_year.find(option => option.key === '__missing__')?.copy_count
            ?? report.value?.coverage?.acquisition_date?.missing_copy_count ?? 0);
        const acquisitionYearModelMin = computed(() => draftAdvanced.acquired_from
            ? Number(draftAdvanced.acquired_from.slice(0, 4)) : null);
        const acquisitionYearModelMax = computed(() => draftAdvanced.acquired_to
            ? Number(draftAdvanced.acquired_to.slice(0, 4)) : null);
        const facetErrors = reactive(Object.fromEntries(FACET_OPTION_FIELDS.map(field => [field, false])));
        const optionRequestIds = Object.fromEntries(FACET_OPTION_FIELDS.map(field => [field, 0]));
        const optionControllers = Object.fromEntries(FACET_OPTION_FIELDS.map(field => [field, null]));
        const report = ref(null);
        const comparison = ref(null);
        const loading = ref(false);
        const refreshLoading = ref(false);
        const refreshError = ref(false);
        const needsSnapshotRefresh = ref(false);
        const exportLoading = ref(false);
        const printLoading = ref(false);
        const actionError = ref('');
        const error = ref(false);
        const dateError = ref(false);
        let requestId = 0;
        let reportController = null;
        let reportStateVersion = 0;
        let lastWrittenQuery = null;
        let printController = null;

        const groupOptions = computed(() => [
            ['item', t('reports.usage.groupItem')],
            ['title', t('reports.usage.groupTitle')], ['shelf', t('reports.usage.groupShelf')],
            ['medium_type', t('reports.usage.groupType')], ['target_audience', t('reports.usage.groupAudience')],
            ['level', t('reports.usage.groupLevel')],
            ['author', t('reports.usage.groupAuthor')], ['collection', t('reports.usage.groupCollection')],
        ]);
        const periodOptions = computed(() => [
            ['school_year_to_date', t('reports.usage.periodAcademic')],
            ['calendar_year_to_date', t('reports.usage.periodCalendar')],
            ['last_7_days', t('reports.period.last7Days')],
            ['last_30_days', t('reports.period.last30Days')],
            ['last_365_days', t('reports.usage.period12')],
            ['last_730_days', t('reports.usage.period24')],
            ['all', t('reports.usage.periodAll')],
            ['custom', t('reports.usage.periodCustom')],
        ]);
        const sortOptions = computed(() => isComparison.value ? [
            ['loans:desc', t('reports.usage.comparisonSortCurrentDesc')],
            ['loans:asc', t('reports.usage.comparisonSortCurrentAsc')],
            ['previous_loans:desc', t('reports.usage.comparisonSortPreviousDesc')],
            ['previous_loans:asc', t('reports.usage.comparisonSortPreviousAsc')],
            ['loan_change:desc', t('reports.usage.comparisonSortChangeDesc')],
            ['loan_change:asc', t('reports.usage.comparisonSortChangeAsc')],
            ['titles:desc', t('reports.usage.mostTitles')],
            ['titles:asc', t('reports.usage.leastTitles')],
            ['copies:desc', t('reports.usage.mostCopies')],
            ['copies:asc', t('reports.usage.leastCopies')],
            ['label:asc', t('reports.usage.labelSort')],
        ] : [
            ['loans:desc', t('reports.usage.mostLoans')], ['loans:asc', t('reports.usage.leastLoans')],
            ['rotation:desc', t('reports.usage.highestRotation')], ['rotation:asc', t('reports.usage.lowestRotation')],
            ['titles:desc', t('reports.usage.mostTitles')], ['titles:asc', t('reports.usage.leastTitles')],
            ['copies:desc', t('reports.usage.mostCopies')], ['copies:asc', t('reports.usage.leastCopies')],
            ['loan_share:desc', t('reports.usage.highestLoanShare')], ['loan_share:asc', t('reports.usage.lowestLoanShare')],
            ['holdings_share:desc', t('reports.usage.highestHoldingsShare')], ['holdings_share:asc', t('reports.usage.lowestHoldingsShare')],
            ['inactive_proportion:desc', t('reports.usage.highestInactive')], ['inactive_proportion:asc', t('reports.usage.lowestInactive')],
            ...(groupBy.value === 'item'
                ? [['crew_score:desc', t('reports.crew.highScore')], ['crew_score:asc', t('reports.crew.score')]] : []),
            ['label:asc', t('reports.usage.labelSort')],
        ]);
        const columnOptions = computed(() => {
            const options = [
                ['title_count', t('reports.usage.titles')],
                ['copy_count', t('reports.usage.copies')],
                ['loan_count', t('reports.usage.loans')],
                ['rotation', t('reports.usage.rotation')],
                ['loan_share', t('reports.usage.loanShare')],
                ['holdings_share', t('reports.usage.holdingsShare')],
                ['inactive_proportion', t('reports.usage.inactive')],
            ];
            if (groupBy.value === 'item') {
                options.push(
                    ['title', t('reports.usage.copyTitle')],
                    ['crew_score', t('reports.crew.score')],
                    ['condition', t('reports.usage.condition')],
                    ['shelf_location', t('reports.usage.filter_shelf')],
                    ['acquisition_date', t('reports.usage.acquiredFrom')],
                    ['last_inventoried_at', t('reports.crew.lastInventoried')],
                    ['publication_year', t('reports.crew.pubYear')],
                );
            }
            if (!isComparison.value && !comparison.value) return options;
            return options.filter(([key]) => COMPARISON_COLUMN_KEYS.has(key));
        });
        const normalizeColumns = (values, allowed) => Array.isArray(values)
            ? [...new Set(values.filter(key => allowed.includes(key)))]
            : null;
        const loadColumnPreferences = () => {
            const defaults = ['title_count', 'copy_count', 'loan_count', 'rotation'];
            try {
                const saved = localStorage.getItem(COLUMN_PREFERENCES_KEY);
                if (saved !== null) {
                    const parsed = JSON.parse(saved);
                    columnPreferencesCustomized = true;
                    return normalizeColumns(parsed?.usage, USAGE_COLUMN_KEYS) ?? defaults;
                }
            } catch (caughtError) {
                console.error('usage column preference error', caughtError);
            }
            return defaults;
        };
        const saveColumnPreferences = () => {
            try {
                localStorage.setItem(COLUMN_PREFERENCES_KEY, JSON.stringify({ usage: selectedColumnSets.usage }));
            } catch (caughtError) {
                console.error('usage column preference error', caughtError);
            }
        };
        const selectedColumns = computed({
            get: () => (isComparison.value ? selectedColumnSets.comparison : selectedColumnSets.usage),
            set: values => {
                const target = isComparison.value ? 'comparison' : 'usage';
                selectedColumnSets[target] = [...new Set(values)]
                    .filter(key => columnOptions.value.some(([option]) => option === key));
            },
        });
        const toggleSelectedColumn = (key, checked) => {
            columnPreferencesCustomized = true;
            const columns = new Set(selectedColumns.value);
            if (checked) columns.add(key);
            else columns.delete(key);
            selectedColumns.value = [...columns];
        };
        const resetSelectedColumns = () => {
            columnPreferencesCustomized = true;
            selectedColumns.value = isComparison.value
                ? ['loan_count', 'rotation', 'loan_share', 'inactive_proportion']
                : ['title_count', 'copy_count', 'loan_count', 'rotation'];
            showColumnDropdown.value = false;
        };
        const selectedSort = computed({
            get: () => `${sortBy.value}:${direction.value}`,
            set: value => { [sortBy.value, direction.value] = value.split(':'); },
        });
        const sortColumnKey = computed(() => ({
            label: 'label',
            titles: 'title_count',
            copies: 'copy_count',
            loans: 'loan_count',
            previous_loans: 'loan_count',
            loan_change: 'loan_count',
            rotation: 'rotation',
            loan_share: 'loan_share',
            holdings_share: 'holdings_share',
            inactive_proportion: 'inactive_proportion',
            crew_score: 'crew_score',
        }[sortBy.value] || ''));
        const totalPages = computed(() => Math.max(1, Math.ceil(
            (comparison.value?.pagination?.total ?? report.value?.pagination?.total ?? 0) / pageSize.value
        )));
        const usageColumns = computed(() => {
            const comparisonVisible = isComparison.value || Boolean(comparison.value);
            return [
                {
                key: 'label',
                label: comparisonVisible
                    ? t('reports.usage.group')
                    : groupOptions.value.find(([value]) => value === groupBy.value)?.[1] || t('reports.usage.group'),
                tooltip: t('reports.usage.columnHelp.label'), sortable: true, width: '20%',
                headerClass: { 'usage-sorted-column': sortColumnKey.value === 'label' },
                },
                ...columnOptions.value
                    .filter(([key]) => selectedColumns.value.includes(key))
                    .filter(([key]) => !comparisonVisible || COMPARISON_COLUMN_KEYS.has(key))
                    .map(([key, label]) => ({
                        key,
                        label,
                        tooltip: t(`reports.usage.columnHelp.${key}`),
                        headerClass: ['text-end', { 'usage-sorted-column': sortColumnKey.value === key }],
                        sortable: !comparisonVisible || ['loan_count', 'rotation'].includes(key),
                    })),
            ];
        });
        const canSelectUsageRows = computed(() => ['title', 'item'].includes(groupBy.value));
        const usageTableColumns = computed(() => canSelectUsageRows.value
            ? [{ key: 'selection', label: '', tooltip: t('reports.usage.selectVisibleRows'), sortable: false, width: '3rem', headerClass: 'text-center' }, ...usageColumns.value]
            : usageColumns.value);
        const selectedReportRows = ref(new Map());
        const scopedBarcodes = ref([]);
        const draftBarcodeFilter = ref('');
        const selectionTransferError = ref(false);
        const getUsageEntityId = row => groupBy.value === 'title' ? row.title_id : row.item_id;
        const selectableVisibleRows = computed(() => rows.value.filter(row => {
            const id = getUsageEntityId(row);
            return id != null && String(id).trim() !== '';
        }));
        const selectedUsageRowCount = computed(() => selectedReportRows.value.size);
        const allVisibleUsageRowsSelected = computed(() => selectableVisibleRows.value.length > 0
            && selectableVisibleRows.value.every(row => selectedReportRows.value.has(String(getUsageEntityId(row)))));
        const toggleUsageRow = (row, checked) => {
            const id = getUsageEntityId(row);
            if (id == null || String(id).trim() === '') return;
            const next = new Map(selectedReportRows.value);
            if (checked) next.set(String(id), row);
            else next.delete(String(id));
            selectedReportRows.value = next;
        };
        const toggleVisibleUsageRows = checked => {
            const next = new Map(selectedReportRows.value);
            for (const row of selectableVisibleRows.value) {
                const id = String(getUsageEntityId(row));
                if (checked) next.set(id, row);
                else next.delete(id);
            }
            selectedReportRows.value = next;
        };
        const clearUsageSelection = () => {
            selectedReportRows.value = new Map();
            selectionTransferError.value = false;
        };
        const reportSelectionScope = computed(() => JSON.stringify({
            groupBy: groupBy.value,
            period: period.value,
            startDate: startDate.value,
            endDate: endDate.value,
            comparisonMode: comparisonMode.value,
            previousStartDate: previousStartDate.value,
            previousEndDate: previousEndDate.value,
            scopedBarcodes: scopedBarcodes.value,
            filters,
            advanced,
            reportSearch: reportSearch.value,
        }));
        watch(reportSelectionScope, (next, previous) => {
            if (previous !== undefined && next !== previous) clearUsageSelection();
        });
        const selectedUsageRows = computed(() => [...selectedReportRows.value.values()]);
        const applyBarcodeFilter = () => {
            scopedBarcodes.value = [...new Set(draftBarcodeFilter.value
                .split(/[\s,;]+/)
                .map(barcode => barcode.trim())
                .filter(Boolean))];
            page.value = 0;
        };
        const clearBarcodeFilter = () => {
            scopedBarcodes.value = [];
            draftBarcodeFilter.value = '';
            page.value = 0;
        };
        const handleTransferToCatalog = async () => {
            const recordIds = [...new Set(selectedUsageRows.value
                .map(row => Number(row.title_id ?? (groupBy.value === 'title' ? row.key : NaN)))
                .filter(id => Number.isInteger(id) && id > 0))];
            if (!recordIds.length) return;
            try {
                await navigateWithSelectionTransfer(router, {
                    target: 'catalog', source: 'reports', record_ids: recordIds,
                });
                selectionTransferError.value = false;
            } catch {
                selectionTransferError.value = true;
            }
        };
        const handleTransferToInventory = async () => {
            const transfer = groupBy.value === 'item'
                ? { target: 'inventory', source: 'reports', item_ids: selectedUsageRows.value
                    .map(row => String(row.item_id ?? row.key ?? '').trim()).filter(Boolean) }
                : { target: 'inventory', source: 'reports', record_ids: selectedUsageRows.value
                    .map(row => Number(row.title_id ?? row.key)).filter(id => Number.isInteger(id) && id > 0) };
            const ids = transfer.item_ids || transfer.record_ids;
            if (!ids.length) return;
            try {
                await navigateWithSelectionTransfer(router, transfer);
                selectionTransferError.value = false;
            } catch {
                selectionTransferError.value = true;
            }
        };
        const rows = computed(() => comparison.value?.groups || report.value?.groups || []);
        const comparisonTrendScaleMaxima = computed(() => {
            const maxima = {
                loan_count: 0,
                rotation: 0,
                loan_share: 1,
                inactive_proportion: 1,
            };
            for (const row of rows.value) {
                for (const point of row.trend || []) {
                    for (const key of ['loan_count', 'rotation']) {
                        if (Number.isFinite(point[key])) maxima[key] = Math.max(maxima[key], point[key]);
                    }
                }
            }
            return maxima;
        });
        const comparisonTrendScaleMax = key => Math.max(comparisonTrendScaleMaxima.value[key] || 0, 1);
        const coverageRows = computed(() => Object.entries(report.value?.coverage || {}));
        const activeFilterChips = computed(() => [
            ...FILTER_FIELDS.flatMap(field => filters[field].map(key => ({
                field, key, label: options[field].find(option => option.key === key)?.label
                    || (key === '__missing__' ? t('reports.usage.missingValue') : key),
            }))),
            ...['language', 'condition'].filter(field => advanced[field]).map(field => ({
                field, key: field, label: advanced[field] === '__missing__'
                    ? t('reports.usage.missingValue')
                    : field === 'condition' ? t(`reports.usage.${advanced[field]}`) : advanced[field],
            })),
            ...(advanced.publication_year_min || advanced.publication_year_max ? [{
                field: 'publication_year',
                key: 'range',
                label: `${advanced.publication_year_min || '…'}–${advanced.publication_year_max || '…'}`,
            }] : []),
            ...(advanced.rotation_min || advanced.rotation_max ? [{
                field: 'metric',
                key: 'rotation',
                label: `${advanced.rotation_min || '…'}–${advanced.rotation_max || '…'}`,
            }] : []),
            ...METRIC_FACET_KEYS.filter(field => field !== 'rotation').flatMap(field => {
                const minimum = advanced[`${field}_min`];
                const maximum = advanced[`${field}_max`];
                return minimum || maximum ? [{
                    field: 'metric', key: field,
                    label: `${minimum || '…'}–${maximum || '…'}`,
                }] : [];
            }),
            ...(advanced.include_missing_publication_year ? [{
                field: 'publication_year', key: 'missing', label: t('reports.usage.missingValue'),
            }] : []),
            ...(advanced.acquired_from || advanced.acquired_to ? [{
                field: 'acquisition_year',
                key: 'range',
                label: `${advanced.acquired_from || '…'}–${advanced.acquired_to || '…'}`,
            }] : []),
            ...(advanced.include_missing_acquisition_date ? [{
                field: 'acquisition_year', key: 'missing', label: t('reports.usage.missingValue'),
            }] : []),
            ...(advanced.only_missing_last_inventoried_at ? [{
                field: 'last_inventory', key: 'missing', label: t('reports.usage.missingValue'),
            }] : []),
            ...(reportSearch.value ? [{ field: 'search', key: reportSearch.value, label: reportSearch.value }] : []),
        ]);
        const hasDraftChanges = computed(() => JSON.stringify({
            filters: draftFilters, advanced: draftAdvanced, search: draftReportSearch.value,
            start: draftStartDate.value, end: draftEndDate.value,
        }) !== JSON.stringify({
            filters, advanced, search: reportSearch.value, start: startDate.value, end: endDate.value,
        }));
        const formatNumber = value => value == null ? '—' : new Intl.NumberFormat(locale.value).format(value);
        const formatRatio = value => value == null ? '—' : new Intl.NumberFormat(locale.value, { maximumFractionDigits: 2 }).format(value);
        const formatPercent = value => value == null ? '—' : new Intl.NumberFormat(locale.value, { style: 'percent', maximumFractionDigits: 1 }).format(value);
        const formatDate = value => value ? new Intl.DateTimeFormat(locale.value).format(new Date(`${value.slice(0, 10)}T00:00:00`)) : '—';
        const formatSnapshotDate = value => value ? new Intl.DateTimeFormat(locale.value, { dateStyle: 'short', timeStyle: 'short' }).format(new Date(value)) : '—';
        const formatInclusiveEnd = value => {
            if (!value) return '—';
            const day = new Date(`${value}T00:00:00Z`);
            day.setUTCDate(day.getUTCDate() - 1);
            return formatDate(day.toISOString().slice(0, 10));
        };
        const optionLabel = option => {
            const label = option.label || t('reports.usage.missingValue');
            const value = option.facet_value ?? option.copy_count;
            return value == null
                ? label
                : t('reports.usage.facetOption', {
                    label,
                    count: formatFacetMetricValue(value),
                    metric: facetMetricLabel.value,
                });
        };
        const formatFacetResult = option => optionLabel(option)
            .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
            .replaceAll('"', '&quot;').replaceAll("'", '&#39;');
        const selectedOptionLabel = (field, key) => {
            const option = options[field].find(item => item.key === key);
            return option ? option.label || t('reports.usage.missingValue')
                : key === '__missing__' ? t('reports.usage.missingValue') : key;
        };
        const graphicalFacetLabel = (field, key) => key === '__missing__'
            ? t('reports.usage.missingValue')
            : field === 'condition' ? t(`reports.usage.${key}`) : selectedOptionLabel(field, key);
        const shelfFacetLabel = value => graphicalFacetLabel('shelf', value);
        const mediumTypeFacetLabel = value => graphicalFacetLabel('medium_type', value);
        const collectionFacetLabel = value => graphicalFacetLabel('collection', value);
        const audienceFacetLabel = value => graphicalFacetLabel('target_audience', value);
        const levelFacetLabel = value => graphicalFacetLabel('level', value);
        const authorFacetLabel = value => graphicalFacetLabel('author', value);
        const languageFacetLabel = value => graphicalFacetLabel('language', value);
        const conditionFacetLabel = value => graphicalFacetLabel('condition', value);
        const readerAgeFacetLabel = value => value === '__missing__'
            ? t('reports.usage.missingValue')
            : t('reports.usage.readerAgeOption', { age: value });
        const filterLabel = field => {
            if (field === 'search') return t('reports.usage.searchReport');
            if (field === 'rotation') return t('reports.tauxRotation.label');
            if (field === 'crew_score') return t('reports.crew.scoreHistogram');
            const labelKeys = {
                copy_count: 'copies', loan_count: 'loans', loan_count_730d: 'loans730d',
                loan_count_all: 'loansAllTime', rotation_730d: 'rotation730d',
                last_inventory: 'lastInventory', loan_share: 'loanShare',
                holdings_share: 'holdingsShare', inactive_proportion: 'inactive',
                publication_year: 'publicationYear', acquisition_year: 'acquisitionYear',
            };
            const key = labelKeys[field] || (['language', 'condition'].includes(field) ? field : `filter_${field}`);
            return t(`reports.usage.${key}`);
        };
        const activeChipLabel = chip => filterLabel(chip.field === 'metric' ? chip.key : chip.field);

        const routeQueryString = query => JSON.stringify(Object.fromEntries(
            Object.keys(query || {}).sort().map(key => [key, query[key]])
        ));
        const queryValue = value => Array.isArray(value) ? String(value[0] ?? '') : String(value ?? '');
        const unsupportedHistoricalCriteria = computed(() => {
            const query = route.query || {};
            const retiredParameters = [
                'method', 'crew_method', 'sort_direction', 'taux_rotation_min', 'taux_rotation_max',
                'pub_year_min', 'pub_year_max', 'acq_year_min', 'acq_year_max',
                'circulation_count_min', 'circulation_count_max',
                'min_age_years', 'exclude_periodicals', 'current_start_date', 'current_end_date',
                'guided_return', 'guided_context', 'acquisition_year', 'cohort_window_days', 'cohort_page', 'period',
            ];
            const retiredSortValues = ['title', 'checkout_count', 'total_copies', 'taux_rotation', 'score'];
            const scoreRangeRequiresItemGrouping = (query.crew_score_min != null || query.crew_score_max != null)
                && queryValue(query.group_by) !== 'item';
            const requestedView = queryValue(query.view);
            const unsupportedView = requestedView && requestedView !== 'usage';
            const comparisonRequested = ['same_period_last_year', 'custom'].includes(queryValue(query.compare_with));
            const periodScopedMetrics = ['loan_count', 'rotation', 'loan_share', 'holdings_share', 'inactive_proportion'];
            const comparisonUnsupportedMetricRange = comparisonRequested
                && periodScopedMetrics.some(metric => query[`${metric}_min`] != null || query[`${metric}_max`] != null);
            const comparisonDatesWithoutMode = !comparisonRequested
                && (query.previous_start_date != null || query.previous_end_date != null);
            const hasRetiredGuidedState = Object.keys(query).some(key => key.startsWith('guided_'));
            return retiredParameters.some(key => query[key] != null)
                || ['week', 'month', 'year', 'school_year_comparison'].includes(queryValue(query.report_period))
                || retiredSortValues.includes(queryValue(query.sort_by))
                || scoreRangeRequiresItemGrouping
                || unsupportedView
                || comparisonUnsupportedMetricRange
                || comparisonDatesWithoutMode
                || hasRetiredGuidedState
                || (query.compare_with != null && !['none', 'same_period_last_year', 'custom'].includes(queryValue(query.compare_with)));
        });
        const isIsoDate = value => {
            if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
            const date = new Date(`${value}T00:00:00Z`);
            return !Number.isNaN(date.valueOf()) && date.toISOString().slice(0, 10) === value;
        };
        const periodBStartInvalid = computed(() => comparisonMode.value === 'custom'
            && (!isIsoDate(previousStartDate.value)
                || (isIsoDate(previousEndDate.value) && previousStartDate.value > previousEndDate.value)));
        const periodBEndInvalid = computed(() => comparisonMode.value === 'custom'
            && (!isIsoDate(previousEndDate.value)
                || (isIsoDate(previousStartDate.value) && previousStartDate.value > previousEndDate.value)));
        const readUrlState = () => {
            const query = route.query || {};
            selectedColumnSets.usage = loadColumnPreferences();
            const requestedComparison = queryValue(query.compare_with);
            comparisonMode.value = ['same_period_last_year', 'custom'].includes(requestedComparison)
                ? requestedComparison : 'none';
            const group = queryValue(query.group_by);
            const requestedPeriod = queryValue(query.report_period);
            const selectedSortValue = queryValue(query.sort_by) || 'loans';
            const selectedDirection = queryValue(query.direction) || 'desc';
            groupBy.value = groupOptions.value.some(([value]) => value === group) ? group : 'title';
            period.value = periodOptions.value.some(([value]) => value === requestedPeriod) ? requestedPeriod : 'school_year_to_date';
            if (query.columns != null) {
                columnPreferencesCustomized = true;
                const requestedColumnKeys = (Array.isArray(query.columns) ? query.columns : [query.columns])
                    .flatMap(value => String(value).split(','));
                const requestedColumns = requestedColumnKeys
                    .filter(key => columnOptions.value.some(([option]) => option === key));
                const containsNonHistoricalComparisonColumn = isComparison.value
                    && requestedColumnKeys.some(key => !COMPARISON_COLUMN_KEYS.has(key));
                if (containsNonHistoricalComparisonColumn) {
                    selectedColumns.value = ['loan_count', 'rotation', 'loan_share', 'inactive_proportion'];
                } else if (requestedColumns.length || !isComparison.value) {
                    selectedColumns.value = requestedColumns;
                }
            }
            if (sortOptions.value.some(([value]) => value === `${selectedSortValue}:${selectedDirection}`)) {
                sortBy.value = selectedSortValue;
                direction.value = selectedDirection;
            } else {
                sortBy.value = 'loans';
                direction.value = 'desc';
            }
            startDate.value = queryValue(query.start_date);
            endDate.value = queryValue(query.end_date);
            draftStartDate.value = startDate.value;
            draftEndDate.value = endDate.value;
            reportSearch.value = queryValue(query.search);
            draftReportSearch.value = reportSearch.value;
            previousStartDate.value = queryValue(query.previous_start_date);
            previousEndDate.value = queryValue(query.previous_end_date);
            const allowedPageSizes = [10, 25, 50, 100];
            const requestedPage = Number.parseInt(queryValue(query.page), 10);
            const requestedPageSize = Number.parseInt(queryValue(query.page_size), 10);
            page.value = Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage - 1 : 0;
            pageSize.value = allowedPageSizes.includes(requestedPageSize) ? requestedPageSize : PAGE_SIZE;
            FILTER_FIELDS.forEach(field => {
                const values = query[field] == null ? [] : Array.isArray(query[field]) ? query[field] : [query[field]];
                filters[field] = values.map(String).filter(Boolean);
                draftFilters[field] = [...filters[field]];
            });
            Object.keys(advanced).forEach(field => {
                const value = queryValue(query[field]);
                advanced[field] = field.startsWith('include_missing_') ? value === 'true' : value;
                draftAdvanced[field] = advanced[field];
            });
            if (groupBy.value !== 'title' || isComparison.value) {
                advanced.rotation_min = '';
                advanced.rotation_max = '';
                draftAdvanced.rotation_min = '';
                draftAdvanced.rotation_max = '';
            }
            if (groupBy.value !== 'item') {
                advanced.crew_score_min = '';
                advanced.crew_score_max = '';
                draftAdvanced.crew_score_min = '';
                draftAdvanced.crew_score_max = '';
            }
            if (!['item', 'title'].includes(groupBy.value)) {
                ['rotation_730d_min', 'rotation_730d_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
            }
            if (groupBy.value !== 'item') {
                advanced.only_missing_last_inventoried_at = false;
                draftAdvanced.only_missing_last_inventoried_at = false;
            }
            if (isComparison.value) {
                ['loan_count_min', 'loan_count_max', 'rotation_min', 'rotation_max', 'loan_share_min', 'loan_share_max', 'holdings_share_min', 'holdings_share_max', 'inactive_proportion_min', 'inactive_proportion_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
            }
            dateError.value = false;
        };
        const writeUrlState = () => {
            const query = {
                group_by: groupBy.value,
                report_period: period.value,
                sort_by: sortBy.value,
                direction: direction.value,
            };
            if (isComparison.value) query.compare_with = comparisonMode.value;
            if (page.value > 0) query.page = String(page.value + 1);
            if (pageSize.value !== PAGE_SIZE) query.page_size = String(pageSize.value);
            if (selectedColumns.value.length) query.columns = selectedColumns.value.join(',');
            if (reportSearch.value) query.search = reportSearch.value;
            if (period.value === 'custom') {
                if (startDate.value) query.start_date = startDate.value;
                if (endDate.value) query.end_date = endDate.value;
            }
            if (isComparison.value && comparisonMode.value === 'custom') {
                if (previousStartDate.value) query.previous_start_date = previousStartDate.value;
                if (previousEndDate.value) query.previous_end_date = previousEndDate.value;
            }
            FILTER_FIELDS.forEach(field => { if (filters[field].length) query[field] = [...filters[field]]; });
            Object.entries(advanced).forEach(([field, value]) => { if (value && value !== false) query[field] = value; });
            const serialized = routeQueryString(query);
            if (serialized === routeQueryString(route.query)) return;
            lastWrittenQuery = serialized;
            void router.push({ path: route.path || '/reports/usage', query });
        };
        const requestParams = (offset = page.value * pageSize.value) => {
            const params = {
                group_by: groupBy.value,
                sort_by: sortBy.value,
                direction: direction.value,
                limit: pageSize.value,
                offset,
                include_total: true,
            };
            params.report_period = period.value;
            if (reportSearch.value) params.search = reportSearch.value;
            if (period.value === 'custom') {
                params.start_date = startDate.value || null;
                params.end_date = endDate.value || null;
            }
            FILTER_FIELDS.forEach(field => { if (filters[field].length) params[field] = [...filters[field]]; });
            if (scopedBarcodes.value.length) params.barcodes = [...scopedBarcodes.value];
            Object.entries(advanced).forEach(([field, value]) => { if (value !== '' && value !== false) params[field] = value; });
            return params;
        };
        const comparisonFilterParams = () => {
            const params = {};
            if (reportSearch.value) params.search = reportSearch.value;
            FILTER_FIELDS.forEach(field => { if (filters[field].length) params[field] = [...filters[field]]; });
            if (scopedBarcodes.value.length) params.barcodes = [...scopedBarcodes.value];
            const periodScopedMetricFields = new Set([
                'loan_count_min', 'loan_count_max', 'rotation_min', 'rotation_max',
                'loan_share_min', 'loan_share_max', 'holdings_share_min', 'holdings_share_max',
                'inactive_proportion_min', 'inactive_proportion_max',
            ]);
            Object.entries(advanced).forEach(([field, value]) => {
                if (!periodScopedMetricFields.has(field) && value !== '' && value !== false) {
                    params[field] = value;
                }
            });
            return params;
        };
        const comparisonParams = () => {
            const params = {
                ...comparisonFilterParams(),
                group_by: groupBy.value,
                comparison_mode: comparisonMode.value,
                sort_by: sortBy.value,
                direction: direction.value,
                limit: pageSize.value,
                offset: page.value * pageSize.value,
            };
            params.report_period = period.value;
            if (period.value === 'custom') {
                params.start_date = startDate.value || null;
                params.end_date = endDate.value || null;
            }
            if (comparisonMode.value === 'custom') {
                params.previous_start_date = previousStartDate.value || null;
                params.previous_end_date = previousEndDate.value || null;
            }
            return params;
        };
        const loadReport = async () => {
            const id = ++requestId;
            reportController?.abort();
            reportController = null;
            if (unsupportedHistoricalCriteria.value) {
                report.value = null;
                comparison.value = null;
                error.value = false;
                loading.value = false;
                return;
            }
            if (period.value === 'custom' && (!startDate.value || !endDate.value)) {
                report.value = null;
                comparison.value = null;
                error.value = false;
                dateError.value = false;
                loading.value = false;
                return;
            }
            const hasAnyPeriodBDates = Boolean(previousStartDate.value || previousEndDate.value);
            const hasCompletePeriodBDates = Boolean(previousStartDate.value && previousEndDate.value);
            const invalidCustomPeriod = period.value === 'custom'
                && (!isIsoDate(startDate.value) || !isIsoDate(endDate.value) || startDate.value > endDate.value);
            const invalidComparisonPeriod = isComparison.value && (
                period.value === 'all'
                || (comparisonMode.value === 'custom' && (
                    !hasCompletePeriodBDates
                    || !isIsoDate(previousStartDate.value)
                    || !isIsoDate(previousEndDate.value)
                    || previousStartDate.value > previousEndDate.value
                ))
                || (comparisonMode.value === 'same_period_last_year' && hasAnyPeriodBDates)
            );
            const invalidAcquisitionPeriod = (advanced.acquired_from && !isIsoDate(advanced.acquired_from))
                || (advanced.acquired_to && !isIsoDate(advanced.acquired_to))
                || (advanced.acquired_from && advanced.acquired_to && advanced.acquired_from > advanced.acquired_to);
            if (invalidCustomPeriod || invalidComparisonPeriod || invalidAcquisitionPeriod) {
                report.value = null;
                comparison.value = null;
                error.value = false;
                dateError.value = true;
                loading.value = false;
                return;
            }
            loading.value = true;
            error.value = false;
            needsSnapshotRefresh.value = false;
            dateError.value = false;
            report.value = null;
            comparison.value = null;
            const controller = new AbortController();
            reportController = controller;
            try {
                const comparisonRequested = isComparison.value;
                const result = comparisonRequested
                    ? await apiClient.get('/reports/usage/comparison', comparisonParams(), { signal: controller.signal })
                    : await apiClient.get('/reports/usage', requestParams(), { signal: controller.signal });
                if (id === requestId) {
                    if (comparisonRequested) {
                        comparison.value = result;
                    } else {
                        report.value = result;
                    }
                    loadVisibleGraphicalFacets();
                }
            } catch (e) {
                if (id === requestId) {
                    error.value = true;
                    needsSnapshotRefresh.value = e?.code === 'analytics_refresh_required';
                    report.value = null;
                    comparison.value = null;
                }
                if (e?.name !== 'AbortError') console.error('usage report error', e);
            } finally {
                if (id === requestId) {
                    loading.value = false;
                    if (reportController === controller) reportController = null;
                }
            }
        };
        const facetParams = (field, search = searches[field] || '') => {
            const params = {
                search,
                limit: 100,
                group_by: groupBy.value,
                facet_metric: facetMetric.value,
                sort_by_metric: !['publication_year', 'acquisition_year', 'crew_score', 'reader_age']
                    .includes(field),
            };
            params.report_period = period.value;
            if (period.value === 'custom') {
                params.start_date = startDate.value || null;
                params.end_date = endDate.value || null;
            }
            if (isComparison.value) {
                const current = comparison.value?.current_period;
                const previous = comparison.value?.previous_period;
                if (!current?.start_date || !current?.end_date
                    || !previous?.start_date || !previous?.end_date) return null;
                params.report_period = 'custom';
                params.start_date = current.start_date;
                params.end_date = current.end_date;
                params.previous_start_date = previous.start_date;
                params.previous_end_date = previous.end_date;
            }
            if (reportSearch.value) params.report_search = reportSearch.value;
            FILTER_FIELDS.forEach(dimension => {
                if (dimension !== field && draftFilters[dimension].length) params[dimension] = [...draftFilters[dimension]];
            });
            if (scopedBarcodes.value.length) params.barcodes = [...scopedBarcodes.value];
            Object.entries(draftAdvanced).forEach(([name, value]) => {
                if (name !== field && value !== '' && value !== false) params[name] = value;
            });
            return params;
        };
        const loadOptions = async (field, search = searches[field], force = false) => {
            const params = facetParams(field, search);
            if (!params) return [];
            const selectedValues = FILTER_FIELDS.includes(field)
                ? draftFilters[field]
                : draftAdvanced[field] ? [draftAdvanced[field]] : [];
            const signature = JSON.stringify(params);
            if (!force && facetRequestSignatures[field] === signature && !facetErrors[field]) {
                return options[field].filter(option => !selectedValues.includes(option.key));
            }
            facetRequestSignatures[field] = signature;
            const id = ++optionRequestIds[field];
            optionControllers[field]?.abort();
            facetErrors[field] = false;
            const controller = new AbortController();
            optionControllers[field] = controller;
            try {
                const result = await apiClient.get(
                    `/reports/usage-facets/${field}`,
                    params,
                    { signal: controller.signal },
                );
                if (id !== optionRequestIds[field]) return [];
                const fetchedOptions = result.options || [];
                options[field] = [...fetchedOptions];
                // Keep URL-selected values available for chips when search results are narrowed.
                for (const value of selectedValues) {
                    if (!options[field].some(option => option.key === value)) {
                        options[field].push({ key: value, label: value === '__missing__' ? null : value });
                    }
                }
                return fetchedOptions.filter(option => !selectedValues.includes(option.key));
            } catch (e) {
                if (id === optionRequestIds[field]) facetErrors[field] = true;
                if (e?.name !== 'AbortError') console.error(`usage facet ${field} error`, e);
                return [];
            } finally {
                if (id === optionRequestIds[field] && optionControllers[field] === controller) {
                    optionControllers[field] = null;
                }
            }
        };
        const addFilterOption = (field, option) => {
            if (!draftFilters[field].includes(option.key)) draftFilters[field] = [...draftFilters[field], option.key];
            searches[field] = '';
        };
        const setPublicationYearMin = value => {
            draftAdvanced.publication_year_min = value == null ? '' : String(value);
        };
        const setPublicationYearMax = value => {
            draftAdvanced.publication_year_max = value == null ? '' : String(value);
        };
        const setPublicationYearIncludeMissing = value => {
            draftAdvanced.include_missing_publication_year = value;
        };
        const setAcquisitionYearMin = value => {
            draftAdvanced.acquired_from = value == null ? '' : `${value}-01-01`;
        };
        const setAcquisitionYearMax = value => {
            draftAdvanced.acquired_to = value == null ? '' : `${value}-12-31`;
        };
        const setAcquisitionYearIncludeMissing = value => {
            draftAdvanced.include_missing_acquisition_date = value;
        };
        const toggleGraphicalFacet = (field, value) => {
            if (FILTER_FIELDS.includes(field)) {
                draftFilters[field] = draftFilters[field].includes(value)
                    ? draftFilters[field].filter(selected => selected !== value)
                    : [...draftFilters[field], value];
            } else if (field === 'language' || field === 'condition') {
                draftAdvanced[field] = draftAdvanced[field] === value ? '' : value;
            }
        };
        const graphicalPanelFields = {
            shelf: 'shelf',
            medium_type: 'medium_type',
            collection: 'collection',
            target_audience: 'target_audience',
            level: 'level',
            author: 'author',
            reader_age: 'reader_age',
            language: 'language',
            condition: 'condition',
            publication_year: 'publication_year',
            acquisition_year: 'acquisition_year',
            rotation: null,
        };
        const loadVisibleGraphicalFacets = (force = false) => {
            if (!focusCollectionOpen.value || (!report.value && !comparison.value)) return;
            for (const panel of visibleFacetPanels.value) {
                const field = graphicalPanelFields[panel];
                if (field) void loadOptions(field, '', force);
                else if (panel === 'rotation' && groupBy.value === 'item') {
                    void loadOptions('crew_score', '', force);
                }
            }
        };
        const cancelFacetRequest = field => {
            optionRequestIds[field] += 1;
            optionControllers[field]?.abort();
            optionControllers[field] = null;
            facetRequestSignatures[field] = null;
        };
        const saveFacetPanelPreferences = () => {
            try {
                localStorage.setItem(FACET_PANEL_PREFERENCES_KEY, JSON.stringify(facetPanelVisibility));
            } catch (e) {
                console.warn('Could not save report facet panel preferences', e);
            }
        };
        const toggleFocusCollection = () => {
            focusCollectionOpen.value = !focusCollectionOpen.value;
            if (focusCollectionOpen.value) {
                loadVisibleGraphicalFacets();
            } else {
                FACET_OPTION_FIELDS.forEach(cancelFacetRequest);
            }
        };
        const toggleFacetPanel = (panel, visible) => {
            facetPanelVisibility[panel] = visible;
            saveFacetPanelPreferences();
            const field = panel === 'rotation' && groupBy.value === 'item'
                ? 'crew_score' : graphicalPanelFields[panel];
            if (!visible && field) cancelFacetRequest(field);
            if (visible && focusCollectionOpen.value) {
                if (field) void loadOptions(field, '');
            }
        };
        const resetFacetPanels = () => {
            FACET_PANEL_IDS.forEach(id => { facetPanelVisibility[id] = DEFAULT_FACET_PANELS[id]; });
            saveFacetPanelPreferences();
            showFacetPanelDropdown.value = false;
            loadVisibleGraphicalFacets();
        };
        const applyDraftFilters = () => {
            if (period.value === 'custom' && (!draftStartDate.value || !draftEndDate.value
                || !isIsoDate(draftStartDate.value) || !isIsoDate(draftEndDate.value)
                || draftStartDate.value > draftEndDate.value)) {
                dateError.value = true;
                return;
            }
            FILTER_FIELDS.forEach(field => { filters[field] = [...draftFilters[field]]; });
            Object.keys(advanced).forEach(field => { advanced[field] = draftAdvanced[field]; });
            startDate.value = draftStartDate.value;
            endDate.value = draftEndDate.value;
            reportSearch.value = draftReportSearch.value.trim();
            dateError.value = false;
        };
        const cancelDraftFilters = () => {
            FILTER_FIELDS.forEach(field => { draftFilters[field] = [...filters[field]]; });
            Object.keys(advanced).forEach(field => { draftAdvanced[field] = advanced[field]; });
            draftStartDate.value = startDate.value;
            draftEndDate.value = endDate.value;
            draftReportSearch.value = reportSearch.value;
        };
        const changeColumnSort = key => {
            const sortByColumn = {
                label: 'label',
                title_count: 'titles',
                copy_count: 'copies',
                loan_count: 'loans',
                rotation: 'rotation',
                loan_share: 'loan_share',
                holdings_share: 'holdings_share',
                inactive_proportion: 'inactive_proportion',
                current: 'loans',
                previous: 'previous_loans',
                loan_change: 'loan_change',
                crew_score: 'crew_score',
            }[key];
            if (!sortByColumn) return;
            direction.value = sortBy.value === sortByColumn
                ? (direction.value === 'asc' ? 'desc' : 'asc')
                : (sortByColumn === 'label' ? 'asc' : 'desc');
            sortBy.value = sortByColumn;
            page.value = 0;
        };
        const ensureValidSort = () => {
            if (!sortOptions.value.some(([value]) => value === `${sortBy.value}:${direction.value}`)) {
                sortBy.value = 'loans';
                direction.value = 'desc';
            }
        };
        const changeGroupBy = () => {
            if (groupBy.value !== 'title') {
                ['rotation_min', 'rotation_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
            }
            if (!['item', 'title'].includes(groupBy.value)) {
                ['rotation_730d_min', 'rotation_730d_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
            }
            if (groupBy.value !== 'item') {
                ['crew_score_min', 'crew_score_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
                advanced.only_missing_last_inventoried_at = false;
                draftAdvanced.only_missing_last_inventoried_at = false;
            }
            ensureValidSort();
        };
        const changeComparison = () => {
            if (!isComparison.value || comparisonMode.value !== 'custom') {
                previousStartDate.value = '';
                previousEndDate.value = '';
            }
            if (isComparison.value) {
                ['loan_count_min', 'loan_count_max', 'rotation_min', 'rotation_max', 'loan_share_min', 'loan_share_max', 'holdings_share_min', 'holdings_share_max', 'inactive_proportion_min', 'inactive_proportion_max'].forEach(field => {
                    advanced[field] = '';
                    draftAdvanced[field] = '';
                });
            }
            ensureValidSort();
            page.value = 0;
        };
        const changePeriod = () => {
            if (isComparison.value) {
                advanced.rotation_min = '';
                advanced.rotation_max = '';
                draftAdvanced.rotation_min = '';
                draftAdvanced.rotation_max = '';
            }
            ensureValidSort();
        };
        const goToPage = requestedPage => {
            const nextPage = requestedPage - 1;
            if (nextPage < 0 || nextPage >= totalPages.value || nextPage === page.value) return;
            page.value = nextPage;
            writeUrlState();
            loadReport();
        };
        const changePageSize = size => {
            if (![10, 25, 50, 100].includes(size) || size === pageSize.value) return;
            pageSize.value = size;
            page.value = 0;
            writeUrlState();
            loadReport();
        };
        const removeFilter = (field, key) => {
            if (field === 'search') {
                reportSearch.value = '';
                draftReportSearch.value = '';
                return;
            }
            if (['language', 'condition'].includes(field)) {
                advanced[field] = '';
                draftAdvanced[field] = '';
                return;
            }
            if (field === 'publication_year') {
                advanced.publication_year_min = '';
                advanced.publication_year_max = '';
                advanced.include_missing_publication_year = false;
                draftAdvanced.publication_year_min = '';
                draftAdvanced.publication_year_max = '';
                draftAdvanced.include_missing_publication_year = false;
                return;
            }
            if (field === 'acquisition_year') {
                advanced.acquired_from = '';
                advanced.acquired_to = '';
                advanced.include_missing_acquisition_date = false;
                draftAdvanced.acquired_from = '';
                draftAdvanced.acquired_to = '';
                draftAdvanced.include_missing_acquisition_date = false;
                return;
            }
            if (field === 'last_inventory') {
                advanced.only_missing_last_inventoried_at = false;
                draftAdvanced.only_missing_last_inventoried_at = false;
                return;
            }
            if (field === 'crew_score') {
                advanced.crew_score_min = '';
                advanced.crew_score_max = '';
                draftAdvanced.crew_score_min = '';
                draftAdvanced.crew_score_max = '';
                return;
            }
            if (field === 'metric') {
                const minimum = `${key}_min`;
                const maximum = `${key}_max`;
                advanced[minimum] = '';
                advanced[maximum] = '';
                draftAdvanced[minimum] = '';
                draftAdvanced[maximum] = '';
                return;
            }
            filters[field] = filters[field].filter(value => value !== key);
            draftFilters[field] = draftFilters[field].filter(value => value !== key);
        };
        const outputColumns = () => usageColumns.value.map(({ key, label }) => [key, label]);
        const formatComparisonMetric = (value, key) => {
            if (value == null) return '—';
            if (['loan_share', 'holdings_share', 'inactive_proportion'].includes(key)) return formatPercent(value);
            if (key === 'rotation') return formatRatio(value);
            return formatNumber(value);
        };
        const currentPeriodIsOlder = () => {
            const currentStart = comparison.value?.current_period?.start_date || '';
            const previousStart = comparison.value?.previous_period?.start_date || '';
            if (currentStart !== previousStart) return currentStart < previousStart;
            return (comparison.value?.current_period?.end_date || '')
                <= (comparison.value?.previous_period?.end_date || '');
        };
        const comparisonChronologicalRanges = computed(() => {
            if (!comparison.value) return {};
            const older = currentPeriodIsOlder()
                ? comparison.value.current_period : comparison.value.previous_period;
            const newer = currentPeriodIsOlder()
                ? comparison.value.previous_period : comparison.value.current_period;
            return {
                olderStart: formatDate(older.start_date),
                olderEnd: formatDate(older.end_date),
                newerStart: formatDate(newer.start_date),
                newerEnd: formatDate(newer.end_date),
            };
        });
        const formatComparisonValues = (row, key) => {
            const current = row.current?.[key];
            const previous = row.previous?.[key];
            const isCurrentOlder = currentPeriodIsOlder();
            const older = isCurrentOlder ? current : previous;
            const newer = isCurrentOlder ? previous : current;
            const difference = older == null || newer == null ? null : newer - older;
            const formattedDifference = difference == null ? '—' : formatComparisonMetric(difference, key);
            return {
                current: formatComparisonMetric(current, key),
                previous: formatComparisonMetric(previous, key),
                older: formatComparisonMetric(older, key),
                newer: formatComparisonMetric(newer, key),
                difference: difference > 0 ? `+${formattedDifference}` : formattedDifference,
            };
        };
        const comparisonTrendPoints = (row, key) => {
            if (!COMPARISON_TREND_METRICS[key]) return [];
            return (row.trend || []).map(point => ({
                value: point[key],
                label: `${formatDate(point.start_date)} – ${formatDate(point.end_date)}: ${formatComparisonMetric(point[key], key)}`,
            }));
        };
        const comparisonTrendLabel = key => {
            const metric = COMPARISON_TREND_METRICS[key];
            return metric
                ? t('reports.usage.comparisonTrendAria', { metric: t(`reports.usage.${metric}`) })
                : '';
        };
        const formatUsageCell = (row, key) => {
            if (key === 'label') return row.label || t('reports.usage.missingValue');
            if (row.current) {
                const values = formatComparisonValues(row, key);
                return `${t('reports.usage.comparisonOlderPeriod')}: ${values.older}; `
                    + `${t('reports.usage.comparisonNewerPeriod')}: ${values.newer}; `
                    + `${t('reports.usage.comparisonCellDifference')}: ${values.difference}`;
            }
            if (['title_count', 'copy_count', 'loan_count', 'crew_score', 'publication_year'].includes(key)) {
                return row[key] == null ? '—' : formatNumber(row[key]);
            }
            if (key === 'condition') return row.condition ? t(`reports.usage.${row.condition}`) : '—';
            if (key === 'shelf_location') return row.shelf_location || t('reports.usage.missingValue');
            if (key === 'acquisition_date') return row.acquisition_date ? formatDate(row.acquisition_date) : '—';
            if (key === 'last_inventoried_at') {
                if (row.last_inventoried_at) return formatDate(row.last_inventoried_at);
                return advanced.only_missing_last_inventoried_at
                    ? t('reports.usage.lastInventoryMissing') : t('reports.usage.missingValue');
            }
            if (key === 'rotation') return row[key] == null ? '—' : formatRatio(row[key]);
            if (key === 'loan_share' || key === 'holdings_share' || key === 'inactive_proportion') {
                return formatPercent(row[key]);
            }
            return '—';
        };
        const outputMetadata = ({ concise = false } = {}) => {
            if (comparison.value) {
                const currentRange = `${comparison.value.current_period.start_date}..${comparison.value.current_period.end_date}`;
                const previousRange = `${comparison.value.previous_period.start_date}..${comparison.value.previous_period.end_date}`;
                const groupLabel = groupOptions.value.find(([value]) => value === groupBy.value)?.[1] || groupBy.value;
                const activeFilters = [
                    ...activeFilterChips.value.map(chip => `${activeChipLabel(chip)}=${chip.label}`),
                    ...(scopedBarcodes.value.length ? [`${t('reports.usage.filterBarcodes')}=${scopedBarcodes.value.join(', ')}`] : []),
                    ...Object.entries(advanced).filter(([field, value]) => value && !field.startsWith('include_missing_')).map(([field, value]) => `${field}=${value}`),
                ].join('; ');
                return [
                    [t('reports.usage.comparisonCurrentRange'), currentRange],
                    [t('reports.usage.comparisonPreviousRange'), previousRange],
                    [t('reports.usage.groupBy'), groupLabel],
                    [t('reports.usage.sortBy'), sortOptions.value.find(([value]) => value === selectedSort.value)?.[1] || selectedSort.value],
                    [t('reports.usage.filtersLabel'), activeFilters],
                    ...(!concise ? [
                        [t('reports.usage.exclusionLabel'), t('reports.usage.exclusionBasis')],
                        [t('reports.usage.notes'), comparison.value.warnings.map(code => t(`reports.usage.warning.${code}`)).join('; ')],
                    ] : []),
                ];
            }
            const advancedLabels = {
                publication_year_min: t('reports.usage.publicationYearMin'), publication_year_max: t('reports.usage.publicationYearMax'),
                copy_count_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.copies')}`,
                copy_count_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.copies')}`,
                loan_count_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.loans')}`,
                loan_count_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.loans')}`,
                loan_count_730d_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.loans730d')}`,
                loan_count_730d_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.loans730d')}`,
                loan_count_all_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.loansAllTime')}`,
                loan_count_all_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.loansAllTime')}`,
                rotation_730d_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.rotation730d')}`,
                rotation_730d_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.rotation730d')}`,
                loan_share_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.loanShare')}`,
                loan_share_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.loanShare')}`,
                holdings_share_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.holdingsShare')}`,
                holdings_share_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.holdingsShare')}`,
                inactive_proportion_min: `${t('reports.usage.metricMinimum')} ${t('reports.usage.inactive')}`,
                inactive_proportion_max: `${t('reports.usage.metricMaximum')} ${t('reports.usage.inactive')}`,
                acquired_from: t('reports.usage.acquiredFrom'), acquired_to: t('reports.usage.acquiredTo'),
                language: t('reports.usage.language'), condition: t('reports.usage.condition'),
                rotation_min: t('reports.usage.rotationMin'), rotation_max: t('reports.usage.rotationMax'),
            };
            const activeFilters = [
                ...activeFilterChips.value.map(chip => `${activeChipLabel(chip)}=${chip.label}`),
                ...(scopedBarcodes.value.length ? [`${t('reports.usage.filterBarcodes')}=${scopedBarcodes.value.join(', ')}`] : []),
                ...Object.entries(advanced).filter(([field, value]) => value && !field.startsWith('include_missing_')).map(([field, value]) => `${advancedLabels[field]}=${value}`),
                ...(period.value === 'custom' ? [`${t('reports.usage.startDate')}=${startDate.value}`, `${t('reports.usage.endDate')}=${endDate.value}`] : []),
            ].join('; ');
            const periodLabel = report.value?.period?.start_date
                ? `${formatDate(report.value.period.start_date)}..${formatInclusiveEnd(report.value.period.end_date_exclusive)}`
                : t('reports.usage.periodAll');
            const groupLabel = groupOptions.value.find(([value]) => value === groupBy.value)?.[1] || groupBy.value;
            return [
                [t('reports.usage.periodLabel'), periodLabel],
                [t('reports.usage.groupBy'), groupLabel],
                [t('reports.usage.sortBy'), sortOptions.value.find(([value]) => value === selectedSort.value)?.[1] || selectedSort.value],
                [t('reports.usage.filtersLabel'), activeFilters],
                ...(!concise ? [
                    [t('reports.usage.exclusionLabel'), t('reports.usage.exclusionBasis')],
                    [
                        t('reports.usage.exclusionSummaryLabel'),
                        t('reports.usage.exclusionSummary', report.value?.exclusions || {}),
                    ],
                    [t('reports.usage.coverageLabel'), coverageRows.value.map(([field, value]) => `${t(`reports.usage.coverageField.${field}`)}: ${formatPercent(value.coverage_rate)} (${formatNumber(value.missing_copy_count)} ${t('reports.usage.missingValue').toLowerCase()})`).join('; ')],
                    [t('reports.usage.referenceTotals'), `${t('reports.usage.copies')}: ${report.value?.summary?.filtered_copy_count || 0}; ${t('reports.usage.loans')}: ${report.value?.summary?.loan_count || 0}`],
                    ...(report.value?.snapshot?.available && report.value.snapshot.built_at
                        ? [[t('reports.usage.snapshotBuiltAt'), formatSnapshotDate(report.value.snapshot.built_at)]]
                        : []),
                    ...(report.value?.summary?.missing_acquisition_date_count
                        ? [[
                            t('reports.usage.missingAcquisitionWarningLabel'),
                            t('reports.usage.missingAcquisitionWarning', { count: formatNumber(report.value.summary.missing_acquisition_date_count) }),
                        ]]
                        : []),
                    [t('reports.usage.notes'), (report.value?.warnings || []).map(code => t(`reports.usage.warning.${code}`)).join('; ')],
                ] : []),
            ];
        };
        const refreshSnapshot = async () => {
            if (refreshLoading.value || loading.value || exportLoading.value || printLoading.value) return;
            refreshLoading.value = true;
            refreshError.value = false;
            reportStateVersion++;
            try {
                await apiClient.post('/reports/usage/refresh', {});
                needsSnapshotRefresh.value = false;
                FACET_OPTION_FIELDS.forEach(field => { facetRequestSignatures[field] = null; });
                await loadReport();
            } catch (e) {
                refreshError.value = true;
                if (e?.name !== 'AbortError') console.error('usage snapshot refresh error', e);
            } finally {
                refreshLoading.value = false;
            }
        };
        const clearFilters = () => {
            FILTER_FIELDS.forEach(field => { filters[field] = []; });
            FILTER_FIELDS.forEach(field => { draftFilters[field] = []; });
            Object.keys(advanced).forEach(field => { advanced[field] = field.startsWith('include_missing_') ? false : ''; });
            Object.keys(draftAdvanced).forEach(field => { draftAdvanced[field] = field.startsWith('include_missing_') ? false : ''; });
            startDate.value = '';
            endDate.value = '';
            draftStartDate.value = '';
            draftEndDate.value = '';
            reportSearch.value = '';
            draftReportSearch.value = '';
            scopedBarcodes.value = [];
            draftBarcodeFilter.value = '';
            dateError.value = false;
            page.value = 0;
        };
        const exportCsv = async () => {
            actionError.value = '';
            exportLoading.value = true;
            const metadata = outputMetadata();
            try {
                if (isComparison.value) {
                    const params = comparisonParams();
                    delete params.limit;
                    delete params.offset;
                    await apiClient.downloadPost('/reports/usage/comparison/export', {
                        ...params,
                        columns: outputColumns().map(([key]) => key),
                        metadata,
                        headers: usageColumns.value.map(column => column.label),
                    }, 'collection-usage-comparison.csv');
                } else {
                    const params = requestParams(0);
                    delete params.limit;
                    delete params.offset;
                    delete params.include_total;
                    await apiClient.downloadPost('/reports/usage/export', {
                        ...params,
                        columns: outputColumns().map(([key]) => key),
                        metadata,
                        headers: outputColumns().map(([, label]) => label),
                    }, 'collection-usage.csv');
                }
            } catch (e) {
                actionError.value = 'export';
                if (e?.name !== 'AbortError') {
                    console.error('usage report export error', {
                        statusCode: e?.statusCode,
                        code: e?.code,
                        message: e?.message,
                        validationErrors: Array.isArray(e?.details)
                            ? e.details.map(({ loc, type, msg }) => ({ loc, type, msg }))
                            : undefined,
                    });
                }
            } finally {
                exportLoading.value = false;
            }
        };
        const cancelPrint = () => {
            printController?.abort();
        };
        const printAll = async () => {
            const stateVersion = reportStateVersion;
            actionError.value = '';
            printLoading.value = true;
            const controller = new AbortController();
            printController = controller;
            const comparisonRequested = isComparison.value;
            const totalCount = comparison.value?.pagination?.total ?? report.value?.pagination?.total ?? 0;
            const pageParams = comparisonRequested ? comparisonParams() : requestParams(0);
            const params = Object.fromEntries(Object.entries(pageParams).map(([key, value]) => [
                key, Array.isArray(value) ? [...value] : value,
            ]));
            try {
                await printPaginatedSelection({
                    title: t('reports.usage.title'),
                    metadata: outputMetadata({ concise: true }),
                    headers: [
                        ...usageColumns.value.map(column => column.label),
                    ],
                    totalCount,
                    confirmLarge: false,
                    fetchPage: async (offset, limit) => {
                        const result = await apiClient.get(
                            comparisonRequested ? '/reports/usage/comparison' : '/reports/usage',
                            { ...params, limit, offset },
                            { signal: controller.signal },
                        );
                        return { items: result.groups || [], total: result.pagination?.total };
                    },
                    rowValues: row => usageColumns.value.map(column => formatUsageCell(row, column.key)),
                    isCurrent: () => stateVersion === reportStateVersion && !controller.signal.aborted,
                });
            } catch (e) {
                if (e?.name !== 'AbortError') {
                    actionError.value = 'print';
                    console.error('usage report print error', e);
                }
            } finally {
                if (printController === controller) printController = null;
                printLoading.value = false;
            }
        };

        let initializing = true;
        let restoringRouteState = false;
        watch(() => route.query, () => {
            const serialized = routeQueryString(route.query);
            if (serialized === lastWrittenQuery) {
                lastWrittenQuery = null;
                return;
            }
            const previousResultState = JSON.stringify({
                comparisonMode: comparisonMode.value,
                previousStartDate: previousStartDate.value,
                previousEndDate: previousEndDate.value,
                groupBy: groupBy.value, period: period.value, sortBy: sortBy.value,
                direction: direction.value, filters, advanced, search: reportSearch.value,
                startDate: startDate.value, endDate: endDate.value,
            });
            const previousPage = page.value;
            const previousPageSize = pageSize.value;
            restoringRouteState = true;
            readUrlState();
            const resultStateChanged = previousResultState !== JSON.stringify({
                comparisonMode: comparisonMode.value,
                previousStartDate: previousStartDate.value,
                previousEndDate: previousEndDate.value,
                groupBy: groupBy.value, period: period.value, sortBy: sortBy.value,
                direction: direction.value, filters, advanced, search: reportSearch.value,
                startDate: startDate.value, endDate: endDate.value,
            });
            if (!resultStateChanged) {
                restoringRouteState = false;
                if (previousPage !== page.value || previousPageSize !== pageSize.value) loadReport();
            }
        }, { deep: true });
        watch(selectedColumns, () => {
            if (!initializing) {
                if (!isComparison.value) saveColumnPreferences();
                writeUrlState();
            }
        }, { deep: true });
        watch([
            comparisonMode, groupBy, period, sortBy, direction, filters, advanced, reportSearch, scopedBarcodes, startDate, endDate,
            previousStartDate, previousEndDate,
        ], () => {
            if (initializing) return;
            const preservePage = restoringRouteState;
            restoringRouteState = false;
            printController?.abort();
            reportStateVersion++;
            if (!preservePage) page.value = 0;
            writeUrlState();
            loadReport();
        }, { deep: true });
        onBeforeUnmount(() => {
            requestId++;
            reportController?.abort();
            reportController = null;
            FACET_OPTION_FIELDS.forEach(field => {
                optionRequestIds[field]++;
                optionControllers[field]?.abort();
            });
            printController?.abort();
        });
        onMounted(async () => {
            try {
                const savedPanels = JSON.parse(localStorage.getItem(FACET_PANEL_PREFERENCES_KEY) || 'null');
                if (savedPanels && typeof savedPanels === 'object') {
                    FACET_PANEL_IDS.forEach(id => {
                        if (typeof savedPanels[id] === 'boolean') facetPanelVisibility[id] = savedPanels[id];
                    });
                }
            } catch (e) {
                console.warn('Could not load report facet panel preferences', e);
            }
            readUrlState();
            const transferToken = queryValue(route.query?.selection_transfer);
            const transfer = consumeSelectionTransfer(transferToken, 'reports');
            if (transferToken) {
                void router.replace({
                    path: route.path || '/reports/usage',
                    query: withoutSelectionTransfer(route.query),
                });
            }
            if (transfer?.item_ids.length) {
                groupBy.value = 'item';
                scopedBarcodes.value = [...transfer.item_ids];
                draftBarcodeFilter.value = transfer.item_ids.join('\n');
                focusCollectionOpen.value = true;
                page.value = 0;
                await nextTick();
                selectedReportRows.value = new Map(transfer.item_ids.map(barcode => [barcode, {
                    key: barcode, item_id: barcode,
                }]));
            }
            await nextTick();
            initializing = false;
            await loadReport();
            const builtAt = report.value?.snapshot?.built_at;
            if (isSnapshotOlderThanPromptAge(builtAt)
                && window.confirm(t('reports.usage.staleSnapshotPrompt'))) {
                await refreshSnapshot();
            }
        });

        return { t, comparisonMode, isComparison, groupBy, period,
            needsSnapshotRefresh,
            formatNumber, formatPercent, formatDate,
            draftStartDate, draftEndDate, previousStartDate, previousEndDate,
            direction, page, pageSize, draftReportSearch, filterLabel, searches,
            draftFilters, draftAdvanced, hasDraftChanges, applyDraftFilters, cancelDraftFilters, dateError,
            periodBStartInvalid, periodBEndInvalid,
            facetErrors, report, comparison, loading, refreshLoading, refreshError, needsSnapshotRefresh, exportLoading, printLoading, actionError, error, groupOptions, periodOptions,
            facetMetric, facetMetricLabel, formatFacetMetricValue, graphicalFacetRows, publicationYearHistogram, publicationYearMissingCount, publicationYearModelMin, publicationYearModelMax,
            metricFacetOptions, selectedMetricFacet, metricFacetHistogram, metricFacetMin, metricFacetMax,
            metricFacetScale, metricFacetSuffix, metricFacetStep, setMetricFacet, setMetricFacetBound,
            acquisitionYearHistogram, acquisitionYearMissingCount, acquisitionYearModelMin, acquisitionYearModelMax,
            shelfFacetLabel, mediumTypeFacetLabel, collectionFacetLabel,
            audienceFacetLabel, levelFacetLabel, authorFacetLabel, languageFacetLabel, conditionFacetLabel,
            readerAgeFacetLabel,
            facetPanelOptions, facetPanelVisibility, visibleFacetPanels, focusCollectionOpen, toggleFocusCollection,
            showFacetPanelDropdown, toggleFacetPanel, resetFacetPanels, toggleGraphicalFacet,
            setPublicationYearMin, setPublicationYearMax, setPublicationYearIncludeMissing,
            setAcquisitionYearMin, setAcquisitionYearMax, setAcquisitionYearIncludeMissing,
            totalPages, usageColumns, usageTableColumns, canSelectUsageRows, columnOptions, selectedColumns, showColumnDropdown, toggleSelectedColumn, resetSelectedColumns, sortColumnKey, rows, coverageRows, formatUsageCell, formatComparisonValues, comparisonTrendPoints, comparisonTrendLabel, comparisonTrendScaleMax, comparisonChronologicalRanges, formatSnapshotDate, formatFacetResult, loadOptions, addFilterOption, changeColumnSort, refreshSnapshot,
            selectedReportRows, selectedUsageRowCount, allVisibleUsageRowsSelected, selectableVisibleRows, getUsageEntityId,
            toggleUsageRow, toggleVisibleUsageRows, clearUsageSelection,
            selectionTransferError, handleTransferToCatalog, handleTransferToInventory, clearBarcodeFilter,
            scopedBarcodes, draftBarcodeFilter, applyBarcodeFilter,
            goToPage, changePageSize,
            clearFilters, exportCsv, printAll, cancelPrint, activeFilterChips, activeChipLabel, removeFilter, loadReport,
            changeComparison, changeGroupBy, changePeriod,
            unsupportedHistoricalCriteria };
    },
    template: `
<section class="usage-report">
    <report-header :title="t('reports.tabs.usage')">
        <template #actions>
            <admin-dropdown page="reports" :selected-count="selectedUsageRowCount"
                :selection-scope="canSelectUsageRows ? groupBy : null"
                @transfer-to-catalog="handleTransferToCatalog"
                @transfer-to-inventory="handleTransferToInventory"
                @clear-selection="clearUsageSelection" />
            <button class="btn btn-primary" data-testid="usage-print-all" type="button"
                :aria-label="t('reports.printAllSelection', { count: formatNumber(comparison?.pagination?.total ?? report?.pagination?.total ?? 0) })"
                :disabled="loading || exportLoading || printLoading || !(report || comparison)" @click="printAll">
                <span v-if="printLoading" class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
                <i v-else class="bi bi-printer me-2" aria-hidden="true"></i>{{ t('reports.usage.printShort') }}
            </button>
            <button v-if="printLoading" class="btn btn-outline-secondary" data-testid="usage-print-cancel" type="button"
                @click="cancelPrint">{{ t('common.cancel') }}</button>
            <button class="btn btn-outline-primary" data-testid="usage-export" type="button"
                :aria-label="t('reports.usage.export')"
                :disabled="loading || exportLoading || printLoading || !(report || comparison)" @click="exportCsv">
                <span v-if="exportLoading" class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
                <i v-else class="bi bi-download me-2" aria-hidden="true"></i>{{ t('reports.usage.exportShort') }}
            </button>
            <button class="btn btn-outline-secondary" data-testid="usage-refresh" type="button"
                :aria-label="t('reports.usage.refresh')"
                :disabled="refreshLoading || loading || exportLoading || printLoading" @click="refreshSnapshot">
                <span v-if="refreshLoading" class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
                <i v-else class="bi bi-arrow-clockwise me-2" aria-hidden="true"></i>{{ refreshLoading ? t('reports.usage.refreshing') : t('reports.usage.refreshShort') }}
            </button>
        </template>
    </report-header>
    <div v-if="scopedBarcodes.length" class="alert alert-info d-flex justify-content-between align-items-center gap-2 py-2" role="status" data-testid="usage-barcode-scope">
        <span>{{ t('reports.usage.barcodeScope', { count: scopedBarcodes.length }) }}</span>
        <button type="button" class="btn btn-sm btn-outline-primary flex-shrink-0" data-testid="usage-clear-barcode-filter"
            @click="clearBarcodeFilter">{{ t('reports.usage.clearBarcodeFilter') }}</button>
    </div>
    <div v-if="report?.snapshot?.available" class="small text-muted mb-2">
        {{ t('reports.usage.snapshotBuiltAt', { time: formatSnapshotDate(report.snapshot.built_at) }) }}
    </div>
    <div v-if="refreshError" class="alert alert-danger py-2" role="alert">{{ t('reports.usage.refreshError') }}
        <button class="btn btn-link btn-sm p-0 ms-1" type="button" :disabled="refreshLoading" @click="refreshSnapshot">{{ t('common.retry') }}</button>
    </div>
    <div class="card mb-3 usage-filter-controls">
        <div class="card-body">
            <div class="usage-primary-filters">
                <div>
                    <label class="form-label" for="usage-group">{{ t('reports.usage.groupBy') }}</label>
                    <select id="usage-group" class="form-select" v-model="groupBy" @change="changeGroupBy">
                        <option v-for="item in groupOptions" :key="item[0]" :value="item[0]">{{ item[1] }}</option>
                    </select>
                </div>
                <div>
                    <label class="form-label" for="usage-period">{{ t('reports.usage.periodA') }}</label>
                    <select id="usage-period" class="form-select" v-model="period" @change="changePeriod">
                        <option v-for="item in periodOptions" :key="item[0]" :value="item[0]">{{ item[1] }}</option>
                    </select>
                </div>
                <div>
                    <label class="form-label" for="usage-compare-with">{{ t('reports.usage.compareWith') }}</label>
                    <select id="usage-compare-with" class="form-select" v-model="comparisonMode" @change="changeComparison">
                        <option value="none">{{ t('reports.usage.noComparison') }}</option>
                        <option value="same_period_last_year" :disabled="period === 'all'">{{ t('reports.usage.samePeriodLastYear') }}</option>
                        <option value="custom" :disabled="period === 'all'">{{ t('reports.usage.customPeriodB') }}</option>
                    </select>
                </div>
            </div>
            <div v-if="period === 'custom'" class="usage-date-filters mb-3">
                <div class="usage-date-filters__heading small fw-semibold">{{ t('reports.usage.periodA') }}</div>
                <div>
                    <label class="form-label" for="usage-start">{{ t('reports.usage.startDate') }}</label>
                    <input id="usage-start" class="form-control" type="date" v-model="draftStartDate">
                </div>
                <div>
                    <label class="form-label" for="usage-end">{{ t('reports.usage.endDate') }}</label>
                    <input id="usage-end" class="form-control" type="date" v-model="draftEndDate">
                </div>
            </div>
            <div v-if="comparisonMode === 'custom'" class="usage-date-filters mb-3">
                <div class="usage-date-filters__heading small fw-semibold">{{ t('reports.usage.comparisonPreviousRange') }}</div>
                <div>
                    <label class="form-label" for="usage-previous-start">{{ t('reports.usage.startDate') }}</label>
                    <input id="usage-previous-start" v-model="previousStartDate" class="form-control"
                        :class="{ 'is-invalid': periodBStartInvalid }" :aria-invalid="periodBStartInvalid"
                        :required="comparisonMode === 'custom'" type="date">
                </div>
                <div>
                    <label class="form-label" for="usage-previous-end">{{ t('reports.usage.endDate') }}</label>
                    <input id="usage-previous-end" v-model="previousEndDate" class="form-control"
                        :class="{ 'is-invalid': periodBEndInvalid }" :aria-invalid="periodBEndInvalid"
                        :required="comparisonMode === 'custom'" type="date">
                </div>
            </div>
            <p v-if="isComparison" class="small text-muted mb-3" data-testid="usage-comparison-date-hint">
                {{ t('reports.usage.comparisonDateHint') }}
            </p>
            <div class="d-flex flex-wrap gap-2 justify-content-between align-items-center" :class="{ 'mb-3': focusCollectionOpen }" data-testid="usage-filter-actions">
                <div class="catalog-filter-actions">
                    <button type="button" class="btn btn-outline-primary me-2"
                        data-testid="usage-advanced-filters-toggle" :aria-expanded="focusCollectionOpen"
                        aria-controls="usage-advanced-filters" :title="t('catalog.advanced_filters')"
                        @click="toggleFocusCollection">
                        <i class="bi bi-funnel" aria-hidden="true"></i>
                        {{ t('catalog.advanced_filters') }}
                        <i :class="focusCollectionOpen ? 'bi-chevron-up' : 'bi-chevron-down'" class="ms-1" aria-hidden="true"></i>
                    </button>
                    <button type="button" class="btn btn-outline-secondary" data-testid="usage-clear-filters"
                        :aria-label="t('catalog.clear_filters')" :title="t('catalog.clear_filters')" @click="clearFilters">
                        <i class="bi bi-x-circle" aria-hidden="true"></i>
                        {{ t('catalog.clear_filters') }}
                    </button>
                </div>
                <div class="d-flex gap-2" role="group" data-testid="usage-display-controls">
                    <div class="dropdown position-relative">
                        <button type="button" class="btn btn-outline-secondary"
                            data-testid="usage-facet-panel-selector" :class="{ active: showFacetPanelDropdown }"
                            :title="t('reports.collectionReport.selectPanels')"
                            :aria-label="t('reports.collectionReport.selectPanels')" aria-haspopup="true"
                            :aria-expanded="showFacetPanelDropdown" aria-controls="usage-facet-panel-menu"
                            @click="showFacetPanelDropdown = !showFacetPanelDropdown; showColumnDropdown = false">
                            <i class="bi bi-layout-three-columns" aria-hidden="true"></i>
                        </button>
                        <div v-if="showFacetPanelDropdown" id="usage-facet-panel-menu"
                            class="dropdown-menu show"
                            style="position:absolute;right:0;top:100%;margin-top:.25rem;min-width:200px;z-index:1000;" @click.stop>
                            <h6 class="dropdown-header">{{ t('reports.collectionReport.selectPanels') }}</h6>
                            <div class="dropdown-divider"></div>
                            <div v-for="panel in facetPanelOptions" :key="panel[0]" class="dropdown-checkbox-option">
                                <input class="form-check-input" type="checkbox" :id="'usage-panel-' + panel[0]"
                                    :checked="facetPanelVisibility[panel[0]]"
                                    :disabled="(panel[0] === 'rotation' && (groupBy === 'author' || isComparison)) || (panel[0] === 'last_inventory' && groupBy !== 'item')"
                                    :data-testid="'usage-facet-panel-' + panel[0]"
                                    @change="toggleFacetPanel(panel[0], $event.target.checked)">
                                <label class="form-check-label small" :for="'usage-panel-' + panel[0]">{{ panel[1] }}</label>
                            </div>
                            <div class="dropdown-divider"></div>
                            <button class="dropdown-item text-primary" type="button" data-testid="usage-facet-panels-reset"
                                @click="resetFacetPanels">
                                <i class="bi bi-arrow-counterclockwise me-1"></i>{{ t('reports.collectionReport.resetPanels') }}
                            </button>
                        </div>
                        <div v-if="showFacetPanelDropdown" class="usage-facet-panel-backdrop"
                            @click="showFacetPanelDropdown = false"></div>
                    </div>
                    <div class="dropdown position-relative">
                        <button type="button" class="btn btn-outline-secondary"
                            data-testid="usage-column-selector" :class="{ active: showColumnDropdown }"
                            :title="t('reports.usage.columns')" :aria-label="t('reports.usage.columns')"
                            aria-haspopup="true" :aria-expanded="showColumnDropdown" aria-controls="usage-column-menu"
                            @click="showColumnDropdown = !showColumnDropdown; showFacetPanelDropdown = false">
                            <i class="bi bi-sliders" aria-hidden="true"></i>
                        </button>
                        <div v-if="showColumnDropdown" id="usage-column-menu" class="dropdown-menu show"
                            style="position:absolute;right:0;top:100%;margin-top:.25rem;min-width:200px;z-index:1000;" @click.stop>
                            <h6 class="dropdown-header">{{ t('reports.usage.columns') }}</h6>
                            <div class="dropdown-divider"></div>
                            <label v-for="column in columnOptions" :key="column[0]" class="dropdown-checkbox-option">
                                <input type="checkbox" class="form-check-input" :checked="selectedColumns.includes(column[0])"
                                    :data-testid="'usage-column-' + column[0]"
                                    @change="toggleSelectedColumn(column[0], $event.target.checked)">
                                <span class="form-check-label small">{{ column[1] }}</span>
                            </label>
                            <div class="dropdown-divider"></div>
                            <button class="dropdown-item text-primary" type="button" data-testid="usage-columns-reset"
                                @click="resetSelectedColumns">
                                <i class="bi bi-arrow-counterclockwise me-1"></i>{{ t('common.reset') }}
                            </button>
                        </div>
                        <div v-if="showColumnDropdown" class="usage-column-dropdown-backdrop"
                            @click="showColumnDropdown = false"></div>
                    </div>
                </div>
            </div>
            <div v-if="focusCollectionOpen" id="usage-advanced-filters" class="mb-3" data-testid="usage-focus-collection">
                <div class="row g-3 pt-3">
                    <div class="col-12">
                        <label class="form-label" for="usage-report-search">{{ t('reports.usage.searchReport') }}</label>
                        <input id="usage-report-search" class="form-control" type="search" maxlength="200"
                            v-model="draftReportSearch" :placeholder="t('reports.usage.searchReportHint')">
                    </div>
                    <div class="col-12">
                        <label class="form-label" for="usage-barcode-filter">{{ t('reports.usage.filterBarcodes') }}</label>
                        <div class="input-group">
                            <textarea id="usage-barcode-filter" class="form-control" rows="2"
                                data-testid="usage-barcode-filter" v-model="draftBarcodeFilter"
                                :placeholder="t('reports.usage.filterBarcodesHint')"></textarea>
                            <button type="button" class="btn btn-outline-primary" data-testid="usage-apply-barcode-filter"
                                @click="applyBarcodeFilter">{{ t('reports.usage.applyBarcodeFilter') }}</button>
                        </div>
                    </div>
                </div>
                <section v-if="report || comparison" class="usage-graphical-facets mt-3" data-testid="usage-graphical-facets">
                <p v-if="!visibleFacetPanels.length" class="small text-muted mb-0">{{ t('reports.usage.noGraphicalFacetsSelected') }}</p>
                <template v-else>
                <p class="small text-muted mb-2" data-testid="usage-facet-metric-basis">
                    {{ t('reports.usage.facetMetricBasis', { metric: facetMetricLabel }) }}
                </p>
                <div class="row g-3">
                    <div v-if="facetPanelVisibility.shelf" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-shelf">
                        <breakdown-panel :title="t('reports.usage.filter_shelf')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('shelf')" :active-values="draftFilters.shelf"
                            :label-fn="shelfFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('shelf', $event)" />
                    </div>
                    <div v-if="facetPanelVisibility.medium_type" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-medium_type">
                        <breakdown-panel :title="t('reports.mostBorrowed.bySupport')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('medium_type')" :active-values="draftFilters.medium_type"
                            :label-fn="mediumTypeFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('medium_type', $event)" />
                    </div>
                    <div v-if="facetPanelVisibility.collection" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-collection">
                        <breakdown-panel :title="t('reports.mostBorrowed.byGenre')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('collection')" :active-values="draftFilters.collection"
                            :label-fn="collectionFacetLabel" :format-count="formatFacetMetricValue"
                            @toggle="toggleGraphicalFacet('collection', $event)" />
                    </div>
                    <div v-if="facetPanelVisibility.target_audience" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-target_audience">
                        <breakdown-panel :title="t('reports.mostBorrowed.byAudience')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('target_audience')" :active-values="draftFilters.target_audience"
                            :label-fn="audienceFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('target_audience', $event)" />
                    </div>
                    <div v-if="facetPanelVisibility.level" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-level">
                        <breakdown-panel :title="t('reports.usage.filter_level')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('level')" :active-values="draftFilters.level"
                            :label-fn="levelFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('level', $event)">
                            <p class="small text-muted mt-2 mb-2">{{ t('reports.usage.levelSemantics') }}</p>
                            <label class="form-label small" for="usage-search-level">{{ t('reports.usage.filter_level') }}</label>
                            <autocomplete-input :model-value="searches.level" :placeholder="t('reports.usage.search')"
                                :fetch-results="query => loadOptions('level', query)" :format-result="formatFacetResult"
                                :min-chars="0" :search-on-focus="true"
                                :other-input-attrs="{ id: 'usage-search-level', 'aria-label': t('reports.usage.filter_level'), 'data-testid': 'usage-filter-level' }"
                                @update:model-value="searches.level = $event" @select="addFilterOption('level', $event)" />
                            <div v-if="facetErrors.level" class="small text-danger mt-1" role="alert">
                                {{ t('reports.usage.facetLoadError') }}
                                <button class="btn btn-link btn-sm p-0 ms-1" type="button" @click="loadOptions('level')">{{ t('common.retry') }}</button>
                            </div>
                        </breakdown-panel>
                    </div>
                    <div v-if="facetPanelVisibility.reader_age" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-reader-age">
                        <breakdown-panel :title="t('reports.usage.filter_reader_age')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('reader_age')" :active-values="draftFilters.reader_age"
                            :label-fn="readerAgeFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('reader_age', $event)" />
                    </div>
                    <div v-if="facetPanelVisibility.author" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-author">
                        <breakdown-panel :title="t('reports.usage.filter_author')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('author')" :active-values="draftFilters.author"
                            :label-fn="authorFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('author', $event)">
                            <label class="form-label small" for="usage-search-author">{{ t('reports.usage.filter_author') }}</label>
                            <autocomplete-input :model-value="searches.author" :placeholder="t('reports.usage.search')"
                                :fetch-results="query => loadOptions('author', query)" :format-result="formatFacetResult"
                                :min-chars="0" :search-on-focus="true"
                                :other-input-attrs="{ id: 'usage-search-author', 'aria-label': t('reports.usage.filter_author'), 'data-testid': 'usage-filter-author' }"
                                @update:model-value="searches.author = $event" @select="addFilterOption('author', $event)" />
                            <div v-if="facetErrors.author" class="small text-danger mt-1" role="alert">
                                {{ t('reports.usage.facetLoadError') }}
                                <button class="btn btn-link btn-sm p-0 ms-1" type="button" @click="loadOptions('author')">{{ t('common.retry') }}</button>
                            </div>
                        </breakdown-panel>
                    </div>
                    <div v-if="facetPanelVisibility.language" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-language">
                        <breakdown-panel :title="t('reports.usage.language')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('language')" :active-value="draftAdvanced.language"
                            :label-fn="languageFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('language', $event)">
                            <div v-if="facetErrors.language" class="small text-danger mt-2" role="alert">
                                {{ t('reports.usage.facetLoadError') }}
                                <button class="btn btn-link btn-sm p-0 ms-1" type="button" @click="loadOptions('language', '')">{{ t('common.retry') }}</button>
                            </div>
                        </breakdown-panel>
                    </div>
                    <div v-if="facetPanelVisibility.condition" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-condition">
                        <breakdown-panel :title="t('reports.usage.condition')"
                            :subtitle="t('reports.mostBorrowed.clickToFilter')"
                            :rows="graphicalFacetRows('condition')" :active-value="draftAdvanced.condition"
                            :label-fn="conditionFacetLabel" :format-count="formatFacetMetricValue" @toggle="toggleGraphicalFacet('condition', $event)">
                            <div v-if="facetErrors.condition" class="small text-danger mt-2" role="alert">
                                {{ t('reports.usage.facetLoadError') }}
                                <button class="btn btn-link btn-sm p-0 ms-1" type="button" @click="loadOptions('condition', '')">{{ t('common.retry') }}</button>
                            </div>
                        </breakdown-panel>
                    </div>
                    <div v-if="facetPanelVisibility.last_inventory && groupBy === 'item'" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-last-inventory">
                        <div class="card h-100">
                            <div class="card-body">
                                <h3 class="h6">{{ t('reports.usage.lastInventory') }}</h3>
                                <label class="form-check">
                                    <input v-model="draftAdvanced.only_missing_last_inventoried_at" class="form-check-input" type="checkbox" data-testid="usage-filter-missing-last-inventory">
                                    <span class="form-check-label">{{ t('reports.usage.lastInventoryMissing') }}</span>
                                </label>
                            </div>
                        </div>
                    </div>
                    <div v-if="facetPanelVisibility.rotation && groupBy !== 'author' && !isComparison" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-rotation">
                        <metric-distribution-panel :metric="selectedMetricFacet" :metric-options="metricFacetOptions"
                            :histogram="metricFacetHistogram" :model-min="metricFacetMin" :model-max="metricFacetMax"
                            :scale="metricFacetScale" :suffix="metricFacetSuffix" :step="metricFacetStep"
                            :metric-label="t('reports.usage.quantitativeMetrics')"
                            :minimum-label="t('reports.usage.metricMinimum')" :maximum-label="t('reports.usage.metricMaximum')"
                            :value-count-label="t('reports.usage.metricValueCount', { count: formatNumber(metricFacetHistogram.value_count) })"
                            :missing-label="t('reports.usage.missingValue')"
                            :show-missing-count="selectedMetricFacet !== 'crew_score'"
                            @update:metric="setMetricFacet($event)"
                            @update:model-min="setMetricFacetBound('min', $event)"
                            @update:model-max="setMetricFacetBound('max', $event)" />
                        <div v-if="selectedMetricFacet === 'crew_score' && facetErrors.crew_score"
                            class="small text-danger mt-2" role="alert">
                            {{ t('reports.usage.facetLoadError') }}
                            <button class="btn btn-link btn-sm p-0 ms-1" type="button"
                                @click="loadOptions('crew_score', '', true)">{{ t('common.retry') }}</button>
                        </div>
                    </div>
                    <div v-if="facetPanelVisibility.publication_year" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-publication_year">
                        <pub-year-panel :histogram-data="publicationYearHistogram" :format-count="formatFacetMetricValue"
                            :missing-count="publicationYearMissingCount" :show-missing-when-empty="true"
                            :include-missing="draftAdvanced.include_missing_publication_year"
                            :model-min="publicationYearModelMin" :model-max="publicationYearModelMax"
                            @update:model-min="setPublicationYearMin" @update:model-max="setPublicationYearMax"
                            @update:include-missing="setPublicationYearIncludeMissing" />
                    </div>
                    <div v-if="facetPanelVisibility.acquisition_year" class="col-12 col-md-6 col-xl-4" data-testid="usage-facet-acquisition_year">
                        <pub-year-panel :title="t('reports.collectionReport.histoAcqYear')"
                            color-mode="solid" :histogram-data="acquisitionYearHistogram" :format-count="formatFacetMetricValue"
                            :missing-count="acquisitionYearMissingCount" :show-missing-when-empty="true"
                            :include-missing="draftAdvanced.include_missing_acquisition_date"
                            :model-min="acquisitionYearModelMin" :model-max="acquisitionYearModelMax"
                            @update:model-min="setAcquisitionYearMin" @update:model-max="setAcquisitionYearMax"
                            @update:include-missing="setAcquisitionYearIncludeMissing">
                            <div v-if="facetErrors.acquisition_year" class="small text-danger mt-2" role="alert">
                                {{ t('reports.usage.facetLoadError') }}
                                <button class="btn btn-link btn-sm p-0" type="button" @click="loadOptions('acquisition_year', '')">{{ t('common.retry') }}</button>
                            </div>
                        </pub-year-panel>
                    </div>
                </div>
                </template>
        </section>
                <div class="d-flex flex-wrap gap-2 mt-3">
                    <button class="btn btn-primary btn-sm" data-testid="usage-apply-filters" type="button"
                        :aria-label="t('reports.usage.applyFilters')" :disabled="!hasDraftChanges || loading"
                        @click="applyDraftFilters">{{ t('reports.usage.applyFiltersShort') }}</button>
                    <button v-if="hasDraftChanges" class="btn btn-outline-secondary btn-sm" type="button"
                        :aria-label="t('reports.usage.cancelFilterDraft')"
                        @click="cancelDraftFilters">{{ t('reports.usage.cancelFilterDraftShort') }}</button>
                </div>
            </div>
            <div v-if="dateError && (isComparison && period === 'all'
                || !(isComparison && comparisonMode === 'custom' && (!previousStartDate || !previousEndDate)))"
                class="alert alert-danger py-2" role="alert">
                {{ t(isComparison && period === 'all'
                    ? 'reports.usage.comparisonRequiresFinitePeriod' : 'reports.usage.invalidDateRange') }}
            </div>
        </div>
    </div>
    <div v-if="!report && comparison" class="small text-muted mb-3" role="status">
        {{ t('reports.usage.comparisonHistoryRanges', comparisonChronologicalRanges) }}
    </div>
    <p v-if="!report && comparison" class="small text-muted mb-3" data-testid="usage-comparison-trend-note">
        {{ t('reports.usage.comparisonTrendNote') }}
    </p>
    <div v-if="activeFilterChips.length" class="d-flex flex-wrap gap-2 align-items-center mb-2" data-testid="usage-active-filters">
        <span class="small fw-semibold">{{ t('reports.usage.activeFilters') }}</span>
        <span v-for="chip in activeFilterChips" :key="chip.field + ':' + chip.key" class="badge text-bg-secondary">{{ activeChipLabel(chip) }}: {{ chip.label }}
            <button class="btn-close btn-close-white ms-1" type="button" :aria-label="t('reports.usage.removeFilter', { value: chip.label })" @click="removeFilter(chip.field, chip.key)"></button></span>
    </div>
    <div v-if="error" class="alert alert-danger" role="alert">
        {{ needsSnapshotRefresh ? t('reports.usage.snapshotRefreshRequired') : t('reports.loadError') }}
        <button v-if="needsSnapshotRefresh" class="btn btn-link btn-sm p-0 ms-1" data-testid="usage-refresh-required"
            type="button" :disabled="refreshLoading" @click="refreshSnapshot">{{ t('reports.usage.refresh') }}</button>
        <button v-else class="btn btn-link btn-sm p-0 ms-1" type="button" :disabled="loading" @click="loadReport">{{ t('common.retry') }}</button>
    </div>
    <div v-if="actionError" class="alert alert-danger" role="alert">
        {{ t(actionError === 'export' ? 'reports.usage.exportError' : 'reports.usage.printError') }}
        <button class="btn btn-link btn-sm p-0 ms-1" type="button" :disabled="exportLoading || printLoading"
            @click="actionError === 'export' ? exportCsv() : printAll()">{{ t('common.retry') }}</button>
    </div>
        <div v-if="unsupportedHistoricalCriteria" class="alert alert-warning" role="alert"
            data-testid="usage-unsupported-criteria">
            {{ t('reports.usage.unsupportedHistoricalCriteria') }}
        </div>
        <div v-if="selectionTransferError" class="alert alert-danger" role="alert" data-testid="usage-selection-transfer-error">
            {{ t('reports.usage.selectionTransferError') }}
        </div>
        <data-table v-if="!unsupportedHistoricalCriteria && (report || comparison?.groups || loading)"
        :columns="usageTableColumns" :rows="rows" :loading="loading"
        :empty-message="t('reports.usage.empty')"
        row-key="key" card table-class="usage-report-table"
        :data-testid="comparison?.groups ? 'usage-comparison-grid' : 'usage-report-grid'"
        :sort-column="sortColumnKey" :sort-direction="direction"
        @sort="changeColumnSort">
        <template #header-selection>
            <input class="form-check-input" type="checkbox" data-testid="usage-select-visible"
                :checked="allVisibleUsageRowsSelected" :disabled="!selectableVisibleRows.length"
                :aria-label="t('reports.usage.selectVisibleRows')"
                @change="toggleVisibleUsageRows($event.target.checked)">
        </template>
        <template #row="{ row }">
            <template v-for="column in usageTableColumns" :key="column.key">
                    <td v-if="column.key === 'selection'" class="text-center">
                        <input class="form-check-input" type="checkbox"
                            :data-testid="'usage-select-row-' + getUsageEntityId(row)"
                            :checked="selectedReportRows.has(String(getUsageEntityId(row)))"
                            :aria-label="t('reports.usage.selectRow', { title: row.title || row.label || row.item_id || row.key })"
                            @change="toggleUsageRow(row, $event.target.checked)">
                    </td>
                    <record-cell v-else-if="column.key === 'label' && ['item', 'title'].includes(groupBy)"
                        :class="{ 'usage-sorted-column': sortColumnKey === column.key }"
                        :record-id="row.title_id ?? row.key" :title="row.title || row.label || t('reports.usage.missingValue')"
                        :authors="row.authors || []" :collection="row.collection || ''"
                        :series-number="row.series_number || ''" :item-id="groupBy === 'item' ? row.item_id || '' : ''">
                        <template #details><span v-if="row.medium_type" class="badge bg-secondary">{{ row.medium_type }}</span></template>
                    </record-cell>
                    <th v-else-if="column.key === 'label'" scope="row"
                        :class="{ 'usage-sorted-column': sortColumnKey === column.key }">{{ row.label || t('reports.usage.missingValue') }}</th>
                    <td v-else class="text-end" :class="{ 'usage-sorted-column': sortColumnKey === column.key }">
                        <comparison-metric-cell v-if="row.current"
                            :older-value="formatComparisonValues(row, column.key).older"
                            :newer-value="formatComparisonValues(row, column.key).newer"
                            :difference-value="formatComparisonValues(row, column.key).difference"
                            :trend-points="comparisonTrendPoints(row, column.key)"
                            :trend-label="comparisonTrendLabel(column.key)"
                            :trend-scale-max="comparisonTrendScaleMax(column.key)"
                            :difference-label="t('reports.usage.comparisonCellDifference')"
                            :data-testid="'usage-comparison-cell-' + column.key" />
                        <template v-else>{{ formatUsageCell(row, column.key) }}</template>
                    </td>
            </template>
        </template>
        <template v-if="report" #footer>
            <tfoot data-testid="usage-summary-footer">
                <tr class="table-light fw-semibold">
                    <template v-for="column in usageTableColumns" :key="column.key">
                        <td v-if="column.key === 'selection'"></td>
                        <td v-else-if="column.key === 'label'"
                            :class="{ 'usage-sorted-column': sortColumnKey === column.key }"></td>
                        <td v-else-if="column.key === 'loan_count'" class="text-end"
                            :class="{ 'usage-sorted-column': sortColumnKey === column.key }">
                            {{ formatNumber(report.summary.loan_count) }}
                        </td>
                        <td v-else-if="column.key === 'copy_count'" class="text-end"
                            :class="{ 'usage-sorted-column': sortColumnKey === column.key }">
                            {{ formatNumber(report.summary.filtered_copy_count) }}
                        </td>
                        <td v-else-if="column.key === 'title_count'" class="text-end"
                            :class="{ 'usage-sorted-column': sortColumnKey === column.key }">
                            {{ formatNumber(report.summary.filtered_title_count) }}
                        </td>
                        <td v-else :class="{ 'usage-sorted-column': sortColumnKey === column.key }"></td>
                    </template>
                </tr>
            </tfoot>
        </template>
    </data-table>
    <pagination v-if="(comparison?.pagination?.total ?? report?.pagination?.total ?? 0) > 0 && !loading" class="mt-3 usage-pagination"
        :current-page="page + 1" :page-size="pageSize"
        :page-sizes="[10, 25, 50, 100]"
        :total-items="comparison?.pagination?.total ?? report?.pagination?.total ?? 0" :total-pages="totalPages"
        @page-change="goToPage" @page-size-change="changePageSize" />
</section>`
});
