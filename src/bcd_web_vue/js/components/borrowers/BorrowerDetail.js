/**
 * Borrower Detail Modal Component
 *
 * Full borrower information modal with current loans, history, holds, and actions.
 * Unifies view and edit layouts in a single modal to minimize code duplication.
 */

import BorrowerActions from './BorrowerActions.js';
import Pagination from '../ui/Pagination.js';
import DataTable from '../ui/DataTable.js';
import HoldsTable from '../circulation/HoldsTable.js';
import BorrowerDeleteDialog from './BorrowerDeleteDialog.js';
import BorrowerFields from './BorrowerFields.js';
import { useBlockReasonTranslation } from '../../composables/useBlockReasonTranslation.js';
import { formatCivilDate } from '../../utils/date.js';
import { formatAuthors } from '../../utils/domain.js';
import { apiClient } from '../../api/client.js';
import { getLocalizedErrorMessage } from '../../models/error.js';
import { useErrorHandler } from '../../composables/useErrorHandler.js';
import {
    constraintUnavailableMessage,
    reportConstraintErrors,
    useRequestConstraints
} from '../../composables/useRequestConstraints.js';
import { useNotification } from '../../composables/useNotification.js';
import { useHoldReadyModal } from '../../composables/useHoldReadyModal.js';
import { showBookActionFeedback } from '../../composables/useBookActionFeedback.js';
import { normalizeCollection } from '../../models/pagination.js';
import { events } from '../../utils/events.js';

const { useRouter } = VueRouter;

