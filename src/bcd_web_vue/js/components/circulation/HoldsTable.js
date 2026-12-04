const { defineComponent, computed } = Vue;
const { useI18n } = VueI18n;
import DataTable from '../ui/DataTable.js';

export default defineComponent({
    name: 'HoldsTable',

    components: {
        DataTable
    },

    props: {
        holds: {
            type: Array,
            default: () => []
        },
        mode: {
            type: String,
            required: true,
            validator: value => ['borrower', 'record'].includes(value)
        },
        formatDate: {
            type: Function,
            default: value => value
        }
    },

    emits: ['view', 'cancel', 'checkout'],

    setup(props, { emit }) {
        const { t } = useI18n();
        const columns = computed(() => props.mode === 'record'
            ? [
                { key: 'borrower_name', label: t('borrowers.name') },
                { key: 'queue_position', label: t('holds.queue_position') },
                { key: 'status', label: t('circulation.status') },
                { key: 'created_at', label: t('holds.hold_date') }
            ]
            : [
                { key: 'title', label: t('catalog.title') },
                { key: 'status', label: t('circulation.status') },
                { key: 'actions', label: t('common.actions'), headerClass: 'text-end' }
            ]);

        return { t, columns, emit };
    },

    template: `
        <div v-if="holds.length" class="table-responsive">
            <data-table
                :columns="columns"
                :rows="holds"
                row-key="id"
                table-class="table-sm"
                bare
            >
                <template #row="{ row: hold }">
                    <template v-if="mode === 'record'">
                        <td>
                            <a
                                href="#"
                                @click.prevent="emit('view', hold.borrower_string_id)"
                                class="link-entity fw-bold"
                            >{{ hold.borrower_name || hold.borrower_string_id }}</a>
                        </td>
                        <td>#{{ hold.queue_position }}</td>
                        <td>
                            <span v-if="hold.status === 'ready'" class="badge bg-success">
                                <i class="bi bi-check-circle me-1"></i>{{ t('holds.status.ready') }}
                            </span>
                            <span v-else class="badge bg-secondary">{{ t('holds.status.waiting') }}</span>
                        </td>
                        <td>{{ formatDate(hold.created_at) }}</td>
                    </template>
                    <template v-else>
                        <td>
                            <a
                                href="#"
                                @click.prevent="emit('view', hold.bibliographic_record_id)"
                                class="link-entity fw-bold"
                            >{{ hold.title }}</a>
                        </td>
                        <td>
                            <span v-if="hold.status === 'ready'" class="badge bg-success">
                                <i class="bi bi-check-circle me-1"></i>{{ t('holds.status.ready') }}
                            </span>
                            <span v-else class="badge bg-secondary">
                                #{{ hold.queue_position }} {{ t('holds.status.waiting') }}
                            </span>
                        </td>
                        <td class="text-end">
                            <button
                                v-if="hold.available_for_checkout"
                                type="button"
                                class="btn btn-sm btn-success me-1"
                                :data-testid="'hold-checkout-' + hold.id"
                                :title="t('holds.checkout_hold')"
                                @click="emit('checkout', hold)"
                            >
                                <i class="bi bi-box-arrow-in-right me-1" aria-hidden="true"></i>{{ t('holds.checkout_hold') }}
                            </button>
                            <button
                                class="btn btn-sm btn-outline-danger"
                                @click="emit('cancel', hold.id)"
                                :title="t('holds.cancel')"
                            >
                                <i class="bi bi-x-lg"></i>
                            </button>
                        </td>
                    </template>
                </template>
            </data-table>
        </div>
        <div v-else class="text-muted small">{{ t('holds.no_holds') }}</div>
    `
});
