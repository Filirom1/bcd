/**
 * Reusable report header with title and report actions
 */

const { defineComponent } = Vue;
const { useI18n } = VueI18n;
import HelpPanel from './HelpPanel.js';
import PageHeader from './PageHeader.js';

export default defineComponent({
    name: 'ReportHeader',

    components: { HelpPanel, PageHeader },

    props: {
        title: String,
        question: { type: String, default: '' },
        showNotices: { type: Boolean, default: false },
        printAllCount: { type: Number, default: null },
        printAllLoading: { type: Boolean, default: false }
    },

    setup() {
        const { t } = useI18n();
        return { t };
    },

    template: `
        <page-header>
                <template #heading>
                    <h1 class="page-title">
                        <i class="bi bi-file-earmark-bar-graph me-2"></i>
                        {{ title }}
                    </h1>
                    <p v-if="question" class="text-muted mb-0">{{ question }}</p>
                </template>
                <template #actions>
                    <div class="d-flex flex-wrap justify-content-end gap-2">
                        <button v-if="showNotices" @click="$emit('print-notices')" class="btn btn-outline-primary">
                            <i class="bi bi-scissors me-2"></i>
                            {{ t('reports.overdue.printNotices') }}
                        </button>
                        <slot name="actions" />
                        <button v-if="printAllCount !== null" class="btn btn-primary"
                            :aria-label="t('reports.printAllSelection', { count: printAllCount })"
                            :disabled="printAllLoading" @click="$emit('print-all')">
                            <span v-if="printAllLoading" class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
                            <i v-else class="bi bi-printer me-2" aria-hidden="true"></i>
                            {{ t('reports.print') }}
                        </button>
                        <button v-if="printAllLoading" class="btn btn-outline-secondary"
                            @click="$emit('cancel-print-all')">{{ t('common.cancel') }}</button>
                        <help-panel section="reports" />
                    </div>
                </template>
        </page-header>
    `
});
