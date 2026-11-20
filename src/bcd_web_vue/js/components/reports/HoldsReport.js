/**
 * Holds Report Component
 * Shows active holds/reservations with status filtering
 */

const { defineComponent, computed } = Vue;
const { useI18n } = VueI18n;
import { useReport } from '../../composables/useReport.js';
import { useGlobalModal } from '../../composables/useGlobalModal.js';
import ReportHeader from '../ui/ReportHeader.js';
import ReportFilters from './ReportFilters.js';
import DataTable from '../ui/DataTable.js';
import RecordCell from '../catalog/RecordCell.js';
import Pagination from '../ui/Pagination.js';

export default defineComponent({
    name: 'HoldsReport',

    components: {
        ReportHeader,
        ReportFilters,
        DataTable,
        RecordCell,
        Pagination
    },

    setup() {
        const { t, d } = useI18n();
        const {
            data, loading, error, classFilter, paginatedData, currentPage, pageSize, totalItems, totalPages,
            printAllLoading, printAllError, loadReport, retryReport, printAllReport,
            cancelPrintAll, goToPage, setPageSize
        } = useReport('holds', { syncUrl: true });
        const { openBorrower } = useGlobalModal();

        // Define table columns
        const columns = computed(() => [
            { key: 'borrower_name', label: t('reports.holds.borrower') },
            { key: 'class_name', label: t('reports.holds.class') },
            { key: 'title', label: t('reports.holds.title_book') },
            { key: 'status', label: t('reports.holds.status') },
            { key: 'queue_position', label: t('reports.holds.queue') },
            { key: 'expiration_date', label: t('reports.holds.expiration') }
        ]);

        // Get badge class for status
        const getStatusBadgeClass = (status) => {
            const badgeMap = {
                'waiting': 'bg-primary',
                'ready': 'bg-success',
                'expired': 'bg-danger',
                'fulfilled': 'bg-secondary',
                'cancelled': 'bg-secondary'
            };
            return badgeMap[status] || 'bg-secondary';
        };

        // Get status label
        const getStatusLabel = (status) => {
            const labelMap = {
                'waiting': t('reports.holds.status_waiting'),
                'ready': t('reports.holds.status_ready'),
                'expired': t('reports.holds.status_expired'),
                'fulfilled': t('reports.holds.status_fulfilled'),
                'cancelled': t('reports.holds.status_cancelled')
            };
            return labelMap[status] || status;
        };
        const printAll = () => printAllReport({
            title: t('reports.holds.title'),
            headers: columns.value.map(column => column.label),
            metadata: [
                [t('reports.class'), classFilter.value || t('reports.allClasses')],
            ],
            warningText: t('reports.printLargeWarning', { count: totalItems.value }),
            rowValues: item => [
                item.borrower_name,
                item.class_name || t('reports.overdue.noClass'),
                item.title,
                getStatusLabel(item.status),
                item.queue_position,
                item.expiration_date || '',
            ],
        });

        loadReport(false);

        return {
            t,
            d,
            columns,
            data,
            loading,
            error,
            classFilter,
            paginatedData,
            currentPage,
            pageSize,
            totalItems,
            totalPages,
            goToPage,
            setPageSize,
            loadReport,
            retryReport,
            printAll,
            printAllLoading,
            printAllError,
            cancelPrintAll,
            getStatusBadgeClass,
            getStatusLabel,
            openBorrower
        };
    },

    template: `
        <div>
            <report-header
                :title="t('reports.holds.title')"
                :question="t('reports.home.questions.holds')"
                :print-all-count="loading || error ? null : totalItems"
                :print-all-loading="printAllLoading"
                @print-all="printAll"
                @cancel-print-all="cancelPrintAll"
            />
            <div v-if="printAllError" class="alert alert-danger" role="alert">{{ t('reports.printError') }}
                <button class="btn btn-link btn-sm p-0 ms-1" type="button" @click="printAll">{{ t('common.retry') }}</button>
            </div>

            <report-filters
                show-class
                v-model:class-filter="classFilter"
                @filter-change="() => loadReport(true)"
            />

            <div v-if="error" class="alert alert-danger" role="alert">
                {{ t('reports.loadError') }}
                <button class="btn btn-link btn-sm p-0 ms-1" type="button" :disabled="loading" @click="retryReport">{{ t('common.retry') }}</button>
            </div>
            <div v-if="loading" class="text-center py-5">
                <div class="spinner-border text-primary" role="status">
                    <span class="visually-hidden">{{ t('common.loading') }}</span>
                </div>
            </div>

            <div v-else-if="!error && totalItems === 0" class="alert alert-info">
                <i class="bi bi-info-circle me-2"></i>
                {{ t('reports.holds.noItems') }}
            </div>

            <div v-else class="card data-table-card">
                <div class="card-body p-0">
                    <div class="table-responsive">
                        <data-table
                            :columns="columns"
                            :rows="paginatedData"
                            row-key="hold_id"
                            :framed="false"
                            bare
                        >
                            <template #row="{ row: item }">
                                <td>
                                    <a href="#" @click.prevent="openBorrower(item.borrower_id)" class="link-entity fw-bold">
                                        {{ item.borrower_name }}
                                    </a>
                                </td>
                                <td>{{ item.class_name || '-' }}</td>
                                <record-cell
                                    :record-id="item.bibliographic_record_id"
                                    :title="item.title"
                                    :subtitle="item.subtitle"
                                    :collection="item.collection"
                                    :series-number="item.series_number"
                                    :authors="item.authors"
                                />
                                <td>
                                    <span class="badge" :class="getStatusBadgeClass(item.status)">
                                        {{ getStatusLabel(item.status) }}
                                    </span>
                                </td>
                                <td class="text-center">
                                    <span v-if="item.status === 'waiting'" class="badge bg-light text-dark">
                                        #{{ item.queue_position }}
                                    </span>
                                    <span v-else>-</span>
                                </td>
                                <td>
                                    <span v-if="item.expiration_date">
                                        {{ d(new Date(item.expiration_date), 'short') }}
                                        <small v-if="item.days_until_expiration !== undefined" class="ms-1"
                                            :class="item.days_until_expiration < 0 ? 'text-danger' : 'text-muted'">
                                            ({{ item.days_until_expiration < 0 ? 'expiré' : item.days_until_expiration + 'j' }})
                                        </small>
                                    </span>
                                    <span v-else>-</span>
                                </td>
                            </template>
                        </data-table>
                    </div>
                </div>
            </div>

            <pagination
                v-if="!loading && totalItems > 0"
                :current-page="currentPage"
                :page-size="pageSize"
                :total-items="totalItems"
                :total-pages="totalPages"
                @page-change="goToPage"
                @page-size-change="setPageSize"
                class="mt-3"
            />
        </div>
    `
});
