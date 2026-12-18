export const DEFAULT_CATALOG_FILTERS = Object.freeze({
    availability: 'all',
    level: '',
    language: '',
    medium_type: '',
    title: '',
    subtitle: '',
    author: '',
    contributor: '',
    publisher: '',
    subject: '',
    target_audience: '',
    collection: '',
    binding_type: '',
    dewey_number: '',
    series_number: '',
    status: '',
    condition: '',
    loanable: '',
    acquired_after: '',
    acquired_before: '',
    publication_year_min: '',
    publication_year_max: '',
});

export const CATALOG_NOTICE_TEXT_FILTERS = Object.freeze([
    { key: 'title', index: 'dc.title', labelKey: 'catalog.cql.fields.title' },
    { key: 'subtitle', index: 'dc.subtitle', labelKey: 'catalog.cql.fields.subtitle' },
    { key: 'author', index: 'dc.creator', labelKey: 'catalog.cql.fields.creator', suggestions: true },
    { key: 'contributor', index: 'dc.contributor', labelKey: 'catalog.cql.fields.contributor', suggestions: true },
    { key: 'publisher', index: 'dc.publisher', labelKey: 'catalog.cql.fields.publisher', suggestions: true },
    { key: 'subject', index: 'dc.subject', labelKey: 'catalog.cql.fields.subject', suggestions: true },
    { key: 'target_audience', index: 'bcd.targetAudience', labelKey: 'catalog.cql.fields.targetAudience', suggestions: true },
    { key: 'collection', index: 'bcd.collection', labelKey: 'catalog.cql.fields.collection', suggestions: true },
    { key: 'binding_type', index: 'bcd.bindingType', labelKey: 'catalog.cql.fields.bindingType', suggestions: true },
    { key: 'dewey_number', index: 'bcd.deweyNumber', labelKey: 'catalog.cql.fields.deweyNumber', suggestions: true },
    { key: 'series_number', index: 'bcd.seriesNumber', labelKey: 'catalog.cql.fields.seriesNumber' },
]);

