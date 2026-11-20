/**
 * Reports landing page and lazy-loaded report routes.
 */

import {
    ANALYTICAL_PRESETS,
    buildPresetQuery,
    REPORT_DEFINITIONS
} from '../components/reports/reportDefinitions.js';
import { useAppState } from '../composables/useAppState.js';

const { defineComponent, defineAsyncComponent, computed } = Vue;
const { useI18n } = VueI18n;
const { useRoute } = VueRouter;

const REPORTS = REPORT_DEFINITIONS.map(report => ({
    ...report,
    component: defineAsyncComponent(report.load)
}));
const OPERATIONAL_REPORTS = REPORTS.filter(report => report.family === 'follow');
const QUESTION_GROUPS = [
    { id: 'understand', presets: ['most-borrowed', 'shelf-usage', 'collection-usage', 'author-usage', 'school-year-comparison'] },
    { id: 'rediscover', presets: ['acquisition-cohort'] },
    { id: 'check', presets: ['damaged-old', 'never-inventoried'] }
];
const PRIMARY_PRESET_IDS = new Set(QUESTION_GROUPS.flatMap(group => group.presets));

export default defineComponent({
    name: 'ReportsPage',

    setup() {
        const { t } = useI18n();
        const { settings } = useAppState();
        const route = useRoute();
        const reportType = computed(() => route.params.type || '');
        const activeReport = computed(() => REPORTS.find(item => item.id === reportType.value));
        const presetLocation = preset => ({
            path: '/reports/usage',
            query: buildPresetQuery(preset, settings.value || {}),
        });

        return {
            t,
            presetLocation,
            reportType,
            activeReport,
            operationalReports: OPERATIONAL_REPORTS,
            questionGroups: QUESTION_GROUPS.map(group => ({
                id: group.id,
                presets: group.presets.map(id => ANALYTICAL_PRESETS.find(preset => preset.id === id))
            })),
            additionalPresets: ANALYTICAL_PRESETS.filter(preset => !PRIMARY_PRESET_IDS.has(preset.id))
        };
    },

    template: `
        <main class="container-fluid">
            <template v-if="!reportType">
                <header class="mb-4">
                    <h1 class="page-title">{{ t('reports.title') }}</h1>
                    <p class="text-muted mb-0">{{ t('reports.home.intro') }}</p>
                </header>

                <section class="mb-4">
                    <h2 class="h4 mb-3">{{ t('reports.home.followToday') }}</h2>
                    <div class="row g-3">
                        <div v-for="report in operationalReports" :key="report.id" class="col-sm-6 col-xl-4">
                            <router-link
                                :to="'/reports/' + report.id"
                                class="card h-100 text-decoration-none text-body report-entry"
                            >
                                <div class="card-body">
                                    <h3 class="h5 card-title">{{ t(report.questionKey) }}</h3>
                                    <p class="card-text text-muted mb-0">{{ t('reports.home.descriptions.' + report.id) }}</p>
                                </div>
                            </router-link>
                        </div>
                    </div>
                </section>

                <section class="mb-4">
                    <h2 class="h4 mb-3">{{ t('reports.home.analyticalQuestions') }}</h2>
                    <div v-for="group in questionGroups" :key="group.id" class="mb-4" :data-testid="'report-questions-' + group.id">
                        <h3 class="h5 mb-2">{{ t('reports.home.objectives.' + group.id) }}</h3>
                        <div class="row g-3">
                        <div v-for="preset in group.presets" :key="preset.id" class="col-md-6">
                            <router-link
                                :to="presetLocation(preset)"
                                class="card h-100 text-decoration-none text-body report-entry"
                                :data-testid="'report-preset-' + preset.id"
                            >
                                <div class="card-body">
                                    <h4 class="h5 card-title">{{ t(preset.questionKey) }}</h4>
                                    <p class="card-text text-muted mb-0">{{ t(preset.descriptionKey) }}</p>
                                </div>
                            </router-link>
                        </div>
                        </div>
                    </div>
                    <details>
                        <summary class="h5">{{ t('reports.home.moreQuestions') }}</summary>
                        <ul class="mt-3 mb-0">
                            <li v-for="preset in additionalPresets" :key="preset.id" class="mb-3">
                                <router-link :to="presetLocation(preset)"
                                    :data-testid="'report-preset-' + preset.id">
                                    {{ t(preset.questionKey) }}
                                </router-link>
                                <p class="text-muted mb-0">{{ t(preset.descriptionKey) }}</p>
                            </li>
                        </ul>
                    </details>
                </section>

            </template>

            <component v-else-if="activeReport" :is="activeReport.component" />

            <div v-else class="alert alert-warning" role="alert">
                <p>{{ t('reports.home.unknownReport') }}</p>
                <router-link to="/reports">{{ t('reports.home.backToReports') }}</router-link>
            </div>
        </main>
    `
});
