/** Emit standard CQL 1.2 expressions from the usage report's filter controls. */
const FILTER_INDEX = {
    shelf: 'bcd.shelf', medium_type: 'dc.type', level: 'bcd.level',
    target_audience: 'bcd.targetAudience', author: 'dc.creator', collection: 'bcd.collection',
    reader_age: 'bcd.readerAge',
};
const CASE_INSENSITIVE_FILTER_FIELDS = new Set([
    'shelf', 'medium_type', 'level', 'target_audience', 'author', 'collection',
]);
const ADVANCED_INDEX = {
    publication_year_min: ['dc.date', '>='], publication_year_max: ['dc.date', '<='],
    copy_count_min: ['stats.copyCount', '>='], copy_count_max: ['stats.copyCount', '<='],
    loan_count_min: ['stats.loanCount', '>='], loan_count_max: ['stats.loanCount', '<='],
    loan_count_730d_min: ['stats.loanCount730d', '>='], loan_count_730d_max: ['stats.loanCount730d', '<='],
    loan_count_all_min: ['stats.loanCountAll', '>='], loan_count_all_max: ['stats.loanCountAll', '<='],
    rotation_730d_min: ['stats.rotation730d', '>='], rotation_730d_max: ['stats.rotation730d', '<='],
    rotation_min: ['stats.rotation', '>='], rotation_max: ['stats.rotation', '<='],
    loan_share_min: ['stats.loanShare', '>='], loan_share_max: ['stats.loanShare', '<='],
    holdings_share_min: ['stats.holdingsShare', '>='], holdings_share_max: ['stats.holdingsShare', '<='],
    inactive_proportion_min: ['stats.inactiveProportion', '>='], inactive_proportion_max: ['stats.inactiveProportion', '<='],
    crew_score_min: ['bcd.crewScore', '>='], crew_score_max: ['bcd.crewScore', '<='],
    acquired_from: ['bcd.acquired', '>='], acquired_to: ['bcd.acquired', '<='],
};
const ADVANCED_RANGE_PARTNERS = {
    publication_year_min: 'publication_year_max',
    copy_count_min: 'copy_count_max',
    loan_count_min: 'loan_count_max',
    loan_count_730d_min: 'loan_count_730d_max',
    loan_count_all_min: 'loan_count_all_max',
    rotation_730d_min: 'rotation_730d_max',
    rotation_min: 'rotation_max',
    loan_share_min: 'loan_share_max',
    holdings_share_min: 'holdings_share_max',
    inactive_proportion_min: 'inactive_proportion_max',
    crew_score_min: 'crew_score_max',
    acquired_from: 'acquired_to',
};
const MISSING_FIELDS = {
    include_missing_publication_year: 'bcd.missingPublicationYear',
    include_missing_acquisition_date: 'bcd.missingAcquisitionDate',
    only_missing_last_inventoried_at: 'bcd.missingLastInventoried',
};
const SORT_INDEX = {
    label: 'cql.serverChoice', copies: 'stats.copyCount', loans: 'stats.loanCount',
    rotation: 'stats.rotation', loan_share: 'stats.loanShare',
    holdings_share: 'stats.holdingsShare', inactive_proportion: 'stats.inactiveProportion',
    crew_score: 'bcd.crewScore',
};
const quote = value => JSON.stringify(String(value));
const isOmitted = (index, omitField, groupBy, comparisonMode) => {
    const unavailableIndexes = [];
    if (groupBy !== 'item') unavailableIndexes.push('bcd.crewscore');
    if (comparisonMode !== 'none') {
        unavailableIndexes.push(
            'stats.loancount',
            'stats.rotation',
            'stats.loanshare',
            'stats.holdingsshare',
            'stats.inactiveproportion',
        );
    }
    if (unavailableIndexes.includes(index.toLowerCase())) return true;
    if (!omitField) return false;
    const fieldIndexes = {
        publication_year: ['dc.date', 'bcd.missingPublicationYear'],
        acquisition_year: ['bcd.acquired', 'bcd.missingAcquisitionDate'],
        last_inventory: ['bcd.missingLastInventoried'],
        language: ['dc.language'], condition: ['bcd.condition'],
        shelf: ['bcd.shelf'], medium_type: ['dc.type'], level: ['bcd.level'],
        target_audience: ['bcd.targetAudience'], author: ['dc.creator'], collection: ['bcd.collection'],
        reader_age: ['bcd.readerAge'], crew_score: ['bcd.crewScore'],
    };
    const metricFields = {
        copy_count: ['stats.copyCount'], loan_count: ['stats.loanCount'],
        loan_count_730d: ['stats.loanCount730d'], loan_count_all: ['stats.loanCountAll'],
        rotation_730d: ['stats.rotation730d'], rotation: ['stats.rotation'],
        loan_share: ['stats.loanShare'], holdings_share: ['stats.holdingsShare'],
        inactive_proportion: ['stats.inactiveProportion'],
    };
    return [...(fieldIndexes[omitField] || []), ...(metricFields[omitField] || [])].includes(index);
};