const quote = value => JSON.stringify(String(value));
const hasExplicitCqlClause = (query, knownFields = []) => {
    const fieldPattern = knownFields
        .map(field => field.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
        .sort((left, right) => right.length - left.length)
        .join('|');
    const relationPattern = '(?:==|<>|>=|<=|=|>|<|all\\b|any\\b|exact\\b|within\\b)';
    const pattern = fieldPattern
        ? `(?:^|[^\\w.])(?:${fieldPattern})\\s*${relationPattern}`
        : `(?:^|[\\s(])(?:dc|bcd|cql|stats)\\.[\\w.]+\\s*${relationPattern}`;
    return new RegExp(pattern, 'i').test(query);
};

function filterClauses(filters = {}) {
    const availability = filters.availability;
    const availabilityClause = availability && availability !== 'all'
        ? `bcd.availability == ${quote(availability)}`
        : '';

    const itemClauses = [];
    if (filters.status) itemClauses.push(`bcd.status == ${quote(filters.status)}`);
    if (filters.condition) itemClauses.push(`bcd.condition == ${quote(filters.condition)}`);
    if (filters.loanable) itemClauses.push(`bcd.loanable == ${quote(filters.loanable)}`);
    if (filters.acquired_after) {
        itemClauses.push(`bcd.acquired >= ${quote(filters.acquired_after)}`);
    }
    if (filters.acquired_before) {
        itemClauses.push(`bcd.acquired < ${quote(filters.acquired_before)}`);
    }

    const recordClauses = [];
    if (filters.medium_type) recordClauses.push(`dc.type == ${quote(filters.medium_type)}`);
    if (filters.level) recordClauses.push(`bcd.level == ${quote(filters.level)}`);
    if (filters.language) recordClauses.push(`dc.language == ${quote(filters.language)}`);
    for (const { key, index } of CATALOG_NOTICE_TEXT_FILTERS) {
        const value = String(filters[key] || '').trim();
        if (value) recordClauses.push(`${index} all ${quote(value)}`);
    }
    for (const [filter, relation] of [
        ['publication_year_min', '>='],
        ['publication_year_max', '<='],
    ]) {
        if (!filters[filter]) continue;
        const year = Number(filters[filter]);
        if (!Number.isInteger(year)) {
            throw new Error('Publication year filters must be whole numbers.');
        }
        recordClauses.push(`dc.date ${relation} ${year}`);
    }

    return [
        availabilityClause,
        itemClauses.length ? `(${itemClauses.join(' AND ')})` : '',
        recordClauses.length ? `(${recordClauses.join(' AND ')})` : '',
    ].filter(Boolean);
}

export function buildCatalogCql(query, filters = {}, options = {}) {
    const clauses = filterClauses(filters);
    const trimmedQuery = String(query || '').trim();
    if (trimmedQuery && clauses.length) {
        const explicitCql = hasExplicitCqlClause(trimmedQuery, options.knownFields);
        const matchingPrefix = (options.barcodePrefixes || [])
            .filter(prefix => prefix && trimmedQuery.startsWith(prefix))
            .sort((left, right) => right.length - left.length)
            .find(prefix => {
                const suffix = trimmedQuery.slice(prefix.length);
                return suffix.length > 0 && /^[a-z0-9]+$/i.test(suffix);
            });
        if (!explicitCql && matchingPrefix) {
            clauses.unshift(`bcd.barcode exact ${quote(trimmedQuery)}`);
        } else if (!explicitCql) {
            clauses.unshift(`cql.serverChoice all ${quote(trimmedQuery)}`);
        } else {
            clauses.unshift(`(${trimmedQuery})`);
        }
    }
    else if (trimmedQuery) return trimmedQuery;
    return clauses.join(' AND ');
}

function hasTopLevelOr(query) {
    let depth = 0;
    let quoted = false;
    let escaped = false;

    for (let index = 0; index < query.length; index += 1) {
        const character = query[index];
        if (quoted) {
            if (escaped) escaped = false;
            else if (character === '\\') escaped = true;
            else if (character === '"') quoted = false;
            continue;
        }
        if (character === '"') quoted = true;
        else if (character === '(') depth += 1;
        else if (character === ')') depth -= 1;
        else if (
            depth === 0
            && query.slice(index, index + 2).toUpperCase() === 'OR'
            && (index === 0 || !/[\w]/.test(query[index - 1]))
            && (index + 2 === query.length || !/[\w]/.test(query[index + 2]))
        ) {
            return true;
        }
    }
    return false;
}

function splitTopLevelAnd(query) {
    const parts = [];
    let start = 0;
    let depth = 0;
    let quoted = false;
    let escaped = false;

    for (let index = 0; index < query.length; index += 1) {
        const character = query[index];
        if (quoted) {
            if (escaped) escaped = false;
            else if (character === '\\') escaped = true;
            else if (character === '"') quoted = false;
            continue;
        }
        if (character === '"') {
            quoted = true;
            continue;
        }
        if (character === '(') depth += 1;
        else if (character === ')') depth -= 1;
        else if (
            depth === 0
            && query.slice(index, index + 3).toUpperCase() === 'AND'
            && (index === 0 || !/[\w]/.test(query[index - 1]))
            && (index + 3 === query.length || !/[\w]/.test(query[index + 3]))
        ) {
            parts.push(query.slice(start, index).trim());
            start = index + 3;
            index += 2;
        }
    }

    parts.push(query.slice(start).trim());
    return parts.filter(Boolean);
}

function unwrap(query) {
    const value = query.trim();
    if (!value.startsWith('(') || !value.endsWith(')')) return value;
    let depth = 0;
    let quoted = false;
    let escaped = false;
    for (let index = 0; index < value.length; index += 1) {
        const character = value[index];
        if (quoted) {
            if (escaped) escaped = false;
            else if (character === '\\') escaped = true;
            else if (character === '"') quoted = false;
            continue;
        }
        if (character === '"') quoted = true;
        else if (character === '(') depth += 1;
        else if (character === ')') {
            depth -= 1;
            if (depth === 0 && index < value.length - 1) return value;
        }
    }
    return depth === 0 ? value.slice(1, -1).trim() : value;
}

function parseFilterTerm(query, filters) {
    const match = query.match(
        /^((?:dc|bcd)\.[\w.]+)\s+(all|==|>=|<=|>|<)\s+("(?:\\.|[^"\\])*"|-?\d+)$/i
    );
    if (!match) return false;

    const [, index, relation, rawValue] = match;
    let value;
    if (rawValue.startsWith('"')) {
        try {
            value = JSON.parse(rawValue);
        } catch {
            return false;
        }
    } else {
        value = rawValue;
    }

    const field = index.toLowerCase();
    if (field === 'bcd.availability' && relation === '==' && ['available', 'borrowed', 'reserved'].includes(value)) {
        if (filters.availability !== 'all') return false;
        filters.availability = value;
    } else if (field === 'bcd.status' && relation === '==') {
        if (filters.status) return false;
        filters.status = value;
    } else if (field === 'bcd.condition' && relation === '==') {
        if (filters.condition) return false;
        filters.condition = value;
    } else if (field === 'bcd.loanable' && relation === '==' && ['true', 'false'].includes(value)) {
        if (filters.loanable) return false;
        filters.loanable = value;
    } else if (field === 'dc.type' && relation === '==') {
        if (filters.medium_type) return false;
        filters.medium_type = value;
    } else if (field === 'bcd.level' && relation === '==') {
        if (filters.level) return false;
        filters.level = value;
    } else if (field === 'dc.language' && relation === '==') {
        if (filters.language) return false;
        filters.language = value;
    }
    else if (relation === 'all') {
        const textFilter = CATALOG_NOTICE_TEXT_FILTERS.find(item => item.index.toLowerCase() === field);
        if (!textFilter || filters[textFilter.key]) return false;
        filters[textFilter.key] = value;
    }
    else if (field === 'bcd.acquired' && relation === '>=' && !filters.acquired_after) filters.acquired_after = value;
    else if (field === 'bcd.acquired' && relation === '<' && !filters.acquired_before) filters.acquired_before = value;
    else if (field === 'dc.date' && relation === '>=' && !filters.publication_year_min) filters.publication_year_min = value;
    else if (field === 'dc.date' && relation === '<=' && !filters.publication_year_max) filters.publication_year_max = value;
    else return false;
    return true;
}

