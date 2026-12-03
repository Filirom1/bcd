/**
 * BulkEditPanel Component
 * Bulk editing panel for physical inventory items only
 */

const { defineComponent, ref, computed, watch } = Vue;
const { useI18n } = VueI18n;
import { parseJsonSetting } from '../../utils/domain.js';
import FilterSelect from '../ui/FilterSelect.js';
import ShelfLocationPicker from '../ui/ShelfLocationPicker.js';

export default defineComponent({
    name: 'BulkEditPanel',

    components: {
        FilterSelect,
        ShelfLocationPicker
    },

    props: {
        selectedCount: {
            type: Number,
            required: true
        },
        settings: {
            type: Object,
            default: () => ({})
        },
        fieldMaxLength: {
            type: Function,
            default: () => null
        }
    },

    emits: ['apply', 'delete'],

    setup(props, { emit }) {
        const { t } = useI18n();

        // Item fields
        const itemCondition = ref('unchanged');
        const itemStatus = ref('unchanged');
        const loanable = ref('unchanged');
        const shelfLocation = ref('');
        const callNumber = ref('');
        const autoCallNumber = ref(false);

        // Choosing a shelf means the call number must follow the configured
        // shelf rule for every selected item. The API performs the per-record
        // generation during the bulk update.
        watch(shelfLocation, (value) => {
            if (value.trim() && value !== '__clear__') {
                autoCallNumber.value = true;
            }
        });

        const shelfLocationOptions = computed(() => {
            return parseJsonSetting(props.settings?.catalog_shelf_locations, []);
        });

        // FilterSelect options
        const conditionOptions = computed(() => [
            { value: 'unchanged', label: `— ${t('inventory.bulk_edit.unchanged')} —` },
            { value: 'good', label: t('item.condition_good') },
            { value: 'damaged', label: t('item.condition_damaged') }
        ]);

        const statusOptions = computed(() => [
            { value: 'unchanged', label: `— ${t('inventory.bulk_edit.unchanged')} —` },
            { value: 'available', label: t('item.status_available') },
            { value: 'in_repair', label: t('item.status_in_repair') },
            { value: 'withdrawn', label: t('item.status_withdrawn') },
            { value: 'lost', label: t('item.status_lost') }
        ]);

        const hasChanges = computed(() => {
            return itemCondition.value !== 'unchanged' ||
                   itemStatus.value !== 'unchanged' ||
                   loanable.value !== 'unchanged' ||
                   shelfLocation.value.trim() !== '' ||
                   callNumber.value.trim() !== '' ||
                   autoCallNumber.value;
        });

        // Convert field value to payload: '__clear__' -> '' (clear), '' -> skip, else use as-is
        const toPayload = (v) => {
            const trimmed = v.trim();
            if (trimmed === '__clear__') return '';
            if (trimmed === '') return null;  // null = skip
            return trimmed;
        };

        const handleApply = () => {
            if (props.selectedCount === 0) {
                return;
            }

            const payload = {
                item_updates: {}
            };

            // Item updates
            if (itemCondition.value !== 'unchanged') {
                payload.item_updates.condition = itemCondition.value;
            }
            if (itemStatus.value !== 'unchanged') {
                payload.item_updates.status = itemStatus.value;
            }
            if (loanable.value !== 'unchanged') {
                payload.item_updates.loanable = loanable.value === 'yes';
            }
            const shelfVal = toPayload(shelfLocation.value);
            if (shelfVal !== null) payload.item_updates.shelf_location = shelfVal;

            if (autoCallNumber.value) {
                payload.auto_call_number = true;
            } else {
                const callNumberVal = toPayload(callNumber.value);
                if (callNumberVal !== null) payload.item_updates.call_number = callNumberVal;
            }

            emit('apply', payload);
        };

        const handleDelete = () => {
            if (props.selectedCount === 0) {
                return;
            }
            emit('delete');
        };

        return {
            t,
            itemCondition,
            itemStatus,
            loanable,
            shelfLocation,
            shelfLocationOptions,
            callNumber,
            autoCallNumber,
            conditionOptions,
            statusOptions,
            hasChanges,
            handleApply,
            handleDelete
        };
    },

    template: `
        <div class="bulk-edit-panel">
            <div class="card-body">
                <h6 class="text-uppercase text-muted small mb-3">
                    {{ t('inventory.bulk_edit.title') }}
                    <span v-if="selectedCount > 0" class="badge bg-secondary ms-2">
                        {{ selectedCount }}
                    </span>
                </h6>

                <!-- Item fields -->
                <div class="mb-3">
                    <label class="form-label small fw-bold">{{ t('inventory.bulk_edit.item_section') }}</label>

                    <div class="mb-2">
                        <filter-select
                            v-model="itemCondition"
                            :options="conditionOptions"
                            :label="t('inventory.bulk_edit.condition')"
                            :show-placeholder="false"
                        />
                    </div>

                    <div class="mb-2">
                        <filter-select
                            v-model="itemStatus"
                            :options="statusOptions"
                            :label="t('inventory.bulk_edit.status')"
                            :show-placeholder="false"
                        />
                    </div>

                    <div class="mb-2">
                        <label class="form-label small">{{ t('inventory.bulk_edit.loanable') }}</label>
                        <div class="btn-group btn-group-sm w-100" role="group">
                            <input type="radio" class="btn-check" id="loanable-unchanged" value="unchanged" v-model="loanable">
                            <label class="btn btn-outline-secondary" for="loanable-unchanged">
                                {{ t('inventory.bulk_edit.unchanged') }}
                            </label>

                            <input type="radio" class="btn-check" id="loanable-yes" value="yes" v-model="loanable">
                            <label class="btn btn-outline-secondary" for="loanable-yes">
                                {{ t('common.yes') }}
                            </label>

                            <input type="radio" class="btn-check" id="loanable-no" value="no" v-model="loanable">
                            <label class="btn btn-outline-secondary" for="loanable-no">
                                {{ t('common.no') }}
                            </label>
                        </div>
                    </div>

                    <div class="mb-2">
                        <label class="form-label small">{{ t('inventory.bulk_edit.location') }}</label>
                        <shelf-location-picker
                            v-model="shelfLocation"
                            :locations="shelfLocationOptions"
                            :max-length="fieldMaxLength('item_updates.shelf_location')"
                            name="shelf_location"
                            :placeholder="t('inventory.bulk_edit.location_placeholder')"
                            :extra-options="[{ label: '__clear__', display: t('inventory.bulk_edit.clear_value') }]"
                            input-class="form-control-sm"
                        />
                    </div>

                    <div class="mb-2">
                        <label class="form-label small">{{ t('catalog.call_number') }}</label>
                        <input
                            type="text"
                            class="form-control form-control-sm"
                            v-model="callNumber"
                            name="call_number"
                            :disabled="autoCallNumber"
                            :placeholder="t('inventory.bulk_edit.call_number_placeholder')"
                            :maxlength="fieldMaxLength('item_updates.call_number') || undefined"
                        />
                        <div class="form-check mt-2">
                            <input
                                id="inventory-auto-call-number"
                                type="checkbox"
                                class="form-check-input"
                                v-model="autoCallNumber"
                            />
                            <label class="form-check-label small" for="inventory-auto-call-number">
                                {{ t('inventory.bulk_edit.auto_call_number') }}
                            </label>
                        </div>
                        <div class="form-text">{{ t('inventory.bulk_edit.auto_call_number_help') }}</div>
                    </div>
                </div>

                <!-- Action buttons -->
                <div class="d-grid gap-2">
                    <button
                        class="btn btn-primary btn-sm"
                        @click="handleApply"
                        :disabled="selectedCount === 0"
                    >
                        <i class="bi bi-check-circle me-1"></i>
                        {{ t('inventory.bulk_edit.apply') }}
                        <span v-if="selectedCount > 0">({{ selectedCount }})</span>
                    </button>

                    <button
                        class="btn btn-danger btn-sm"
                        @click="handleDelete"
                        :disabled="selectedCount === 0"
                    >
                        <i class="bi bi-trash me-1"></i>
                        {{ t('inventory.bulk_edit.delete') }}
                        <span v-if="selectedCount > 0">({{ selectedCount }})</span>
                    </button>
                </div>
            </div>
        </div>
    `
});