export default {
    name: 'BorrowerDetail',

    components: {
        BorrowerActions,
        Pagination,
        DataTable,
        HoldsTable,
        BorrowerDeleteDialog,
        BorrowerFields
    },

    props: {
        borrowerId: {
            type: String,
            required: true
        },
        borrower: {
            type: Object,
            default: null
        },
        show: {
            type: Boolean,
            default: false
        },
        initialMode: {
            type: String,
            default: 'view'
        }
    },

    template: `
        <teleport to="body">
            <div
                v-if="show"
                class="modal fade show d-block"
                :data-testid="isEditMode ? 'borrower-edit-modal' : 'borrower-detail-modal'"
                tabindex="-1"
                @click.self="close"
            >
                <div class="modal-dialog modal-lg modal-dialog-scrollable">
                    <div class="modal-content">
                        <!-- Modal Header -->
                        <div class="modal-header">
                            <h5 class="modal-title" data-testid="modal-title">
                                <i class="bi bi-person-circle"></i>
                                {{ isEditMode ? t('admin.borrower.edit.title') : (borrower?.full_name || t('borrowers.loading')) }}
                            </h5>
                            <button
                                type="button"
                                class="btn-close"
                                data-testid="modal-close-button"
                                @click="close"
                            ></button>
                        </div>

                        <!-- Modal Body -->
                        <div class="modal-body" style="max-height: 70vh; overflow-y: auto;">
                            <!-- Loading State -->
                            <div v-if="loading" class="text-center py-5">
                                <div class="spinner-border text-primary" role="status">
                                    <span class="visually-hidden">{{ t('common.loading') }}</span>
                                </div>
                            </div>

                            <!-- Error State -->
                            <div v-else-if="error" class="alert alert-danger">
                                <i class="bi bi-exclamation-triangle"></i>
                                {{ error }}
                            </div>

                            <!-- Borrower Data -->
                            <div v-else-if="borrower">
                                <!-- VIEW MODE -->
                                <div v-if="!isEditMode">
                                    <!-- Borrower Information Section -->
                                    <div class="row mb-4">
                                        <div class="col-md-6">
                                            <h6 class="text-muted">{{ t('borrowers.information') }}</h6>
                                            <dl class="row">
                                                <dt class="col-sm-5">{{ t('borrower.id') }}</dt>
                                                <dd class="col-sm-7"><code>{{ borrower.borrower_id }}</code></dd>

                                                <dt class="col-sm-5">{{ t('borrower.external_id') }}</dt>
                                                <dd class="col-sm-7"><code v-if="borrower.external_id">{{ borrower.external_id }}</code><span v-else class="text-muted">—</span></dd>

                                                <dt class="col-sm-5">{{ t('borrower.role') }}</dt>
                                                <dd class="col-sm-7">
                                                    <span class="badge bg-secondary">
                                                        {{ t('borrower.role_' + borrower.role) }}
                                                    </span>
                                                </dd>

                                                <dt class="col-sm-5">{{ t('borrower.class') }}</dt>
                                                <dd class="col-sm-7">
                                                    <span v-if="borrower.class_name">{{ borrower.class_name }}</span>
                                                    <span v-else class="text-muted">—</span>
                                                </dd>

                                                <dt v-if="borrower.email" class="col-sm-5">{{ t('borrower.email') }}</dt>
                                                <dd v-if="borrower.email" class="col-sm-7">
                                                    <a :href="'mailto:' + borrower.email">
                                                        <i class="bi bi-envelope"></i> {{ borrower.email }}
                                                    </a>
                                                </dd>

                                                <dt v-if="borrower.phone" class="col-sm-5">{{ t('borrower.phone') }}</dt>
                                                <dd v-if="borrower.phone" class="col-sm-7">
                                                    <i class="bi bi-telephone"></i> {{ borrower.phone }}
                                                </dd>
                                            </dl>
                                        </div>

                                        <div class="col-md-6">
                                            <h6 class="text-muted">{{ t('borrowers.circulation_status') }}</h6>
                                            <dl class="row">
                                                <dt class="col-sm-6">{{ t('borrower.current_loans') }}</dt>
                                                <dd class="col-sm-6">
                                                    <span
                                                        class="badge"
                                                        :class="getLoanBadgeClass(borrower)"
                                                    >
                                                        {{ borrower.current_loans_count }}/{{ borrower.loan_limit }}
                                                    </span>
                                                </dd>

                                                <dt class="col-sm-6">{{ t('borrower.overdue') }}</dt>
                                                <dd class="col-sm-6">
                                                    <span
                                                        v-if="borrower.overdue_count > 0"
                                                        class="badge bg-danger"
                                                    >
                                                        <i class="bi bi-exclamation-triangle"></i>
                                                        {{ borrower.overdue_count }}
                                                    </span>
                                                    <span v-else class="badge bg-success">
                                                        <i class="bi bi-check-circle"></i> 0
                                                    </span>
                                                </dd>

                                                <dt class="col-sm-6">{{ t('borrower.total_checkouts') }}</dt>
                                                <dd class="col-sm-6">{{ borrower.total_checkouts }}</dd>

                                                <dt class="col-sm-6">{{ t('borrower.status') }}</dt>
                                                <dd class="col-sm-6">
                                                    <div v-if="!borrower.active">
                                                        <span class="badge bg-danger">
                                                            <i class="bi bi-x-circle"></i>
                                                            {{ t('borrowers.blocked') }}
                                                        </span>
                                                        <br v-if="borrower.blocked_reason">
                                                        <small v-if="borrower.blocked_reason" class="text-muted">
                                                            {{ translateBlockReason(borrower.blocked_reason) }}
                                                        </small>
                                                    </div>
                                                    <span v-else class="badge bg-success">
                                                        <i class="bi bi-check-circle"></i>
                                                        {{ t('borrowers.active') }}
                                                    </span>
                                                </dd>
                                            </dl>
                                        </div>
                                    </div>

                                    <!-- Warning Alerts (always visible) -->
                                    <div v-if="borrower.overdue_count > 0" class="alert alert-danger mb-3">
                                        <i class="bi bi-exclamation-triangle"></i>
                                        <strong>{{ t('circulation.overdue_warning') }}</strong>:
                                        {{ t('borrower.has_overdue_items') }}
                                    </div>
                                    <div
                                        v-if="borrower.current_loans_count >= borrower.loan_limit"
                                        class="alert alert-warning mb-3"
                                    >
                                        <i class="bi bi-x-circle"></i>
                                        <strong>{{ t('circulation.loan_limit_reached') }}</strong>:
                                        {{ t('borrower.cannot_checkout') }}
                                    </div>

                                    <!-- Tabs -->
                                    <ul class="nav nav-tabs mb-3">
                                        <li class="nav-item">
                                            <a class="nav-link" :class="{ active: activeTab === 'loans' }"
                                               @click.prevent="activeTab = 'loans'" href="#">
                                                <i class="bi bi-book"></i>
                                                {{ t('borrower.current_loans') }}
                                                <span v-if="currentLoans.length > 0" class="badge bg-primary ms-1">{{ currentLoans.length }}</span>
                                            </a>
                                        </li>
                                        <li class="nav-item">
                                            <a class="nav-link" :class="{ active: activeTab === 'holds' }"
                                               @click.prevent="activeTab = 'holds'" href="#">
                                                <i class="bi bi-bookmark-fill"></i>
                                                {{ t('holds.title') }}
                                                <span v-if="holds.length > 0" class="badge bg-secondary ms-1">{{ holds.length }}</span>
                                            </a>
                                        </li>
                                        <li class="nav-item">
                                            <a class="nav-link" :class="{ active: activeTab === 'history' }"
                                               @click.prevent="activeTab = 'history'" href="#">
                                                <i class="bi bi-clock-history"></i>
                                                {{ t('borrower.circulation_history') }}
                                            </a>
                                        </li>
                                    </ul>

                                    <!-- Loans Tab -->
                                    <div v-if="activeTab === 'loans'">
                                        <div v-if="!currentLoans.length" class="text-muted small">
                                            {{ t('circulation.no_current_loans') }}
                                        </div>
                                        <div v-else class="table-responsive">
                                            <data-table
                                                :columns="[
                                                    { key: 'title', label: t('catalog.title') },
                                                    { key: 'due_date', label: t('circulation.due_date') },
                                                    { key: 'renewal_count', label: t('circulation.renewals') },
                                                    { key: 'return', label: t('circulation.return'), headerClass: 'text-end' },
                                                ]"
                                                :rows="currentLoans"
                                                row-key="item_id"
                                                :row-class="loan => loan.is_overdue ? 'table-danger' : ''"
                                                table-class="table-sm"
                                                bare
                                            >
                                                <template #row="{ row: loan }">
                                                    <td>
                                                        <a
                                                            href="#"
                                                            @click.prevent="viewItem(loan.bibliographic_record_id)"
                                                            class="link-entity fw-bold"
                                                        >{{ loan.title }}</a>
                                                        <br><small class="text-muted"><code>{{ loan.item_id }}</code></small>
                                                    </td>
                                                    <td>
                                                        {{ loan.due_date }}
                                                        <span v-if="loan.is_overdue" class="badge bg-danger ms-1">
                                                            {{ t('borrower.overdue') }}
                                                        </span>
                                                    </td>
                                                    <td><span class="badge bg-secondary">{{ loan.renewal_count }}</span></td>
                                                    <td class="text-end">
                                                        <button
                                                            type="button"
                                                            class="btn btn-sm btn-outline-primary"
                                                            :data-testid="'quick-return-' + loan.item_id"
                                                            :aria-label="t('circulation.return') + ' ' + loan.title"
                                                            :title="t('circulation.return')"
                                                            :disabled="returningItemId !== null"
                                                            @click="quickReturn(loan)"
                                                        >
                                                            <span v-if="returningItemId === loan.item_id" class="spinner-border spinner-border-sm" role="status"></span>
                                                            <i v-else class="bi bi-arrow-return-left"></i>
                                                        </button>
                                                    </td>
                                                </template>
                                            </data-table>
                                        </div>
                                    </div>

                                    <!-- Holds Tab -->
                                    <div v-if="activeTab === 'holds'">
                                        <!-- Search to reserve -->
                                        <input
                                            type="text"
                                            class="form-control mb-2"
                                            :placeholder="t('holds.search_to_reserve_placeholder')"
                                            v-model="holdSearch"
                                            @input="searchBooksForHold"
                                        >
                                        <div v-if="holdFormMessage" :class="['alert', 'alert-' + holdFormMessage.type, 'py-1', 'mb-2', 'small']">
                                            {{ holdFormMessage.text }}
                                        </div>
                                        <div v-if="holdResults.length > 0" class="list-group list-group-flush mb-2" style="max-height:200px;overflow-y:auto">
                                            <button
                                                type="button"
                                                v-for="rec in holdResults"
                                                :key="rec.id"
                                                class="list-group-item list-group-item-action d-flex justify-content-between align-items-center py-1 px-2 text-start"
                                                @click="createHold(rec.id)"
                                            >
                                                <div>
                                                    <div class="fw-bold small">{{ rec.title }}</div>
                                                    <small class="text-muted">{{ formatAuthors(rec.authors) }}</small>
                                                </div>
                                            </button>
                                        </div>
                                        <div v-else-if="holdSearch && !holdSearchLoading" class="text-muted small mb-2">{{ t('holds.search_no_results') }}</div>

                                        <!-- Active holds list -->
                                        <div v-if="holdsLoadError" class="alert alert-danger py-1 mb-2 small">
                                            {{ holdsLoadError }}
                                        </div>
                                        <holds-table
                                            v-else
                                            :holds="holds"
                                            mode="borrower"
                                            @view="viewItem"
                                            @cancel="cancelHold"
                                            @checkout="checkoutHold"
                                        />
                                        <div v-if="holdsAvailabilityError" class="alert alert-warning py-1 mb-2 small" data-testid="hold-availability-error">
                                            {{ holdsAvailabilityError }}
                                        </div>
                                    </div>

                                    <!-- History Tab -->
                                    <div v-if="activeTab === 'history'">
                                        <!-- Date filter row -->
                                        <div class="d-flex align-items-center gap-2 mb-3 flex-wrap">
                                            <label class="form-label mb-0 small text-muted">{{ t('circulation.date_from') }}</label>
                                            <input type="date" class="form-control form-control-sm w-auto" v-model="historyDateFrom" />
                                            <label class="form-label mb-0 small text-muted">{{ t('circulation.date_to') }}</label>
                                            <input type="date" class="form-control form-control-sm w-auto" v-model="historyDateTo" />
                                            <button class="btn btn-sm btn-primary" @click="applyHistoryFilter">{{ t('circulation.apply_date_filter') }}</button>
                                            <button class="btn btn-sm btn-outline-secondary" @click="clearHistoryFilter">{{ t('circulation.clear_date_filter') }}</button>
                                        </div>

                                        <!-- Loading -->
                                        <div v-if="historyLoading" class="text-center py-3">
                                            <div class="spinner-border spinner-border-sm text-primary" role="status"></div>
                                        </div>

                                        <!-- No results -->
                                        <div v-else-if="historyError" class="alert alert-danger py-1 small">
                                            {{ historyError }}
                                        </div>
                                        <div v-else-if="historyItems.length === 0" class="text-muted small">
                                            <span v-if="historyDateFrom || historyDateTo">{{ t('circulation.no_history_for_period') }}</span>
                                            <span v-else>{{ t('circulation.no_history') }}</span>
                                        </div>

                                        <!-- History table -->
                                        <div v-else class="table-responsive">
                                            <data-table
                                                :columns="[
                                                    { key: 'title', label: t('catalog.title') },
                                                    { key: 'checkout_date', label: t('circulation.checkout_date') },
                                                    { key: 'return_date', label: t('circulation.return_date') },
                                                    { key: 'status', label: t('catalog.status') },
                                                ]"
                                                :rows="historyItems"
                                                :row-key="item => item.item_id + item.checkout_date"
                                                table-class="table-sm"
                                                bare
                                            >
                                                <template #row="{ row: item }">
                                                    <td>
                                                        <a
                                                            href="#"
                                                            @click.prevent="viewItem(item.bibliographic_record_id)"
                                                            class="link-entity fw-bold"
                                                        >{{ item.title }}</a>
                                                        <br><small class="text-muted"><code>{{ item.item_id }}</code></small>
                                                    </td>
                                                    <td>{{ formatDate(item.checkout_date) }}</td>
                                                    <td>{{ formatDate(item.return_date) }}</td>
                                                    <td>
                                                        <span v-if="item.was_overdue" class="badge bg-warning text-dark">
                                                            <i class="bi bi-exclamation-circle"></i>
                                                            {{ t('circulation.history_returned_late') }}
                                                        </span>
                                                        <span v-else class="badge bg-success">
                                                            <i class="bi bi-check"></i>
                                                            {{ t('circulation.history_returned_on_time') }}
                                                        </span>
                                                    </td>
                                                </template>
                                            </data-table>
                                        </div>

                                        <!-- Pagination -->
                                        <pagination
                                            v-if="historyPagination"
                                            :current-page="historyPagination.page"
                                            :total-pages="historyPagination.total_pages"
                                            :page-size="historyPageSize"
                                            :total-items="historyPagination.total_items"
                                            @page-change="onHistoryPageChange"
                                            @page-size-change="onHistoryPageSizeChange"
                                        ></pagination>
                                    </div>

                                    <!-- Notes (always visible) -->
                                    <div v-if="borrower.notes" class="alert alert-info mt-3 mb-0">
                                        <h6 class="alert-heading">
                                            <i class="bi bi-sticky"></i>
                                            {{ t('borrower.notes') }}
                                        </h6>
                                        <p class="mb-0">{{ borrower.notes }}</p>
                                    </div>
                                </div>

                                <!-- EDIT MODE -->
                                <div v-else>
                                    <!-- General Error -->
                                    <div v-if="errors.general" class="alert alert-danger" data-testid="general-error">
                                      <i class="bi bi-exclamation-triangle-fill me-2"></i>
                                      {{ errors.general }}
                                    </div>
                                    <div v-if="classLoadError" class="alert alert-danger py-1 small">
                                        {{ classLoadError }}
                                    </div>

                                    <form @submit.prevent="handleSubmit">
                                      <borrower-fields
                                        v-model="formData"
                                        :errors="errors"
                                        :field-max-length="fieldMaxLength"
                                        :classes="classes"
                                        :is-loading-classes="isLoadingClasses"
                                      />
                                    </form>
                                </div>
                            </div>
                        </div>

                        <!-- Modal Footer with Actions -->
                        <div v-if="borrower" class="modal-footer">
                            <!-- VIEW MODE FOOTER -->
                            <div v-if="!isEditMode" class="d-flex justify-content-end w-100 gap-2 align-items-center">
                                <borrower-actions
                                    :borrower="borrower"
                                    @action-completed="handleActionCompleted"
                                    class="me-auto"
                                ></borrower-actions>

                                <button
                                    type="button"
                                    class="btn btn-success"
                                    data-testid="button-checkout"
                                    @click="checkoutForBorrower"
                                    :disabled="!borrower.active"
                                >
                                    <i class="bi bi-box-arrow-right me-1"></i>
                                    {{ t('circulation.checkout') }}
                                </button>

                                <button
                                    type="button"
                                    class="btn btn-secondary"
                                    @click="close"
                                >
                                    {{ t('common.close') }}
                                </button>

                                <button
                                    type="button"
                                    class="btn btn-primary"
                                    @click="isEditMode = true"
                                >
                                    <i class="bi bi-pencil me-1"></i>
                                    {{ t('common.edit') }}
                                </button>
                            </div>

                            <!-- EDIT MODE FOOTER -->
                            <div v-else class="d-flex justify-content-between w-100">
                                <button
                                  type="button"
                                  class="btn btn-danger"
                                  data-testid="button-delete"
                                  @click="handleDeleteClick"
                                  :disabled="isSubmitting"
                                >
                                  <i class="bi bi-trash me-1"></i>
                                  {{ t('common.delete') }}
                                </button>
                                <div>
                                    <button
                                      type="button"
                                      class="btn btn-secondary me-2"
                                      data-testid="button-cancel"
                                      @click="handleCancelEdit"
                                      :disabled="isSubmitting"
                                    >
                                      {{ t('common.cancel') }}
                                    </button>
                                    <button
                                      type="button"
                                      class="btn btn-primary"
                                      data-testid="button-save"
                                      @click="handleSubmit"
                                      :disabled="isSubmitting"
                                    >
                                      <span v-if="isSubmitting" class="spinner-border spinner-border-sm me-2" data-testid="saving-spinner"></span>
                                      {{ isSubmitting ? t('common.saving') : t('common.save') }}
                                    </button>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
            <div v-if="show" class="modal-backdrop fade show"></div>
        </teleport>

        <!-- Delete Confirmation Dialog -->
        <borrower-delete-dialog
          v-if="borrower && showDeleteDialog"
          :show="showDeleteDialog"
          :borrower-data="borrower"
          @close="showDeleteDialog = false"
          @confirm="handleDeleteConfirm"
        />
    `,

    emits: ['close', 'update:show', 'saved', 'deleted', 'updated', 'view-item'],

    setup(props, { emit }) {
        const { t, locale } = VueI18n.useI18n();
        const router = useRouter();
        const { handleError, handleValidationError } = useErrorHandler(t);
        const requestConstraints = useRequestConstraints(
            'PATCH',
            () => `/borrowers/${borrower.value?.borrower_id || props.borrowerId}`
        );
        const { success, error: showError } = useNotification();
        const { showHoldReady } = useHoldReadyModal();
        const formatDate = (value) => formatCivilDate(value, locale.value);
        const { translateBlockReason } = useBlockReasonTranslation();
        const borrower = Vue.ref(null);
        const currentLoans = Vue.ref([]);
        const returningItemId = Vue.ref(null);
        const loading = Vue.ref(false);
        const error = Vue.ref('');

        // Edit mode state
        const isEditMode = Vue.ref(props.initialMode === 'edit');

        // Form state
        const formData = Vue.ref({
            borrower_id: '',
            external_id: '',
            first_name: '',
            last_name: '',
            role: 'student',
            class_id: null,
            email: '',
            phone: '',
            notes: ''
        });

        const errors = Vue.ref({});
        const isSubmitting = Vue.ref(false);
        const classes = Vue.ref([]);
        const isLoadingClasses = Vue.ref(false);
        const classLoadError = Vue.ref('');
        const showDeleteDialog = Vue.ref(false);

        // Holds state
        const activeTab = Vue.ref('loans');

        // History tab state
        const historyItems = Vue.ref([]);
        const historyPagination = Vue.ref(null);
        const historyPage = Vue.ref(1);
        const historyPageSize = Vue.ref(10);
        const historyLoading = Vue.ref(false);
        const historyError = Vue.ref('');
        const historyDateFrom = Vue.ref('');
        const historyDateTo = Vue.ref('');
        const historyLoaded = Vue.ref(false);

        // Holds state
        const holds = Vue.ref([]);
        const holdSearch = Vue.ref('');
        const holdResults = Vue.ref([]);
        const holdSearchLoading = Vue.ref(false);
        const holdFormMessage = Vue.ref(null); // { type: 'success'|'error', text: '' }
        const holdsLoadError = Vue.ref('');
        const holdsAvailabilityError = Vue.ref('');

        // Initialize form fields
        const initForm = (b) => {
            if (!b) return;
            formData.value = {
                borrower_id: b.borrower_id || '',
                external_id: b.external_id || '',
                first_name: b.first_name || '',
                last_name: b.last_name || '',
                role: b.role || 'student',
                class_id: b.class_id || null,
                email: b.email || '',
                phone: b.phone || '',
                notes: b.notes || ''
            };
            errors.value = {};
        };

        // Get badge class for loan count
        const getLoanBadgeClass = (borrower) => {
            const count = borrower.current_loans_count || 0;
            const limit = borrower.loan_limit || 0;
            const warningLimit = borrower.loan_limit_warning || 0;
            if (count >= limit) {
                return 'bg-danger';
            }
            if (warningLimit && count >= warningLimit) {
                return 'bg-warning text-dark';
            }
            return 'bg-secondary';
        };

        // Return one of the borrower's current loans without leaving the detail.
        const quickReturn = async (loan) => {
            if (!loan?.item_id || returningItemId.value !== null) return;
            returningItemId.value = loan.item_id;
            try {
                const result = await apiClient.post('/circulation/return', {
                    item_ids: [loan.item_id],
                    returned_by: 'web-ui'
                });
                const returned = result.items?.[0];
                if (returned) {
                    showBookActionFeedback(returned, 'return');
                } else {
                    const titleDisplay = loan.title || loan.item_id;
                    success(`✓ ${titleDisplay} — ${t('circulation.ranger')} : -`);
                }

                if (returned?.hold_ready) {
                    showHoldReady(returned.hold_ready, returned);
                }

                await loadBorrowerData(borrower.value?.borrower_id);
                events.emit('borrowers:refresh');
                events.emit('catalog:refresh');
                events.emit('circulation:roster-refresh');
                events.emit('circulation:borrower-refresh');
            } catch (err) {
                handleError(err);
            } finally {
                returningItemId.value = null;
            }
        };

        const loadBorrowerHolds = async (borrowerId) => {
            const holdsData = await apiClient.get(`/holds/borrower/${borrowerId}`);
            const borrowerHolds = normalizeCollection(holdsData).items;
            const availabilityChecks = await Promise.all(borrowerHolds.map(async hold => {
                try {
                    const itemsData = await apiClient.get(
                        `/catalog/bibliographic/${hold.bibliographic_record_id}/items`,
                        undefined,
                        { skipGlobalLoading: true }
                    );
                    const items = normalizeCollection(itemsData).items;
                    return {
                        hold,
                        available: items.some(item => item.status === 'available' && item.loanable !== false)
                    };
                } catch (error) {
                    return {
                        hold,
                        available: false,
                        error: getLocalizedErrorMessage(error, t, 'errors.generic')
                    };
                }
            }));

            holds.value = availabilityChecks.map(({ hold, available }) => ({
                ...hold,
                available_for_checkout: available
            }));
            holdsAvailabilityError.value = availabilityChecks.find(check => check.error)?.error || '';
        };

        // Load borrower data
        const loadBorrowerData = async (bId) => {
            const targetId = bId || props.borrowerId;
            if (!targetId) return;

            loading.value = true;
            error.value = '';
            holdsLoadError.value = '';
            holdsAvailabilityError.value = '';

            try {
                const data = await apiClient.get(`/borrowers/${targetId}`, { detail: true });

                borrower.value = data;
                initForm(data);
                currentLoans.value = data.current_loans || [];
                historyLoaded.value = false;

                // Load active holds for this borrower
                try {
                    await loadBorrowerHolds(data.id);
                    holdsLoadError.value = '';
                } catch (err) {
                    holds.value = [];
                    holdsLoadError.value = getLocalizedErrorMessage(err, t, 'errors.generic');
                }

            } catch (err) {
                error.value = getLocalizedErrorMessage(err, t, 'errors.generic');
                console.error('Error loading borrower:', err);
            } finally {
                loading.value = false;
            }
        };

        // Load available classes from API
        const loadClasses = async () => {
            isLoadingClasses.value = true;
            classLoadError.value = '';
            try {
                const response = await apiClient.get('/classes', { limit: 500 });
                classes.value = Array.isArray(response)
                    ? response
                    : (Array.isArray(response?.items) ? response.items : []);
            } catch (error) {
                console.error('Error loading classes:', error);
                classes.value = [];
                classLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
            } finally {
                isLoadingClasses.value = false;
            }
        };

        // Handle action completed (block, unblock, renew)
        const handleActionCompleted = (action) => {
            loadBorrowerData();
            events.emit('borrowers:refresh');
            emit('updated', action);
        };

        // Search books to reserve
        const searchBooksForHold = async () => {
            const q = holdSearch.value.trim();
            if (!q) { holdResults.value = []; holdFormMessage.value = null; return; }
            holdSearchLoading.value = true;
            holdFormMessage.value = null;
            try {
                const data = await apiClient.post(
                    '/catalog/bibliographic/search',
                    { cql: q, limit: 6 },
                    {},
                    { skipGlobalLoading: true }
                );
                const normalized = normalizeCollection(data);
                holdResults.value = normalized.items;
            } catch (error) {
                holdResults.value = [];
                holdFormMessage.value = {
                    type: 'danger',
                    text: getLocalizedErrorMessage(error, t, 'errors.generic')
                };
            } finally {
                holdSearchLoading.value = false;
            }
        };

        // Create a hold for this borrower on a bibliographic record
        const createHold = async (biblioId) => {
            holdFormMessage.value = null;
            try {
                await apiClient.post('/holds', {
                    borrower_id: borrower.value.id,
                    bibliographic_record_id: biblioId,
                    created_by: 'web-ui'
                });
                holdSearch.value = '';
                holdResults.value = [];
                holdFormMessage.value = null;
                // Reload holds
                try {
                    await loadBorrowerHolds(borrower.value.id);
                    holdsLoadError.value = '';
                } catch (error) {
                    holdsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
                }
            } catch (err) {
                holdFormMessage.value = {
                    type: 'danger',
                    text: getLocalizedErrorMessage(err, t, 'errors.generic', {
                        borrower_blocked: 'holds.error_blocked'
                    })
                };
            }
        };

        // Cancel a hold
        const cancelHold = async (holdId) => {
            holdFormMessage.value = null;
            const cancelledHold = holds.value.find(hold => hold.id === holdId);
            try {
                await apiClient.delete(`/holds/${holdId}`);
                holds.value = holds.value.filter(hold => hold.id !== holdId);
            } catch (error) {
                holdFormMessage.value = {
                    type: 'error',
                    text: getLocalizedErrorMessage(error, t, 'errors.generic')
                };
                return;
            }

            const borrowerName = [borrower.value?.first_name, borrower.value?.last_name].filter(Boolean).join(' ');
            success(cancelledHold?.title && borrowerName
                ? t('holds.hold_cancelled_for', { title: cancelledHold.title, name: borrowerName })
                : t('holds.hold_cancelled'));

            try {
                await loadBorrowerHolds(borrower.value.id);
                holdsLoadError.value = '';
            } catch (error) {
                holdsLoadError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
            }
        };

        const checkoutHold = async (hold) => {
            try {
                const itemsData = await apiClient.get(`/catalog/bibliographic/${hold.bibliographic_record_id}/items`);
                const items = Array.isArray(itemsData) ? itemsData : (itemsData?.items || []);
                const availableItem = items.find(item => item.status === 'available' && item.loanable !== false);
                if (!availableItem) {
                    showError(t('holds.no_available_item'));
                    return;
                }

                const result = await apiClient.post('/circulation/checkout', {
                    borrower_id: borrower.value.borrower_id,
                    item_ids: [availableItem.item_id],
                    checked_out_by: 'web-ui'
                });
                const transaction = result?.transactions?.[0];
                if (transaction) {
                    showBookActionFeedback(transaction, 'checkout');
                } else {
                    success(`${hold.title} — ${t('circulation.checkout_success', { count: 1 })}`);
                }

                await loadBorrowerData(borrower.value.borrower_id);
                events.emit('borrowers:refresh');
                events.emit('catalog:refresh');
                events.emit('circulation:roster-refresh');
            } catch (error) {
                handleError(error);
            }
        };

        // Load history from dedicated endpoint
        const loadHistory = async () => {
            if (!borrower.value) return;
            historyLoading.value = true;
            historyError.value = '';
            try {
                const params = {
                    page: historyPage.value,
                    page_size: historyPageSize.value,
                };
                if (historyDateFrom.value) params.date_from = historyDateFrom.value;
                if (historyDateTo.value) params.date_to = historyDateTo.value;
                const data = await apiClient.get(`/circulation/borrower/${borrower.value.borrower_id}/history`, params);
                historyItems.value = data.history || [];
                historyPagination.value = data.pagination || null;
                historyLoaded.value = true;
            } catch (error) {
                historyItems.value = [];
                historyPagination.value = null;
                historyError.value = getLocalizedErrorMessage(error, t, 'errors.generic');
            } finally {
                historyLoading.value = false;
            }
        };

        const applyHistoryFilter = () => {
            historyPage.value = 1;
            loadHistory();
        };

        const clearHistoryFilter = () => {
            historyDateFrom.value = '';
            historyDateTo.value = '';
            historyPage.value = 1;
            loadHistory();
        };

        const onHistoryPageChange = (page) => {
            historyPage.value = page;
            loadHistory();
        };

        const onHistoryPageSizeChange = (size) => {
            historyPageSize.value = size;
            historyPage.value = 1;
            loadHistory();
        };

        const handleCancelEdit = () => {
            if (props.initialMode === 'edit') {
                close();
            } else {
                isEditMode.value = false;
                if (borrower.value) {
                    initForm(borrower.value);
                }
            }
        };

        const getRoleDisplayName = (role) => {
            const roleMap = {
                'student': t('borrower.role_student'),
                'teacher': t('borrower.role_teacher'),
                'staff': t('borrower.role_staff')
            };
            return roleMap[role] || role;
        };

        const handleDeleteClick = () => {
            showDeleteDialog.value = true;
        };

        const handleDeleteConfirm = async (bId) => {
            try {
                await apiClient.delete(`/borrowers/${bId}`);
                events.emit('borrowers:refresh');

                showDeleteDialog.value = false;
                emit('deleted', bId);
                close();
            } catch (error) {
                console.error('Error deleting borrower:', error);
                errors.value.general = getLocalizedErrorMessage(
                    error,
                    t,
                    'admin.error_delete_borrower'
                );
                showDeleteDialog.value = false;
            }
        };

        const validateForm = () => {
            const newErrors = {};

            if (!formData.value.first_name || formData.value.first_name.trim() === '') {
                newErrors.first_name = t('admin.borrower.validation.first_name_required');
            }

            if (!formData.value.last_name || formData.value.last_name.trim() === '') {
                newErrors.last_name = t('admin.borrower.validation.last_name_required');
            }

            if (!formData.value.borrower_id || formData.value.borrower_id.trim() === '') {
                newErrors.borrower_id = t('admin.borrower.validation.borrower_id_required');
            }

            if (!formData.value.role) {
                newErrors.role = t('admin.borrower.validation.role_required');
            }

            errors.value = newErrors;
            return Object.keys(newErrors).length === 0;
        };

        const handleSubmit = async () => {
            if (!validateForm()) {
                return;
            }

            isSubmitting.value = true;
            errors.value = {};

            try {
                const validation = await requestConstraints.validatePayload(formData.value);
                if (!validation.valid) {
                    errors.value = reportConstraintErrors(validation, t);
                    return;
                }

                const updatedBorrower = await apiClient.patch(`/borrowers/${borrower.value.borrower_id}`, formData.value);
                borrower.value = updatedBorrower;
                initForm(updatedBorrower);
                emit('saved', updatedBorrower);
                events.emit('borrowers:refresh');
                emit('updated', 'edit');

                if (props.initialMode === 'edit') {
                    close();
                } else {
                    isEditMode.value = false;
                }
            } catch (error) {
                console.error('Error updating borrower:', error);
                if (error.name === 'RequestConstraintError') {
                    errors.value.general = constraintUnavailableMessage(t);
                    return;
                }
                const validationErrors = handleValidationError(error);
                if (Object.keys(validationErrors).length > 0) {
                    errors.value = { ...errors.value, ...validationErrors };
                } else if (error.statusCode === 409) {
                    errors.value.borrower_id = getLocalizedErrorMessage(
                        error,
                        t,
                        'errors.BORROWER_ID_NOT_AVAILABLE'
                    );
                } else if (error.statusCode === 400 && error.message?.includes('borrower_id')) {
                    errors.value.borrower_id = error.message;
                } else if (error.statusCode === 400 && error.message?.includes('role')) {
                    errors.value.role = error.message;
                } else {
                    errors.value.general = getLocalizedErrorMessage(
                        error,
                        t,
                        error.statusCode === 400
                            ? 'errors.validation_failed'
                            : 'admin.borrower.edit.error'
                    );
                }
            } finally {
                isSubmitting.value = false;
            }
        };

        // View item detail (navigate to catalog)
        const viewItem = (recordId) => {
            emit('view-item', recordId);
        };

        // Reuse the existing checkout page with this borrower preselected.
        const checkoutForBorrower = () => {
            if (!borrower.value?.borrower_id || !borrower.value.active) return;
            close();
            router.push({
                name: 'checkout',
                query: { borrower_id: String(borrower.value.borrower_id) }
            });
        };

        // Close modal
        const close = () => {
            emit('close');
            emit('update:show', false);
        };

        // Watch for initialMode or show changes to reset edit mode
        Vue.watch(
            () => [props.initialMode, props.show],
            ([newMode, newShow]) => {
                if (newShow) {
                    isEditMode.value = newMode === 'edit';
                }
            },
            { immediate: true }
        );

        // Watch for both show, borrowerId and borrower changes
        Vue.watch(
            () => [props.show, props.borrowerId, props.borrower],
            async ([newShow, newId, newBorrower]) => {
                if (newShow) {
                    if (newBorrower) {
                        borrower.value = newBorrower;
                        initForm(newBorrower);
                    }
                    if (newId) {
                        await loadBorrowerData(newId);
                    }
                    await loadClasses();
                }
            },
            { immediate: true }
        );

        // Lazy-load history when tab is first activated
        Vue.watch(activeTab, (tab) => {
            if (tab === 'history' && !historyLoaded.value) {
                historyPage.value = 1;
                loadHistory();
            }
        });

        return {
            t,
            formatDate,
            formatAuthors,
            borrower,
            currentLoans,
            returningItemId,
            quickReturn,
            loading,
            error,
            activeTab,
            holds,
            holdSearch,
            holdResults,
            holdSearchLoading,
            holdFormMessage,
            holdsLoadError,
            holdsAvailabilityError,
            historyItems,
            historyPagination,
            historyPageSize,
            historyLoading,
            historyError,
            historyDateFrom,
            historyDateTo,
            isEditMode,
            formData,
            errors,
            isSubmitting,
            classes,
            isLoadingClasses,
            fieldMaxLength: requestConstraints.fieldMaxLength,
            classLoadError,
            showDeleteDialog,
            getLoanBadgeClass,
            handleActionCompleted,
            searchBooksForHold,
            createHold,
            cancelHold,
            checkoutHold,
            applyHistoryFilter,
            clearHistoryFilter,
            onHistoryPageChange,
            onHistoryPageSizeChange,
            handleCancelEdit,
            getRoleDisplayName,
            handleDeleteClick,
            handleDeleteConfirm,
            handleSubmit,
            viewItem,
            checkoutForBorrower,
            translateBlockReason,
            close
        };
    }
};
