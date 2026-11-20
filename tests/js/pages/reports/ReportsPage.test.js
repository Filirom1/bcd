import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { nextTick, reactive } from 'vue';
import { shallowMount } from '@vue/test-utils';

import ReportsPage from '../../../../src/bcd_web_vue/js/pages/ReportsPage.js';
import {
    ANALYTICAL_PRESETS,
    buildPresetQuery,
    REPORT_DEFINITIONS
} from '../../../../src/bcd_web_vue/js/components/reports/reportDefinitions.js';
import enMessages from '../../../../src/bcd_web_vue/locales/en.json';
import frMessages from '../../../../src/bcd_web_vue/locales/fr.json';

const mountedWrappers = [];

beforeEach(() => {
    globalThis.__testRoute.params = reactive({});
});

afterEach(() => {
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    globalThis.__testRoute.params = {};
});

function mountReportsPage(type, query = {}) {
    globalThis.__testRoute.params = reactive(type ? { type } : {});
    globalThis.__testRoute.query = reactive(query);
    const wrapper = shallowMount(ReportsPage, {
        global: {
            stubs: {
                OverdueReport: true,
                HoldsReport: true,
                ActiveLoansReport: true,
                UsageReport: true,
                RouterLink: {
                    props: ['to'],
                    template: '<a :href="typeof to === \'string\' ? to : to.path" :data-query="JSON.stringify(to.query || {})"><slot /></a>'
                }
            }
        }
    });
    mountedWrappers.push(wrapper);
    return wrapper;
}

