/**
 * Classes Page Component
 *
 * Main page for class management with CRUD operations.
 * Follows the same pattern as BorrowersPage.js.
 */

import ClassList from '../components/classes/ClassList.js';
import ClassForm from '../components/classes/ClassForm.js';
import ClassDeleteDialog from '../components/classes/ClassDeleteDialog.js';
import { useErrorHandler } from '../composables/useErrorHandler.js';
import {
    constraintUnavailableMessage,
    reportConstraintErrors,
    useRequestConstraints
} from '../composables/useRequestConstraints.js';
import { useNotification } from '../composables/useNotification.js';
import { useAdminShortcuts, altHeld } from '../composables/useKeyboardShortcuts.js';
import HelpPanel from '../components/ui/HelpPanel.js';
import { apiClient } from '../api/client.js';

const { defineComponent, ref, onMounted } = Vue;
const { useI18n } = VueI18n;
const { useRouter } = VueRouter;

import PageHeader from '../components/ui/PageHeader.js';

export default defineComponent({
    name: 'ClassesPage',

    components: {
        PageHeader,
        ClassList,
        ClassForm,
        ClassDeleteDialog,
        HelpPanel
    },

    template: `
        <div class="classes-page">
            <!-- Page Header -->
            <page-header>
                <template #heading>
                    <h1 class="page-title">
                        <i class="bi bi-diagram-3 me-2"></i>
                        {{ t('admin.class_management') }}
                    </h1>
                </template>
                <template #actions>
                    <div class="d-flex gap-2">
                    <button
                        type="button"
                        class="btn btn-primary"
                        @click="handleCreateClass"
                    >
                        <i class="bi bi-plus-circle me-1"></i>
                        {{ t('admin.create_class') }}
                        <kbd v-if="altHeld" class="admin-shortcut ms-2">N</kbd>
                        <kbd v-else class="admin-shortcut ms-2" style="visibility: hidden;">N</kbd>
                    </button>
                    <help-panel section="classes" />
                    </div>
                </template>
            </page-header>

            <!-- Class List -->
            <class-list
                :classes="classes"
                :loading="loading"
                @edit-class="handleEditClass"
                @delete-class="handleDeleteClass"
                @view-borrowers="handleViewBorrowers"
            ></class-list>

            <!-- Class Form Modal -->
            <class-form
                :show="showFormModal"
                :class-data="selectedClass"
                :field-max-length="fieldMaxLength"
                :server-errors="serverErrors"
                @close="closeFormModal"
                @save="handleSaveClass"
            ></class-form>

            <!-- Delete Confirmation Dialog -->
            <class-delete-dialog
                v-if="classToDelete"
                :show="showDeleteDialog"
                :class-data="classToDelete"
                @close="closeDeleteDialog"
                @confirm="handleConfirmDelete"
            ></class-delete-dialog>
        </div>
    `,

    setup() {
        const { t } = useI18n();
        const router = useRouter();
        const { handleError } = useErrorHandler(t);
        const { success, error } = useNotification();
        const createConstraints = useRequestConstraints('POST', '/classes');
        const updateConstraints = useRequestConstraints('PATCH', '/classes/0');

        // State
        const classes = ref([]);
        const loading = ref(false);
        const showFormModal = ref(false);
        const selectedClass = ref(null);
        const serverErrors = ref({});
        const showDeleteDialog = ref(false);
        const classToDelete = ref(null);

        const fieldMaxLength = (field) => (selectedClass.value
            ? updateConstraints.fieldMaxLength(field)
            : createConstraints.fieldMaxLength(field));

        // Load classes from API
        const loadClasses = async () => {
            loading.value = true;

            try {
                classes.value = await apiClient.get('/classes', { limit: 500 });
            } catch (error) {
                handleError(error);
                classes.value = [];
            } finally {
                loading.value = false;
            }
        };

        // Handle create class
        const handleCreateClass = () => {
            selectedClass.value = null;
            showFormModal.value = true;
        };

        // Handle edit class
        const handleEditClass = (classObj) => {
            selectedClass.value = classObj;
            showFormModal.value = true;
        };

        // Handle save class (create or update)
        const handleSaveClass = async (formData) => {
            serverErrors.value = {};
            try {
                const payload = {
                    name: formData.name,
                    homeroom_teacher: formData.homeroom_teacher || null,
                    notes: formData.notes || null,
                    average_age: formData.average_age || null
                };

                const constraints = formData.id ? updateConstraints : createConstraints;
                const validation = await constraints.validatePayload(payload);
                if (!validation.valid) {
                    serverErrors.value = reportConstraintErrors(validation, t);
                    return;
                }

                if (formData.id) {
                    // Update existing class
                    await apiClient.patch(`/classes/${formData.id}`, payload);
                    success(t('admin.class_updated'));
                } else {
                    // Create new class
                    await apiClient.post('/classes', payload);
                    success(t('admin.class_created'));
                }

                // Reload classes and close modal
                await loadClasses();
                closeFormModal();

            } catch (error) {
                if (error.name === 'RequestConstraintError') {
                    serverErrors.value = { general: constraintUnavailableMessage(t) };
                    return;
                }
                handleError(error);
            }
        };

        // Close form modal
        const closeFormModal = () => {
            showFormModal.value = false;
            selectedClass.value = null;
            serverErrors.value = {};
        };

        // Open borrowers filtered to the selected class
        const handleViewBorrowers = (classObj) => {
            router.push({
                name: 'borrowers',
                query: { class_id: String(classObj.id) }
            });
        };

        // Handle delete class
        const handleDeleteClass = (classObj) => {
            classToDelete.value = classObj;
            showDeleteDialog.value = true;
        };

        // Handle confirm delete
        const handleConfirmDelete = async (classId) => {
            try {
                await apiClient.delete(`/classes/${classId}`);

                success(t('admin.class_deleted'));

                // Reload classes and close dialog
                await loadClasses();
                closeDeleteDialog();

            } catch (error) {
                handleError(error);
            }
        };

        // Close delete dialog
        const closeDeleteDialog = () => {
            showDeleteDialog.value = false;
            classToDelete.value = null;
        };

        useAdminShortcuts({ N: handleCreateClass });

        // Load classes on mount
        onMounted(() => {
            loadClasses();
        });

        return {
            t,
            classes,
            loading,
            showFormModal,
            selectedClass,
            serverErrors,
            fieldMaxLength,
            showDeleteDialog,
            classToDelete,
            handleCreateClass,
            handleEditClass,
            handleSaveClass,
            closeFormModal,
            handleDeleteClass,
            handleViewBorrowers,
            handleConfirmDelete,
            closeDeleteDialog,
            altHeld
        };
    }
});
