/**
 * Active Loans Report Component
 * Shows all currently checked out items grouped by class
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
    name: 'ActiveLoansReport',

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
            loading, error, classFilter, paginatedData, currentPage, pageSize, totalItems, totalPages,
            printAllLoading, printAllError, loadReport, retryReport, printAllReport,
            cancelPrintAll, goToPage, setPageSize
        } = useReport('active-loans', { syncUrl: true });
        const { openBorrower } = useGlobalModal();

        // Define table columns
        const columns = computed(() => [
            { key: 'borrower_name', label: t('reports.activeLoans.borrower') },
            { key: 'title', label: t('reports.activeLoans.title_book') },
            { key: 'checkout_date', label: t('reports.activeLoans.checkoutDate') },
            { key: 'due_date', label: t('reports.activeLoans.dueDate') },
            { key: 'days_until_due', label: t('reports.activeLoans.daysUntilDue') }
        ]);

        // Group items by class
        const groupedData = computed(() => {
            const groups = {};
            paginatedData.value.forEach(item => {
                const className = item.class_name || t('reports.activeLoans.noClass');
                if (!groups[className]) groups[className] = [];
                groups[className].push(item);
            });
            return groups;
        });

        // Get badge class for days until due
        const getDaysUntilDueBadge = (daysUntilDue, isOverdue) => {
            if (isOverdue) return 'bg-danger';
            if (daysUntilDue <= 3) return 'bg-warning text-dark';
            return 'bg-success';
        };
        const printAll = () => printAllReport({
            title: t('reports.activeLoans.title'),
            headers: columns.value.map(column => column.label),
            metadata: [
                [t('reports.class'), classFilter.value || t('reports.allClasses')],
            ],
            warningText: t('reports.printLargeWarning', { count: totalItems.value }),
            groupLabel: item => item.class_name || t('reports.activeLoans.noClass'),
            rowValues: item => [
                item.borrower_name,
                `${item.title}${item.item_id ? ` (${item.item_id})` : ''}`,
                item.checkout_date,
                item.due_date,
                item.is_overdue
                    ? `${item.days_until_due} ${t('reports.activeLoans.daysLate')}`
                    : `${item.days_until_due} ${t('reports.activeLoans.daysRemaining')}`,
            ],
        });

        loadReport(false);

        return {
            t,
            d,
            columns,
            loading,
            error,
            classFilter,
            groupedData,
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
            getDaysUntilDueBadge,
            openBorrower
        };
    },

    template: `
        <div>
            <report-header
                :title="t('reports.activeLoans.title')"
                :question="t('reports.home.questions.activeLoans')"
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

            <div v-else-if="!error && Object.keys(groupedData).length === 0" class="alert alert-info">
                <i class="bi bi-info-circle me-2"></i>
                {{ t('reports.activeLoans.noItems') }}
            </div>

            <div v-else>
                <div v-for="(items, className) in groupedData" :key="className" class="card data-table-card mb-3">
                    <div class="card-header bg-light">
                        <h5 class="mb-0">
                            {{ className }}
                            <span class="badge bg-primary ms-2">{{ items.length }} {{ t('reports.summary.classPageRows') }}</span>
                        </h5>
                    </div>
                    <div class="card-body p-0">
                        <div class="table-responsive">
                            <data-table
                                :columns="columns"
                                :rows="items"
                                row-key="circulation_id"
                                :framed="false"
                                bare
                            >
                                <template #row="{ row: item }">
                                    <td>
                                        <a href="#" @click.prevent="openBorrower(item.borrower_id)" class="link-entity fw-bold">
                                            {{ item.borrower_name }}
                                        </a>
                                    </td>
                                    <record-cell
                                        :record-id="item.bibliographic_record_id"
                                        :title="item.title"
                                        :subtitle="item.subtitle"
                                        :collection="item.collection"
                                        :series-number="item.series_number"
                                        :authors="item.authors"
                                        :item-id="item.item_id"
                                        :shelf-location="item.shelf_location"
                                        :call-number="item.call_number"
                                    />
                                    <td>{{ d(new Date(item.checkout_date), 'short') }}</td>
                                    <td>{{ d(new Date(item.due_date), 'short') }}</td>
                                    <td>
                                        <span class="badge" :class="getDaysUntilDueBadge(item.days_until_due, item.is_overdue)">
                                            <span v-if="item.is_overdue">
                                                {{ Math.abs(item.days_until_due) }} {{ t('reports.activeLoans.daysLate') }}
                                            </span>
                                            <span v-else>
                                                {{ item.days_until_due }} {{ t('reports.activeLoans.daysRemaining') }}
                                            </span>
                                        </span>
                                    </td>
                                </template>
                            </data-table>
                        </div>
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