describe('ReportsPage', () => {
    it('builds the school-year acquisition range from the configured month and current date', () => {
        const preset = ANALYTICAL_PRESETS.find(item => item.id === 'acquisition-cohort');
        const query = buildPresetQuery(preset, { academic_year_start_month: 9 }, new Date(2026, 5, 15));
        expect(query).toMatchObject({
             group_by: 'item', report_period: 'school_year_to_date',
             sort_by: 'loans', direction: 'desc',
            acquired_from: '2025-09-01', acquired_to: '2026-06-15',
        });

        const augustSchoolYear = buildPresetQuery(preset, { academic_year_start_month: 8 }, new Date(2026, 5, 15));
        expect(augustSchoolYear.acquired_from).toBe('2025-08-01');
    });

    it('shows operational reports and the analytical question list without duplicate routes', () => {
        const wrapper = mountReportsPage();
        const links = wrapper.findAll('a').map(link => link.attributes('href'));
        expect(wrapper.text()).toContain('reports.home.followToday');
        expect(wrapper.text()).toContain('reports.home.analyticalQuestions');
        expect(wrapper.text()).not.toContain('reports.home.detailedReports');
        expect(links.slice(0, 3)).toEqual([
            '/reports/overdue',
            '/reports/active-loans',
            '/reports/holds',
        ]);
        expect(links.filter(link => link.startsWith('/reports/'))).toEqual(expect.arrayContaining([
            ...REPORT_DEFINITIONS.filter(report => report.family === 'follow').map(report => `/reports/${report.id}`),
        ]));
        expect(links).not.toContain('/reports/most-borrowed');
        expect(links).not.toContain('/reports/never-borrowed');
        expect(wrapper.find('[data-testid="report-preset-no-loan-period"]').exists()).toBe(false);
        const rotationLink = wrapper.get('[data-testid="report-preset-high-rotation"]');
        expect(rotationLink.attributes('href')).toBe('/reports/usage');
        const rotationQuery = JSON.parse(rotationLink.attributes('data-query'));
        expect(rotationQuery).toMatchObject({ group_by: 'title', sort_by: 'rotation' });
        expect(rotationQuery).not.toHaveProperty('selection');
        expect(rotationQuery).not.toHaveProperty('preset');
        const scarceLink = wrapper.get('[data-testid="report-preset-scarce"]');
        expect(scarceLink.attributes('href')).toBe('/reports/usage');
        expect(JSON.parse(scarceLink.attributes('data-query'))).toMatchObject({
            copy_count_max: 2, loan_count_min: 1,
        });
        const highScoreLink = wrapper.get('[data-testid="report-preset-high-score"]');
        expect(JSON.parse(highScoreLink.attributes('data-query'))).toMatchObject({
            group_by: 'item', crew_score_min: 5, sort_by: 'crew_score',
        });
        const acquisitionCohort = wrapper.get('[data-testid="report-preset-acquisition-cohort"]');
        const acquisitionQuery = JSON.parse(acquisitionCohort.attributes('data-query'));
        expect(acquisitionQuery).toMatchObject({ group_by: 'item', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc' });
        expect(acquisitionQuery).not.toHaveProperty('selection');
        expect(acquisitionQuery).not.toHaveProperty('preset');
        expect(acquisitionQuery.acquired_from).toMatch(/^\d{4}-\d{2}-01$/);
        expect(acquisitionQuery.acquired_to).toMatch(/^\d{4}-\d{2}-\d{2}$/);
        expect(ANALYTICAL_PRESETS.map(preset => preset.id)).toEqual([
            'school-year-comparison', 'collection-usage', 'author-usage', 'shelf-usage', 'usage', 'most-borrowed', 'high-rotation', 'scarce', 'acquisition-cohort', 'never-borrowed',
            'low-circulation', 'damaged-old', 'high-score', 'never-inventoried', 'duplicate-low-demand',
        ]);
        expect(wrapper.findComponent({ name: 'OverdueReport' }).exists()).toBe(false);
    });

    it('explains each question with a short volunteer-facing description in both languages', () => {
        const wrapper = mountReportsPage();
        const resolve = (messages, key) => key.split('.').reduce((value, part) => value?.[part], messages);
        for (const messages of [enMessages, frMessages]) {
            for (const report of REPORT_DEFINITIONS.filter(report => report.family === 'follow')) {
                const key = `reports.home.descriptions.${report.id}`;
                expect(wrapper.text()).toContain(key);
                expect(resolve(messages, key)).toBeTruthy();
            }
            for (const preset of ANALYTICAL_PRESETS) {
                const question = resolve(messages, preset.questionKey);
                const description = resolve(messages, preset.descriptionKey);
                expect(question).toMatch(/\?$/);
                expect(description).toBeTruthy();
                expect(description.length).toBeLessThan(180);
                expect(question + description).not.toMatch(/CREW|catalog records|notices|≥|≤/i);
                const link = wrapper.get(`[data-testid="report-preset-${preset.id}"]`);
                expect(link.element.parentElement.textContent).toContain(preset.descriptionKey);
                const query = JSON.parse(link.attributes('data-query'));
                expect(query).not.toHaveProperty('selection');
                expect(query).not.toHaveProperty('preset');
            }
        }
    });

    it('prioritizes practical questions and keeps every other method in a secondary section', () => {
        const wrapper = mountReportsPage();
        const understand = wrapper.get('[data-testid="report-questions-understand"]');
        expect(understand.findAll('[data-testid^="report-preset-"]')
            .map(link => link.attributes('data-testid').slice('report-preset-'.length)))
            .toEqual(['most-borrowed', 'shelf-usage', 'collection-usage', 'author-usage', 'school-year-comparison']);
        const shelf = understand.get('[data-testid="report-preset-shelf-usage"]');
        expect(shelf.attributes('href')).toBe('/reports/usage');
        const shelfPreset = ANALYTICAL_PRESETS.find(preset => preset.id === 'shelf-usage');
        expect(shelfPreset.query).toMatchObject({
            group_by: 'shelf', report_period: 'school_year_to_date',
            columns: 'copy_count,loan_count,inactive_proportion'
        });

        expect(wrapper.get('[data-testid="report-questions-rediscover"]')
            .findAll('[data-testid^="report-preset-"]')
            .map(link => link.attributes('data-testid').slice('report-preset-'.length)))
            .toEqual(['acquisition-cohort']);
        for (const id of ['high-rotation', 'scarce', 'high-score', 'duplicate-low-demand']) {
            expect(wrapper.get(`[data-testid="report-preset-${id}"]`).element.closest('details')).not.toBeNull();
        }
        for (const preset of ANALYTICAL_PRESETS) {
            expect(wrapper.findAll(`[data-testid="report-preset-${preset.id}"]`)).toHaveLength(1);
        }
    });

    it.each([
        ['collection-usage', 'collection'],
        ['author-usage', 'author'],
    ])('opens %s with all groups so reversing the sort includes groups without loans', (id, group) => {
        const wrapper = mountReportsPage();
        const preset = ANALYTICAL_PRESETS.find(item => item.id === id);
        expect(preset.query).toMatchObject({
            group_by: group, report_period: 'last_365_days',
             sort_by: 'loans', direction: 'desc',
        });
        expect(preset.query.columns.split(',')).toEqual([
            'title_count', 'copy_count', 'loan_count', 'rotation', 'inactive_proportion',
        ]);
        const link = wrapper.get(`[data-testid="report-preset-${id}"]`);
        expect(link.attributes('href')).toBe('/reports/usage');
        const query = JSON.parse(link.attributes('data-query'));
        expect(query).not.toHaveProperty('selection');
        expect(query).not.toHaveProperty('preset');
        expect(link.element.closest('details')).toBeNull();
    });

    it('keeps only one analytical route definition and shares it with analytical presets', () => {
        expect(REPORT_DEFINITIONS.map(report => report.id)).toEqual([
            'overdue', 'active-loans', 'holds', 'usage',
        ]);
        const usageLoader = REPORT_DEFINITIONS.find(report => report.id === 'usage').load;
        expect(ANALYTICAL_PRESETS.every(preset => typeof preset.query === 'object')).toBe(true);
        expect(usageLoader).toBeTypeOf('function');
    });

    it('uses deferred loaders for the four active report routes', () => {
        expect(REPORT_DEFINITIONS.map(report => report.id)).toEqual([
            'overdue', 'active-loans', 'holds', 'usage'
        ]);
        expect(REPORT_DEFINITIONS.every(report => typeof report.load === 'function')).toBe(true);
    });

    it.each(['most-borrowed', 'never-borrowed'])('does not expose the retired /reports/%s route', type => {
        const wrapper = mountReportsPage(type);
        expect(wrapper.find('[role="alert"]').exists()).toBe(true);
        expect(wrapper.text()).toContain('reports.home.unknownReport');
        expect(wrapper.find('a').attributes('href')).toBe('/reports');
    });

    it('explains an unknown route and links back to the reports home', async () => {
        const wrapper = mountReportsPage('not-a-report');
        expect(wrapper.find('[role="alert"]').exists()).toBe(true);
        expect(wrapper.find('a').attributes('href')).toBe('/reports');
        expect(wrapper.findComponent({ name: 'OverdueReport' }).exists()).toBe(false);

        globalThis.__testRoute.params.type = '';
        await nextTick();

        expect(wrapper.find('[role="alert"]').exists()).toBe(false);
        expect(wrapper.findAll('a').some(link => link.attributes('data-testid') === 'report-preset-usage')).toBe(true);
    });
});