export function buildUsageCql({
    filters = {}, excludeFilters = {}, advanced = {}, search = '', searchMode = 'any',
    titleSearch = '', barcodeConstraints = [], searchAnyGroups = [],
    searchFieldsAny = {}, searchFieldsAnyGroups = [], searchFieldsAll = {},
    searchFieldConditions = [],
    searchFieldsEqual = {}, searchFieldsExact = {}, searchFieldsNone = {},
    searchFieldsExactNone = {},
    notEqualConstraints = [], searchFieldIndexes = {}, strictBounds = {},
    searchFieldOptions = {}, filterLabels = {}, omitField = null, sortBy = null,
    groupBy = 'item', comparisonMode = 'none',
    direction = 'asc',
} = {}) {
    const clauses = [];
    const rangedClauses = new Map();
    const exclusionClauses = [];
    const exactExclusionClauses = [];
    const exactGroups = new Set();
    const addClause = (index, relation, values, clause) => {
        const canonicalRelation = relation.split('/', 1)[0] === 'exact'
            ? '==' : relation.split('/', 1)[0];
        if (canonicalRelation === '==') {
            const modifier = relation.includes('/ignorecase') ? '/ignorecase' : '';
            const key = `${index}\u0000${modifier}\u0000${JSON.stringify([...values].sort())}`;
            if (exactGroups.has(key)) return;
            exactGroups.add(key);
        }
        clauses.push(clause);
    };
    const addValues = (index, values, relation = '==') => {
        const unique = [...new Set((values || [])
            .filter(value => value != null && value !== '')
            .map(String))];
        if (unique.length && !isOmitted(index, omitField, groupBy, comparisonMode)) {
            const clause = unique.length === 1
                ? `${index} ${relation} ${quote(unique[0])}`
                : `(${unique.map(value => `${index} ${relation} ${quote(value)}`).join(' OR ')})`;
            addClause(index, relation, unique, clause);
        }
    };
    Object.entries(FILTER_INDEX).forEach(([field, index]) => {
        const values = (filters[field] || []).map(value => filterLabels[field]?.[value] ?? value);
        addValues(
            index,
            values,
            CASE_INSENSITIVE_FILTER_FIELDS.has(field) ? '==/ignorecase' : '==',
        );
    });
    const exclusionIndexes = { ...FILTER_INDEX, language: 'dc.language', condition: 'bcd.condition' };
    Object.entries(excludeFilters).forEach(([field, values]) => {
        const index = exclusionIndexes[field];
        const unique = [...new Set((values || []).map(String).filter(Boolean))];
        if (index && unique.length) {
            unique.forEach(value => exclusionClauses.push(`${index} == ${quote(value)}`));
        }
    });
    addValues(
        'dc.language',
        omitField === 'language' ? [] : [advanced.language],
        '==/ignorecase',
    );
    addValues(
        'bcd.condition',
        omitField === 'condition' ? [] : [advanced.condition],
        '==/ignorecase',
    );
    const pairedRangeFields = new Set();
    const addRangeClause = (index, clause) => {
        if (!rangedClauses.has(index)) {
            rangedClauses.set(index, []);
            clauses.push({ rangeIndex: index });
        }
        rangedClauses.get(index).push(clause);
    };
    Object.entries(ADVANCED_INDEX).forEach(([field, [index, relation]]) => {
        if (pairedRangeFields.has(field)) return;
        const partner = ADVANCED_RANGE_PARTNERS[field];
        const [partnerIndex] = ADVANCED_INDEX[partner] || [];
        const hasValue = value => value !== '' && value != null;
        const canUseWithin = partner && partnerIndex === index
            && hasValue(advanced[field]) && hasValue(advanced[partner])
            && !strictBounds[field] && !strictBounds[partner];
        if (canUseWithin && !isOmitted(index, omitField, groupBy, comparisonMode)) {
            const clause = `${index} within ${quote(`${advanced[field]} ${advanced[partner]}`)}`;
            if (index === 'dc.date' || index === 'bcd.acquired') addRangeClause(index, clause);
            else clauses.push(clause);
            pairedRangeFields.add(partner);
        } else {
            if (hasValue(advanced[field]) && !isOmitted(index, omitField, groupBy, comparisonMode)) {
                const effectiveRelation = strictBounds[field]
                    ? relation === '>=' ? '>' : relation === '<=' ? '<' : relation
                    : relation;
                const clause = `${index} ${effectiveRelation} ${quote(advanced[field])}`;
                if (index === 'dc.date' || index === 'bcd.acquired') addRangeClause(index, clause);
                else clauses.push(clause);
            }
            if (partner && hasValue(advanced[partner]) && !isOmitted(index, omitField, groupBy, comparisonMode)) {
                const [, partnerRelation] = ADVANCED_INDEX[partner];
                const effectiveRelation = strictBounds[partner]
                    ? partnerRelation === '>=' ? '>' : partnerRelation === '<=' ? '<' : partnerRelation
                    : partnerRelation;
                const clause = `${index} ${effectiveRelation} ${quote(advanced[partner])}`;
                if (index === 'dc.date' || index === 'bcd.acquired') addRangeClause(index, clause);
                else clauses.push(clause);
                pairedRangeFields.add(partner);
            }
        }
    });
    clauses.forEach((clause, position) => {
        if (typeof clause === 'string') return;
        const range = rangedClauses.get(clause.rangeIndex) || [];
        const missingField = clause.rangeIndex === 'dc.date'
            ? 'include_missing_publication_year'
            : 'include_missing_acquisition_date';
        const missingIndex = clause.rangeIndex === 'dc.date'
            ? 'bcd.missingPublicationYear'
            : 'bcd.missingAcquisitionDate';
        const rangeClause = range.join(' AND ');
        clauses[position] = advanced[missingField]
            ? `(${rangeClause} OR ${missingIndex} = "true")`
            : rangeClause;
    });
    Object.entries(MISSING_FIELDS).forEach(([field, index]) => {
        const rangeIndex = field === 'include_missing_publication_year'
            ? 'dc.date'
            : field === 'include_missing_acquisition_date' ? 'bcd.acquired' : null;
        if (
            advanced[field]
            && !(rangeIndex && rangedClauses.has(rangeIndex))
            && !isOmitted(index, omitField, groupBy, comparisonMode)
        ) clauses.push(`${index} = "true"`);
    });
    if (titleSearch?.trim()) clauses.push(`dc.title all ${quote(titleSearch.trim())}`);
    const addSearchFieldClauses = (fields, relation) => {
        Object.entries(fields).forEach(([key, values]) => {
            const index = key === '*' ? 'cql.serverChoice' : searchFieldIndexes[key];
            if (!index || (relation !== '<>' && (
                (omitField && searchFieldOptions[key] === omitField)
                || isOmitted(index, omitField, groupBy, comparisonMode)
            ))) return;
            const uniqueValues = [...new Set((values || []).map(String).filter(Boolean))];
            if (relation === '<>') {
                uniqueValues.forEach(value => clauses.push(`${index} <> ${quote(value)}`));
            } else {
                const fieldClauses = uniqueValues
                    .map(value => `${index} ${relation} ${quote(value)}`);
                if (!fieldClauses.length) return;
                const clause = fieldClauses.length === 1
                    ? fieldClauses[0]
                    : `(${fieldClauses.join(' OR ')})`;
                addClause(index, relation, uniqueValues, clause);
            }
        });
    };
    addSearchFieldClauses(searchFieldsAny, 'any');
    searchAnyGroups.forEach(group => {
        const relation = ['any', 'all', 'exact'].includes(group?.relation)
            ? group.relation
            : '=';
        const terms = [...new Set((group?.values || []).map(String).filter(Boolean))]
            .map(value => `cql.serverChoice ${relation} ${quote(value)}`);
        if (terms.length) clauses.push(terms.length === 1 ? terms[0] : `(${terms.join(' OR ')})`);
    });
    searchFieldsAnyGroups.forEach(group => {
        const terms = Object.entries(group || {}).flatMap(([key, values]) => {
            const index = key === '*' ? 'cql.serverChoice' : searchFieldIndexes[key];
            if (!index || isOmitted(index, omitField, groupBy, comparisonMode)) return [];
            return [...new Set((values || []).map(String).filter(Boolean))]
                .map(value => `${index} any ${quote(value)}`);
        });
        if (terms.length) clauses.push(terms.length === 1 ? terms[0] : `(${terms.join(' OR ')})`);
    });
    addSearchFieldClauses(searchFieldsAll, 'all');
    searchFieldConditions.forEach(({ field, relation, values = [] }) => {
        const index = field === 'publication_year'
            ? 'dc.date'
            : field === '*' ? 'cql.serverChoice' : searchFieldIndexes[field];
        if (!index || isOmitted(index, omitField, groupBy, comparisonMode)) return;
        const uniqueValues = [...new Set(values.map(String).filter(Boolean))];
        if (!uniqueValues.length) return;
        const fieldClauses = uniqueValues.map(value => relation === 'year'
            ? `${index} = ${value}`
            : `${index} ${relation} ${quote(value)}`);
        clauses.push(fieldClauses.length === 1
            ? fieldClauses[0]
            : `(${fieldClauses.join(' OR ')})`);
    });
    addSearchFieldClauses(searchFieldsEqual, '=');
    addSearchFieldClauses(searchFieldsExact, 'exact');
    addSearchFieldClauses(searchFieldsNone, '<>');
    Object.entries(searchFieldsExactNone).forEach(([key, values]) => {
        const index = key === '*' ? 'cql.serverChoice' : searchFieldIndexes[key];
        if (!index || isOmitted(index, omitField, groupBy, comparisonMode)) return;
        [...new Set((values || []).map(String).filter(Boolean))]
            .forEach(value => exactExclusionClauses.push(`${index} == ${quote(value)}`));
    });
    notEqualConstraints.forEach(({ index, values }) => {
        if (isOmitted(index, omitField, groupBy, comparisonMode)) return;
        [...new Set((values || []).map(String).filter(Boolean))]
            .forEach(value => clauses.push(`${index} <> ${quote(value)}`));
    });
    const trimmedSearch = String(search || '').trim();
    if (trimmedSearch && !isOmitted('cql.serverChoice', omitField, groupBy, comparisonMode)) {
        const searchClause = searchMode === 'lines'
            ? trimmedSearch.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
                .map(line => `cql.serverChoice any ${quote(line)}`).join('\nOR ')
            : `cql.serverChoice ${searchMode === 'all' ? 'all' : 'any'} ${quote(trimmedSearch)}`;
        const hasBarcodeClause = barcodeConstraints.some(group => group.length) && !isOmitted('bcd.barcode', omitField);
        clauses.push(searchMode === 'all' || (!clauses.length && !hasBarcodeClause)
            ? searchClause
            : `(${searchClause})`);
    }
    if (!isOmitted('bcd.barcode', omitField, groupBy, comparisonMode)) {
        barcodeConstraints.forEach(values => {
            const unique = [...new Set((values || []).map(String).filter(Boolean))];
            if (unique.length) clauses.push(unique.length === 1
                ? `bcd.barcode = ${quote(unique[0])}`
                : `bcd.barcode any ${quote(unique.join(' '))}`);
        });
    }
    const positiveQuery = clauses.length > 1
        ? `(${clauses.join(' AND ')})`
        : clauses[0] || '';
    const query = (exclusionClauses.length || exactExclusionClauses.length) && positiveQuery
        ? `${positiveQuery}${[
            ...exclusionClauses,
            ...exactExclusionClauses,
        ].map(clause => ` NOT ${clause}`).join('')}`
        : [
            ...clauses,
            ...exclusionClauses.map(clause => clause.replace(' == ', ' <> ')),
            ...exactExclusionClauses.map(clause => clause.replace(' == ', ' <> ')),
        ].join(' AND ');
    const sortIndex = SORT_INDEX[sortBy];
    const sortClause = query && sortIndex
        ? `sortBy ${sortIndex}/sort.${direction === 'desc' ? 'descending' : 'ascending'}`
        : '';
    return [query, sortClause].filter(Boolean).join(' ');
}
