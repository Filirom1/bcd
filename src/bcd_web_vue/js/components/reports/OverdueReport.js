/**
 * Overdue Report Component
 * Shows overdue items grouped by class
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
    name: 'OverdueReport',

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
        } = useReport('overdue', { syncUrl: true });
        const { openBorrower } = useGlobalModal();

        // Define table columns
        const columns = computed(() => [
            { key: 'borrower_name', label: t('reports.overdue.borrower') },
            { key: 'title', label: t('reports.overdue.item') },
            { key: 'due_date', label: t('reports.overdue.dueDate') },
            { key: 'days_overdue', label: t('reports.overdue.daysOverdue') }
        ]);

        // Group items by class
        const groupedData = computed(() => {
            const groups = {};
            paginatedData.value.forEach(item => {
                const className = item.borrower_class || item.class_name || t('reports.overdue.noClass');
                if (!groups[className]) groups[className] = [];
                groups[className].push(item);
            });
            return groups;
        });

        const printNotices = () => window.open('/#/reports/overdue/notices', '_blank');
        const printAll = () => printAllReport({
            title: t('reports.overdue.title'),
            headers: columns.value.map(column => column.label),
            metadata: [
                [t('reports.class'), classFilter.value || t('reports.allClasses')],
            ],
            warningText: t('reports.printLargeWarning', { count: totalItems.value }),
            groupLabel: item => item.borrower_class || item.class_name || t('reports.overdue.noClass'),
            rowValues: item => [
                item.borrower_name,
                `${item.title}${item.item_id ? ` (${item.item_id})` : ''}`,
                item.due_date,
                item.days_overdue,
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
            printNotices,
            printAll,
            printAllLoading,
            printAllError,
            cancelPrintAll,
            openBorrower
        };
    },

    template: `
        <div>
            <report-header
                :title="t('reports.overdue.title')"
                :question="t('reports.home.questions.overdue')"
                :show-notices="true"
                :print-all-count="loading || error ? null : totalItems"
                :print-all-loading="printAllLoading"
                @print-notices="printNotices"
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
                {{ t('reports.overdue.noItems') }}
            </div>

            <div v-else>
                <div v-for="(items, className) in groupedData" :key="className" class="card data-table-card mb-3">
                    <div class="card-header bg-light">
                        <h5 class="mb-0">
                            {{ className }}
                            <span class="badge bg-danger ms-2">{{ items.length }} {{ t('reports.summary.classPageRows') }}</span>
                        </h5>
                    </div>
                    <div class="card-body p-0">
                        <div class="table-responsive">
                            <data-table
                                :columns="columns"
                                :rows="items"
                                row-key="item_id"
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
                                        :record-id="item.record_id"
                                        :title="item.title"
                                        :subtitle="item.subtitle"
                                        :collection="item.collection"
                                        :series-number="item.series_number"
                                        :item-id="item.item_id"
                                        :shelf-location="item.shelf_location"
                                        :call-number="item.call_number"
                                    />
                                    <td>{{ d(new Date(item.due_date), 'short') }}</td>
                                    <td>
                                        <span class="badge bg-danger">
                                            {{ item.days_overdue }} {{ t('reports.overdue.days') }}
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
