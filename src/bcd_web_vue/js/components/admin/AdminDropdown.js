/**
 * AdminDropdown Component
 *
 * Reusable red "Admin" dropdown button for data-management pages.
 * Groups contextual operations (import, export, bulk edit, edit selected).
 *
 * Props:
 * - selectedCount (Number): Number of items currently selected
 * - page (String): Current page context ('borrowers', 'catalog', or 'inventory')
 *
 * Emits:
 * - import: User clicked Import menu item
 * - export: User clicked Export menu item
 * - bulk-edit: User clicked Bulk Edit menu item (enabled when selectedCount >= 1)
 * - edit-selected: User clicked Edit Selected menu item (enabled when selectedCount === 1)
 * - merge-records: User clicked Merge Records menu item (enabled when selectedCount >= 2)
 */

const { defineComponent, computed } = Vue;
const { useI18n } = VueI18n;
import { useAdminShortcuts, altHeld } from '../../composables/useKeyboardShortcuts.js';

export default defineComponent({
    name: 'AdminDropdown',

    props: {
        selectedCount: {
            type: Number,
            default: 0
        },
        page: {
            type: String,
            required: true,
            validator: (value) => ['borrowers', 'catalog', 'inventory', 'reports'].includes(value)
        },
        selectionScope: {
            type: String,
            default: null,
            validator: value => value == null || ['title', 'item'].includes(value)
        }
    },

    emits: ['import', 'export', 'export-selected', 'bulk-edit', 'edit-selected', 'merge-records', 'enrich-notices', 'transfer-to-catalog', 'transfer-to-inventory', 'transfer-to-reports', 'clear-selection', 'print-reference', 'print-cards', 'print-labels', 'cleanup-orphans'],

    setup(props, { emit }) {
        const { t } = useI18n();

        // Conditional enabling logic
        const isBulkEditEnabled = computed(() => props.selectedCount >= 2);
        const isEditSelectedEnabled = computed(() => props.selectedCount === 1);
        const isMergeRecordsEnabled = computed(() => props.page === 'catalog' && props.selectedCount >= 2);
        const isEnrichmentEnabled = computed(() => props.page === 'catalog' && props.selectedCount >= 1);
        const isSelectionTransferEnabled = computed(() => props.selectedCount > 0);
        const isSelectedExportEnabled = computed(() => props.page === 'catalog' && props.selectedCount > 0);

        // Import/Export labels based on page context
        const importLabel = computed(() => {
            if (props.page === 'borrowers') {
                return t('admin.import_borrowers');
            } else if (props.page === 'inventory') {
                return t('admin.import_inventory');
            } else {
                return t('admin.import_catalog');
            }
        });

        const exportLabel = computed(() => {
            if (props.page === 'borrowers') {
                return t('admin.export_borrowers');
            } else if (props.page === 'inventory') {
                return t('admin.export_inventory');
            } else if (props.page === 'catalog') {
                return t('admin.export_catalog_all');
            } else {
                return t('admin.export_catalog');
            }
        });

        // Event handlers
        const handleImport = () => {
            emit('import');
        };

        const handleExport = () => {
            emit('export');
        };

        const handleExportSelected = () => {
            if (isSelectedExportEnabled.value) emit('export-selected');
        };

        const handleBulkEdit = () => {
            if (isBulkEditEnabled.value) {
                emit('bulk-edit');
            }
        };

        const handleEditSelected = () => {
            if (isEditSelectedEnabled.value) {
                emit('edit-selected');
            }
        };

        const handleMergeRecords = () => {
            if (isMergeRecordsEnabled.value) {
                emit('merge-records');
            }
        };

        const handleEnrichNotices = () => {
            if (isEnrichmentEnabled.value) {
                emit('enrich-notices');
            }
        };

        const handleTransferToCatalog = () => {
            if (isSelectionTransferEnabled.value) emit('transfer-to-catalog');
        };

        const handleTransferToInventory = () => {
            if (isSelectionTransferEnabled.value) emit('transfer-to-inventory');
        };

        const handleTransferToReports = () => {
            if (isSelectionTransferEnabled.value) emit('transfer-to-reports');
        };

        const handleClearSelection = () => {
            if (isSelectionTransferEnabled.value) emit('clear-selection');
        };

        // Print handlers (page-contextual)
        const handlePrint = () => {
            if (props.page === 'borrowers') {
                emit('print-reference');
            } else {
                emit('print-labels');
            }
        };

        const handlePrintCards = () => {
            if (props.page === 'borrowers') {
                emit('print-cards');
            }
        };

        // Register Alt+Letter shortcuts for this page
        useAdminShortcuts({
            I: handleImport,
            X: handleExport,
            E: handleEditSelected,
            M: handleBulkEdit,
            F: handleMergeRecords,
            P: handlePrint,
            K: handlePrintCards,
        });

        return {
            t,
            importLabel,
            exportLabel,
            isBulkEditEnabled,
            isEditSelectedEnabled,
            isMergeRecordsEnabled,
            isEnrichmentEnabled,
            isSelectionTransferEnabled,
            isSelectedExportEnabled,
            handleTransferToCatalog,
            handleTransferToInventory,
            handleTransferToReports,
            handleClearSelection,
            handleImport,
            handleExport,
            handleExportSelected,
            handleBulkEdit,
            handleEditSelected,
            handleMergeRecords,
            handleEnrichNotices,
            altHeld
        };
    },

    template: `
        <div class="dropdown">
            <button
                class="btn btn-danger dropdown-toggle admin-dropdown-button"
                type="button"
                id="adminDropdown"
                data-bs-toggle="dropdown"
                data-testid="admin-dropdown-button"
                aria-expanded="false"
            >
                <i class="bi bi-shield-lock"></i>
                {{ t('admin.menu_title') }}
                <span v-if="selectedCount" class="badge text-bg-light ms-1">{{ selectedCount }}</span>
                <kbd v-if="altHeld && isEnrichmentEnabled" class="admin-shortcut ms-2" aria-hidden="true">H</kbd>
            </button>
            <ul class="dropdown-menu dropdown-menu-end" aria-labelledby="adminDropdown">
                <!-- Import / export are page-specific operations. Keep these as direct list
                     children: a plain <template> wrapper is not rendered by the native ESM
                     runtime compiler used by the source web UI. -->
                <li v-if="page !== 'reports'">
                    <a class="dropdown-item d-flex align-items-center" href="#" data-testid="admin-menu-import" @click.prevent="handleImport">
                        <i class="bi bi-upload me-2"></i><span class="flex-grow-1">{{ importLabel }}</span>
                        <kbd v-if="altHeld" class="admin-shortcut ms-2">I</kbd>
                    </a>
                </li>
                <li v-if="page !== 'reports'">
                    <a class="dropdown-item d-flex align-items-center" href="#" data-testid="admin-menu-export" @click.prevent="handleExport">
                        <i class="bi bi-download me-2"></i><span class="flex-grow-1">{{ exportLabel }}</span>
                        <kbd v-if="altHeld" class="admin-shortcut ms-2">X</kbd>
                    </a>
                </li>
                <li v-if="page === 'catalog'">
                    <a
                        class="dropdown-item d-flex align-items-center"
                        :class="{ 'disabled': !isSelectedExportEnabled }"
                        href="#"
                        data-testid="admin-menu-export-selected"
                        @click.prevent="handleExportSelected"
                    >
                        <i class="bi bi-check2-square me-2"></i>
                        <span class="flex-grow-1">{{ t('admin.export_selected_catalog', { count: selectedCount }) }}</span>
                    </a>
                </li>

                <!-- Edit/Bulk operations (only for borrowers and catalog) -->
                <template v-if="page !== 'inventory' && page !== 'reports'">
                    <!-- Divider -->
                    <li><hr class="dropdown-divider"></li>

                    <!-- Edit Selected (enabled only when selectedCount === 1) -->
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isEditSelectedEnabled }"
                            href="#"
                            data-testid="admin-menu-edit-selected"
                            @click.prevent="handleEditSelected"
                        >
                            <i class="bi bi-pencil-square me-2"></i>
                            <span class="flex-grow-1">
                                {{ t('admin.edit_selected') }}
                                <span v-if="!isEditSelectedEnabled" class="text-muted small">
                                    ({{ t('admin.select_exactly_one') }})
                                </span>
                            </span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">E</kbd>
                        </a>
                    </li>

                    <!-- Bulk Edit (enabled when selectedCount >= 2) -->
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isBulkEditEnabled }"
                            href="#"
                            data-testid="admin-menu-bulk-edit"
                            @click.prevent="handleBulkEdit"
                        >
                            <i class="bi bi-pencil me-2"></i>
                            <span class="flex-grow-1">
                                {{ t('admin.bulk_edit') }}
                                <span v-if="!isBulkEditEnabled" class="text-muted small">
                                    ({{ t('admin.select_at_least_two', 'Select at least 2') }})
                                </span>
                            </span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">M</kbd>
                        </a>
                    </li>

                    <li v-if="page === 'catalog'">
                        <a
                            class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isEnrichmentEnabled }"
                            href="#"
                            data-testid="admin-menu-enrich-notices"
                            @click.prevent="handleEnrichNotices"
                        >
                            <i class="bi bi-cloud-download me-2"></i>
                            <span class="flex-grow-1">{{ t('catalog.notice_enrichment.menu_action') }}</span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2" aria-hidden="true">H</kbd>
                        </a>
                    </li>
                    <li v-if="page === 'catalog'">
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isSelectionTransferEnabled }" href="#"
                            data-testid="admin-menu-transfer-to-inventory"
                            @click.prevent="handleTransferToInventory">
                            <i class="bi bi-box-seam me-2"></i>
                            <span class="flex-grow-1">{{ t('catalog.selection.transfer_to_inventory') }}</span>
                        </a>
                    </li>

                    <li v-if="page === 'catalog'">
                        <a
                            class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isMergeRecordsEnabled }"
                            href="#"
                            data-testid="admin-menu-merge-records"
                            @click.prevent="handleMergeRecords"
                        >
                            <i class="bi bi-intersect me-2"></i>
                            <span class="flex-grow-1">
                                {{ t('admin.merge_records') }}
                                <span v-if="!isMergeRecordsEnabled" class="text-muted small">
                                    ({{ t('admin.select_at_least_two') }})
                                </span>
                            </span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">F</kbd>
                        </a>
                    </li>

                    <!-- Print Divider -->
                    <li><hr class="dropdown-divider"></li>
                </template>

                <template v-if="page === 'reports'">
                    <li><hr class="dropdown-divider"></li>
                    <li>
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isSelectionTransferEnabled }" href="#"
                            data-testid="admin-menu-transfer-to-catalog"
                            @click.prevent="handleTransferToCatalog">
                            <i class="bi bi-book me-2"></i>
                            <span class="flex-grow-1">{{ t(selectionScope === 'item'
                                ? 'reports.usage.transferItemsToCatalog'
                                : 'reports.usage.transferToCatalog') }}</span>
                        </a>
                    </li>
                    <li>
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isSelectionTransferEnabled }" href="#"
                            data-testid="admin-menu-transfer-to-inventory"
                            @click.prevent="handleTransferToInventory">
                            <i class="bi bi-box-seam me-2"></i>
                            <span class="flex-grow-1">{{ t(selectionScope === 'item'
                                ? 'reports.usage.transferToInventoryItems'
                                : 'reports.usage.transferToInventoryRecords') }}</span>
                        </a>
                    </li>
                    <li>
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': !isSelectionTransferEnabled }" href="#"
                            data-testid="admin-menu-clear-selection"
                            @click.prevent="handleClearSelection">
                            <i class="bi bi-x-circle me-2"></i>
                            <span class="flex-grow-1">{{ t('reports.usage.clearSelection') }}</span>
                        </a>
                    </li>
                </template>

                <!-- Cleanup orphans (only for inventory) -->
                <template v-if="page === 'inventory'">
                    <!-- Divider -->
                    <li><hr class="dropdown-divider"></li>

                    <li>
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': selectedCount === 0 }" href="#"
                            data-testid="admin-menu-transfer-to-catalog"
                            @click.prevent="handleTransferToCatalog">
                            <i class="bi bi-book me-2"></i>
                            <span class="flex-grow-1">{{ t('inventory.selection.transfer_to_catalog') }}</span>
                        </a>
                    </li>
                    <li>
                        <a class="dropdown-item d-flex align-items-center"
                            :class="{ 'disabled': selectedCount === 0 }" href="#"
                            data-testid="admin-menu-transfer-to-reports"
                            @click.prevent="handleTransferToReports">
                            <i class="bi bi-bar-chart-line me-2"></i>
                            <span class="flex-grow-1">{{ t('inventory.selection.transfer_to_usage') }}</span>
                        </a>
                    </li>
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            href="#"
                            @click.prevent="$emit('cleanup-orphans')"
                        >
                            <i class="bi bi-trash me-2"></i>
                            <span class="flex-grow-1">{{ t('admin.cleanup_orphans') }}</span>
                        </a>
                    </li>
                </template>

                <!-- Print options for Borrowers page -->
                <template v-if="page === 'borrowers'">
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            href="#"
                            @click.prevent="$emit('print-reference')"
                        >
                            <i class="bi bi-file-text me-2"></i>
                            <span class="flex-grow-1">{{ t('admin.print_borrower_reference') }}</span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">P</kbd>
                        </a>
                    </li>
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            href="#"
                            @click.prevent="$emit('print-cards')"
                        >
                            <i class="bi bi-credit-card me-2"></i>
                            <span class="flex-grow-1">{{ t('admin.print_student_cards') }}</span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">K</kbd>
                        </a>
                    </li>
                </template>

                <!-- Print options for Catalog page -->
                <template v-if="page === 'catalog'">
                    <li>
                        <a
                            class="dropdown-item d-flex align-items-center"
                            href="#"
                            @click.prevent="$emit('print-labels')"
                        >
                            <i class="bi bi-printer me-2"></i>
                            <span class="flex-grow-1">{{ t('admin.print_item_labels') }}</span>
                            <kbd v-if="altHeld" class="admin-shortcut ms-2">P</kbd>
                        </a>
                    </li>
                </template>
            </ul>
        </div>
    `
});
