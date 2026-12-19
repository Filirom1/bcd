import Modal from '../ui/Modal.js';

const { defineComponent, ref, watch } = Vue;

export default defineComponent({
    name: 'CatalogExport',

    components: { Modal },

    props: {
        show: {
            type: Boolean,
            default: false
        },
        selectedCount: {
            type: Number,
            default: 0
        }
    },

    emits: ['close', 'export'],

    setup(props, { emit }) {
        const selectedFormat = ref('csv');
        const selectedScope = ref(props.selectedCount > 0 ? 'selection' : 'all');

        watch(() => props.show, show => {
            if (show) {
                selectedFormat.value = 'csv';
                selectedScope.value = props.selectedCount > 0 ? 'selection' : 'all';
            }
        });

        const handleExport = () => {
            if (selectedScope.value === 'selection' && props.selectedCount === 0) return;
            emit('export', { format: selectedFormat.value, scope: selectedScope.value });
        };

        return {
            selectedFormat,
            selectedScope,
            handleExport
        };
    },

    template: `
        <modal :show="show" size="md" centered @close="$emit('close')">
            <template #header>
                <i class="bi bi-download me-2"></i>{{ $t('catalog.export_dialog_title') }}
            </template>

            <div class="mb-3">
                <label for="catalog-export-format" class="form-label fw-bold">
                    <i class="bi bi-file-earmark-arrow-down me-1"></i>
                    {{ $t('catalog.export_format') }}
                </label>
                <select id="catalog-export-format" v-model="selectedFormat" class="form-select" data-testid="catalog-export-format">
                    <option value="csv">{{ $t('catalog.export_format_csv') }}</option>
                    <option value="marc21">{{ $t('catalog.export_format_marc21') }}</option>
                    <option value="unimarc">{{ $t('catalog.export_format_unimarc') }}</option>
                </select>
            </div>

            <fieldset>
                <legend class="form-label fw-bold">
                    <i class="bi bi-collection me-1"></i>
                    {{ $t('catalog.export_scope') }}
                </legend>
                <div class="form-check mb-2">
                    <input
                        id="catalog-export-all"
                        v-model="selectedScope"
                        class="form-check-input"
                        type="radio"
                        name="catalog-export-scope"
                        value="all"
                        data-testid="catalog-export-all"
                    >
                    <label class="form-check-label" for="catalog-export-all">
                        {{ $t('catalog.export_scope_all') }}
                    </label>
                </div>
                <div class="form-check">
                    <input
                        id="catalog-export-selection"
                        v-model="selectedScope"
                        class="form-check-input"
                        type="radio"
                        name="catalog-export-scope"
                        value="selection"
                        :disabled="selectedCount === 0"
                        data-testid="catalog-export-selection"
                    >
                    <label class="form-check-label" for="catalog-export-selection">
                        {{ $t('catalog.export_scope_selection', { count: selectedCount }) }}
                    </label>
                </div>
                <div class="form-text">{{ $t('catalog.export_scope_help') }}</div>
            </fieldset>

            <template #footer>
                <button type="button" class="btn btn-secondary" @click="$emit('close')">
                    {{ $t('common.cancel') }}
                </button>
                <button
                    type="button"
                    class="btn btn-primary"
                    :disabled="selectedScope === 'selection' && selectedCount === 0"
                    data-testid="catalog-export-confirm"
                    @click="handleExport"
                >
                    <i class="bi bi-download me-1"></i>{{ $t('catalog.export_confirm') }}
                </button>
            </template>
        </modal>
    `
});