export function parseCatalogCqlState(query) {
    const filters = { ...DEFAULT_CATALOG_FILTERS };
    const remaining = [];
    const source = String(query || '');

    if (hasTopLevelOr(source)) {
        return { query: source.trim(), filters };
    }

    const parts = splitTopLevelAnd(source).map(part => {
        const terms = splitTopLevelAnd(unwrap(part));
        const parsedTerms = terms.map(term => {
            const parsed = { ...DEFAULT_CATALOG_FILTERS };
            if (!parseFilterTerm(term, parsed)) return null;
            const field = Object.keys(DEFAULT_CATALOG_FILTERS).find(key => (
                parsed[key] !== DEFAULT_CATALOG_FILTERS[key]
            ));
            return field ? { field, value: parsed[field] } : null;
        });
        return { part, terms, parsedTerms };
    });
    const counts = new Map();
    parts.forEach(({ parsedTerms }) => parsedTerms.forEach(parsed => {
        if (parsed) counts.set(parsed.field, (counts.get(parsed.field) || 0) + 1);
    }));

    for (const { part, terms, parsedTerms } of parts) {
        if (
            terms.length
            && parsedTerms.every(parsed => parsed && counts.get(parsed.field) === 1)
        ) {
            parsedTerms.forEach(({ field, value }) => { filters[field] = value; });
        } else {
            remaining.push(part);
        }
    }

    return {
        query: remaining.join(' AND '),
        filters,
    };
}
