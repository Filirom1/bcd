const loadUsageReport = () => import('./UsageReport.js');

export const REPORT_DEFINITIONS = [
    {
        id: 'overdue',
        titleKey: 'reports.tabs.overdue',
        questionKey: 'reports.home.questions.overdue',
        family: 'follow',
        icon: 'bi-exclamation-triangle',
        load: () => import('./OverdueReport.js')
    },
    {
        id: 'active-loans',
        titleKey: 'reports.tabs.activeLoans',
        questionKey: 'reports.home.questions.activeLoans',
        family: 'follow',
        icon: 'bi-clock-history',
        load: () => import('./ActiveLoansReport.js')
    },
    {
        id: 'holds',
        titleKey: 'reports.tabs.holds',
        questionKey: 'reports.home.questions.holds',
        family: 'follow',
        icon: 'bi-bookmark',
        load: () => import('./HoldsReport.js')
    },
    {
        id: 'usage',
        titleKey: 'reports.tabs.usage',
        questionKey: 'reports.home.questions.usage',
        family: 'books',
        icon: 'bi-bar-chart-line',
        load: loadUsageReport
    },
];

export const ANALYTICAL_PRESETS = [
    {
        id: 'school-year-comparison',
        titleKey: 'reports.presets.schoolYearComparison.title',
        questionKey: 'reports.presets.schoolYearComparison.question',
        descriptionKey: 'reports.presets.schoolYearComparison.description',
        query: { group_by: 'shelf', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc', compare_with: 'same_period_last_year' }
    },
    {
        id: 'collection-usage',
        titleKey: 'reports.presets.collectionUsage.title',
        questionKey: 'reports.presets.collectionUsage.question',
        descriptionKey: 'reports.presets.collectionUsage.description',
        query: { group_by: 'collection', report_period: 'last_365_days', sort_by: 'loans', direction: 'desc', columns: 'title_count,copy_count,loan_count,rotation,inactive_proportion' }
    },
    {
        id: 'author-usage',
        titleKey: 'reports.presets.authorUsage.title',
        questionKey: 'reports.presets.authorUsage.question',
        descriptionKey: 'reports.presets.authorUsage.description',
        query: { group_by: 'author', report_period: 'last_365_days', sort_by: 'loans', direction: 'desc', columns: 'title_count,copy_count,loan_count,rotation,inactive_proportion' }
    },
    {
        id: 'shelf-usage',
        titleKey: 'reports.presets.shelfUsage.title',
        questionKey: 'reports.presets.shelfUsage.question',
        descriptionKey: 'reports.presets.shelfUsage.description',
        query: { group_by: 'shelf', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc', columns: 'copy_count,loan_count,inactive_proportion' }
    },
    {
        id: 'usage',
        titleKey: 'reports.presets.usage.title',
        questionKey: 'reports.home.questions.usage',
        descriptionKey: 'reports.presets.usage.description',
        query: { group_by: 'title', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc' }
    },
    {
        id: 'most-borrowed',
        titleKey: 'reports.presets.mostBorrowed.title',
        questionKey: 'reports.home.questions.mostBorrowed',
        descriptionKey: 'reports.presets.mostBorrowed.description',
        query: { group_by: 'title', report_period: 'last_365_days', cql: 'stats.loanCount >= 1', sort_by: 'loans', direction: 'desc' }
    },
    {
        id: 'high-rotation',
        titleKey: 'reports.presets.highRotation.title',
        questionKey: 'reports.presets.highRotation.question',
        descriptionKey: 'reports.presets.highRotation.description',
        query: { group_by: 'title', report_period: 'last_365_days', sort_by: 'rotation', direction: 'desc' }
    },
    {
        id: 'scarce',
        titleKey: 'reports.presets.scarce.title',
        questionKey: 'reports.presets.scarce.question',
        descriptionKey: 'reports.presets.scarce.description',
        query: { group_by: 'title', report_period: 'last_365_days', cql: 'stats.copyCount <= 2 AND stats.loanCount >= 1', sort_by: 'rotation', direction: 'desc' }
    },
    {
        id: 'acquisition-cohort',
        titleKey: 'reports.presets.acquisitionCohort.title',
        questionKey: 'reports.presets.acquisitionCohort.question',
        descriptionKey: 'reports.presets.acquisitionCohort.description',
        acquisitionWindow: 'school_year_to_date',
        query: { group_by: 'item', report_period: 'school_year_to_date', sort_by: 'loans', direction: 'desc', columns: 'title,copy_count,loan_count' }
    },
    {
        id: 'never-borrowed',
        titleKey: 'reports.presets.neverBorrowed.title',
        questionKey: 'reports.presets.neverBorrowed.question',
        descriptionKey: 'reports.presets.neverBorrowed.description',
        query: { group_by: 'item', report_period: 'all', cql: 'stats.loanCountAll <= 0', sort_by: 'label', direction: 'asc' }
    },
    {
        id: 'low-circulation',
        titleKey: 'reports.crew.lowCirculation',
        questionKey: 'reports.presets.lowCirculation.question',
        descriptionKey: 'reports.presets.lowCirculation.description',
        query: { group_by: 'item', report_period: 'last_730_days', cql: 'stats.loanCount730d <= 2', sort_by: 'label', direction: 'asc' }
    },
    {
        id: 'damaged-old',
        titleKey: 'reports.crew.damagedOld',
        questionKey: 'reports.presets.damagedOld.question',
        descriptionKey: 'reports.presets.damagedOld.description',
        acquisitionWindow: 'older_than_three_years',
        query: { group_by: 'item', report_period: 'all', cql: 'bcd.condition == "damaged"', sort_by: 'label', direction: 'asc' }
    },
    {
        id: 'high-score',
        titleKey: 'reports.crew.highScore',
        questionKey: 'reports.presets.highScore.question',
        descriptionKey: 'reports.presets.highScore.description',
        query: { group_by: 'item', report_period: 'all', cql: 'bcd.crewScore >= 5', sort_by: 'crew_score', direction: 'desc' }
    },
    {
        id: 'never-inventoried',
        titleKey: 'reports.crew.neverInventoried',
        questionKey: 'reports.presets.neverInventoried.question',
        descriptionKey: 'reports.presets.neverInventoried.description',
        acquisitionWindow: 'not_inventoried_365_days',
        query: { group_by: 'item', report_period: 'all', cql: 'bcd.missingLastInventoried = true', sort_by: 'label', direction: 'asc' }
    },
    {
        id: 'duplicate-low-demand',
        titleKey: 'reports.crew.duplicateLowDemand',
        questionKey: 'reports.presets.duplicateLowDemand.question',
        descriptionKey: 'reports.presets.duplicateLowDemand.description',
        query: { group_by: 'title', report_period: 'last_730_days', cql: 'stats.copyCount >= 3 AND stats.rotation730d <= 1.999999', sort_by: 'rotation', direction: 'asc' }
    }
];


export function buildPresetQuery(preset, settings = {}, observedDate = new Date()) {
    const query = { ...preset.query };
    const addCqlClause = clause => {
        query.cql = [query.cql, clause].filter(Boolean).join(' AND ');
    };
    const formatDate = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    const subtractDays = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() - days);
    const subtractYears = (date, years) => {
        const result = new Date(date.getFullYear() - years, date.getMonth(), date.getDate());
        if (result.getMonth() !== date.getMonth()) result.setDate(0);
        return result;
    };
    if (preset.acquisitionWindow === 'older_than_three_years') {
        addCqlClause(`bcd.acquired <= "${formatDate(subtractDays(subtractYears(observedDate, 3), 1))}"`);
        return query;
    }
    if (preset.acquisitionWindow === 'not_inventoried_365_days') {
        addCqlClause(`bcd.acquired <= "${formatDate(subtractDays(observedDate, 366))}"`);
        return query;
    }
    if (preset.acquisitionWindow !== 'school_year_to_date') return query;

    const configuredMonth = Number(settings.academic_year_start_month);
    const startMonth = Number.isInteger(configuredMonth) && configuredMonth >= 1 && configuredMonth <= 12
        ? configuredMonth : 9;
    const schoolYear = observedDate.getFullYear()
        - (observedDate.getMonth() + 1 < startMonth ? 1 : 0);
    addCqlClause(`bcd.acquired within "${schoolYear}-${String(startMonth).padStart(2, '0')}-01 ${formatDate(observedDate)}"`);
    return query;
}
