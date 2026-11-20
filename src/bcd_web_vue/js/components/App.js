/**
 * Main App Component
 * Root component with sidebar, notifications, and router view.
 * Also hosts global record and borrower detail modals so they can be opened
 * from any page without URL changes (see useGlobalModal).
 */

const { defineComponent, ref, onMounted } = Vue;
const { useRoute, useRouter } = VueRouter;
const { useI18n } = VueI18n;
import SidebarNav from './layout/SidebarNav.js';
import NotificationContainer from './ui/NotificationContainer.js';
import RecordDetail from './catalog/RecordDetail.js';
import BorrowerDetail from './borrowers/BorrowerDetail.js';
import HoldReadyModal from './circulation/HoldReadyModal.js';
import BookActionFeedback from './circulation/BookActionFeedback.js';
import { showBookActionFeedback } from '../composables/useBookActionFeedback.js';
import { useAppState } from '../composables/useAppState.js';
import { useKeyboardShortcuts } from '../composables/useKeyboardShortcuts.js';
import { useGlobalModal } from '../composables/useGlobalModal.js';
import { useHoldReadyModal } from '../composables/useHoldReadyModal.js';
import { useNotification } from '../composables/useNotification.js';
import { apiClient } from '../api/client.js';
import { getLocalizedErrorMessage } from '../models/error.js';
import { events } from '../utils/events.js';

export default defineComponent({
    name: 'App',

    components: {
        SidebarNav,
        NotificationContainer,
        RecordDetail,
        BorrowerDetail,
        HoldReadyModal,
        BookActionFeedback,
    },

    setup() {
        const { t } = useI18n();
        const { isLoading } = useAppState();
        const { success, error: showError } = useNotification();
        const { showHoldReady } = useHoldReadyModal();
        useKeyboardShortcuts();
        const appReady = ref(false);
        const route = useRoute();
        const router = useRouter();
        const isPrintLayout = Vue.computed(() => route.meta?.layout === 'print');

        const {
            globalRecordId,
            globalBorrowerId,
            openRecord,
            closeRecord,
            openBorrower,
            closeBorrower,
            requestNoticeEnrichment,
        } = useGlobalModal();

        // Quick-return an item from RecordDetail (opened from any page)
        const handleGlobalQuickReturn = async (itemId) => {
            const currentRecordId = globalRecordId.value;
            try {
                const result = await apiClient.post('/circulation/return', {
                    item_ids: [itemId],
                    returned_by: 'web-ui',
                });
                const returned = result.items?.[0];
                if (returned) {
                    showBookActionFeedback(returned, 'return');
                } else {
                    const titleDisplay = itemId;
                    success(`✓ ${titleDisplay} — ${t('circulation.ranger')} : -`);
                }
                if (returned?.hold_ready) {
                    showHoldReady(returned.hold_ready, returned);
                }
                // Reload RecordDetail by toggling the ID
                closeRecord();
                Vue.nextTick(() => openRecord(currentRecordId));
                // Refresh the open catalog search, checkout roster and the
                // selected borrower's loan summary when this return originated
                // from the global record modal.
                events.emit('catalog:refresh');
                events.emit('circulation:roster-refresh');
                events.emit('circulation:borrower-refresh');
            } catch (err) {
                showError(getLocalizedErrorMessage(err, t, 'common.error'));
            }
        };

        // The global RecordDetail is mounted by App rather than CatalogPage.
        // Navigate first, then hand off through shared reactive state so the
        // CatalogPage can consume the request even when it is already mounted.
        const handleGlobalEnrichNotice = async recordId => {
            const id = Number(recordId);
            if (!Number.isInteger(id) || id <= 0) return;
            try {
                if (route.name !== 'catalog') {
                    const navigationFailure = await router.push({ name: 'catalog' });
                    if (navigationFailure) throw navigationFailure;
                    await Vue.nextTick();
                }
                closeRecord();
                requestNoticeEnrichment(id);
            } catch (error) {
                showError(getLocalizedErrorMessage(error, t, 'common.error'));
            }
        };

        // View borrower from RecordDetail → close record, open borrower
        const handleGlobalViewBorrower = (borrowerId) => {
            closeRecord();
            openBorrower(borrowerId);
        };

        // View record from BorrowerDetail → close borrower, open record
        const handleGlobalViewItem = (recordId) => {
            closeBorrower();
            openRecord(recordId);
        };

        onMounted(() => {
            appReady.value = true;
        });

        return {
            isLoading,
            appReady,
            route,
            isPrintLayout,
            globalRecordId,
            globalBorrowerId,
            closeRecord,
            closeBorrower,
            handleGlobalQuickReturn,
            handleGlobalEnrichNotice,
            handleGlobalViewBorrower,
            handleGlobalViewItem,
            t,
        };
    },

    template: `
        <div class="d-flex w-100 min-vh-100">
            <!-- Loading overlay -->
            <div
                v-if="isLoading"
                class="loading-overlay"
            >
                <div class="spinner-border text-primary" role="status">
                    <span class="visually-hidden">{{ t('common.loading') }}</span>
                </div>
            </div>

            <!-- Notification container (toasts) -->
            <notification-container />

            <!-- Sidebar -->
            <sidebar-nav v-if="!isPrintLayout" />

            <!-- Main content area -->
            <main class="main-content">
                <router-view v-if="appReady" :key="route.path" />
                <div v-else class="text-center p-5">
                    <div class="spinner-border text-primary" role="status">
                        <span class="visually-hidden">{{ t('common.loading') }}</span>
                    </div>
                    <p class="mt-3 text-muted">{{ t('app.loading_app') }}</p>
                </div>
            </main>

            <!-- Global Record Detail Modal (opened from any page via useGlobalModal) -->
            <record-detail
                :record-id="globalRecordId"
                :show="globalRecordId !== null"
                @close="closeRecord"
                @quick-return="handleGlobalQuickReturn"
                @enrich-notice="handleGlobalEnrichNotice"
                @view-borrower="handleGlobalViewBorrower"
            />

            <!-- Global Borrower Detail Modal (opened from any page via useGlobalModal) -->
            <borrower-detail
                v-if="globalBorrowerId !== null"
                :borrower-id="String(globalBorrowerId)"
                :show="true"
                @close="closeBorrower"
                @updated="() => {}"
                @view-item="handleGlobalViewItem"
            />

            <!-- Blocking hold-ready notice shared by every item-return workflow -->
            <hold-ready-modal />
            <book-action-feedback />
        </div>
    `
});
