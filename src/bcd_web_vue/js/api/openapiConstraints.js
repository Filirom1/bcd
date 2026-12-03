import { apiClient } from './client.js';

let cachedOpenApiPromise = null;

export class RequestConstraintError extends Error {
    constructor(code, message) {
        super(message);
        this.name = 'RequestConstraintError';
        this.code = code;
    }
}

/** Load and cache FastAPI's OpenAPI contract for this application session. */
export function loadOpenApiDocument(client = apiClient) {
    if (!cachedOpenApiPromise) {
        const request = client.get('/openapi.json', {}, { skipGlobalLoading: true });
        cachedOpenApiPromise = Promise.resolve(request).then(document => {
            if (!document || typeof document !== 'object' || !document.paths) {
                throw new RequestConstraintError(
                    'schema_unavailable',
                    'The API did not return a valid OpenAPI document.'
                );
            }
            return document;
        }).catch(error => {
            cachedOpenApiPromise = null;
            throw error;
        });
    }
    return cachedOpenApiPromise;
}

/** Clear the session cache; exported for isolated tests and explicit retries. */
export function resetOpenApiDocumentCache() {
    cachedOpenApiPromise = null;
}

function normalizePath(path) {
    const withoutQuery = String(path).split(/[?#]/, 1)[0] || '/';
    const leadingSlash = withoutQuery.startsWith('/') ? withoutQuery : `/${withoutQuery}`;
    return leadingSlash.length > 1 ? leadingSlash.replace(/\/+$/, '') : leadingSlash;
}

function openApiRequestPath(endpoint, basePath) {
    let path = String(endpoint);
    if (/^https?:\/\//i.test(path)) {
        path = new URL(path).pathname;
    }
    path = normalizePath(path);
    const prefix = normalizePath(basePath || '');
    if (prefix !== '/' && path !== prefix && !path.startsWith(`${prefix}/`)) {
        path = normalizePath(`${prefix}/${path.replace(/^\/+/, '')}`);
    }
    return path;
}

function pathMatches(template, requested) {
    const templateParts = normalizePath(template).split('/').filter(Boolean);
    const requestedParts = normalizePath(requested).split('/').filter(Boolean);
    return templateParts.length === requestedParts.length
        && templateParts.every((part, index) => (
            /^\{[^/]+\}$/.test(part) || part === requestedParts[index]
        ));
}

function findOperation(document, method, endpoint, basePath = '/api/v1') {
    const requestedPath = openApiRequestPath(endpoint, basePath);
    const methodKey = String(method).toLowerCase();
    const matchedPath = Object.keys(document?.paths || {}).find(path => pathMatches(path, requestedPath));
    const operation = matchedPath && document.paths[matchedPath]?.[methodKey];
    if (!operation) {
        throw new RequestConstraintError(
            'operation_unavailable',
            `OpenAPI operation ${methodKey.toUpperCase()} ${requestedPath} was not found.`
        );
    }

    const content = operation.requestBody?.content || {};
    const jsonMediaType = Object.keys(content).find(type => (
        type.toLowerCase() === 'application/json'
        || type.toLowerCase().endsWith('+json')
    ));
    const schema = jsonMediaType && content[jsonMediaType]?.schema;
    return { path: matchedPath, operation, schema: schema || null };
}

function referencedSchema(schema, document, seen = new Set()) {
    if (!schema || typeof schema !== 'object' || !schema.$ref) return schema || {};
    const ref = schema.$ref;
    const prefix = '#/components/schemas/';
    if (!ref.startsWith(prefix)) {
        throw new RequestConstraintError('schema_unavailable', `Unsupported OpenAPI reference: ${ref}`);
    }
    const name = ref.slice(prefix.length).split('/').map(decodeURIComponent).join('/');
    if (seen.has(name)) return {};
    const target = document?.components?.schemas?.[name];
    if (!target) {
        throw new RequestConstraintError('schema_unavailable', `OpenAPI schema reference ${ref} was not found.`);
    }
    const nextSeen = new Set(seen);
    nextSeen.add(name);
    const resolved = referencedSchema(target, document, nextSeen);
    const siblings = Object.fromEntries(Object.entries(schema).filter(([key]) => key !== '$ref'));
    return { ...resolved, ...siblings };
}

function isNullSchema(schema, document, seen = new Set()) {
    const resolved = referencedSchema(schema, document, seen);
    return resolved.type === 'null'
        || (Array.isArray(resolved.type) && resolved.type.every(type => type === 'null'));
}

function isStringSchema(schema, document, seen = new Set()) {
    const resolved = referencedSchema(schema, document, seen);
    if (resolved.type === 'string' || resolved.type?.includes?.('string')) return true;
    if (typeof resolved.const === 'string') return true;
    if (Array.isArray(resolved.enum) && resolved.enum.some(value => typeof value === 'string')) return true;
    return ['allOf', 'anyOf', 'oneOf'].some(key => (
        (resolved[key] || []).some(branch => isStringSchema(branch, document, seen))
    ));
}

function stringMaxLength(schema, document, seen = new Set()) {
    const resolved = referencedSchema(schema, document, seen);
    const conjunctive = [];
    if (Number.isInteger(resolved.maxLength) && resolved.maxLength >= 0) {
        conjunctive.push(resolved.maxLength);
    }
    for (const branch of resolved.allOf || []) {
        const maximum = stringMaxLength(branch, document, seen);
        if (maximum !== null) conjunctive.push(maximum);
    }

    const alternatives = (resolved.anyOf || resolved.oneOf || []).filter(branch => (
        !isNullSchema(branch, document, seen) && isStringSchema(branch, document, seen)
    ));
    if (alternatives.length) {
        const branchLimits = alternatives.map(branch => stringMaxLength(branch, document, seen));
        if (branchLimits.some(maximum => maximum === null)) return null;
        conjunctive.push(Math.max(...branchLimits));
    }

    return conjunctive.length ? Math.min(...conjunctive) : null;
}

function childSchemas(schema, token, document, seen = new Set()) {
    const resolved = referencedSchema(schema, document, seen);
    const matches = [];
    if (token === '[]') {
        if (resolved.items) matches.push(resolved.items);
    } else if (resolved.properties?.[token]) {
        matches.push(resolved.properties[token]);
    }
    for (const key of ['allOf', 'anyOf', 'oneOf']) {
        for (const branch of resolved[key] || []) {
            matches.push(...childSchemas(branch, token, document, seen));
        }
    }
    return matches;
}

function fieldSchema(schema, fieldPath, document) {
    const tokens = String(fieldPath).replace(/\[\]/g, '.[]').split('.').filter(Boolean);
    let schemas = [schema];
    for (const token of tokens) {
        schemas = schemas.flatMap(current => childSchemas(current, token, document));
        if (!schemas.length) return [];
    }
    return schemas;
}

/** Return a field's effective maxLength, or null when it is not bounded. */
export function getMaxLengthForField(
    document,
    method,
    endpoint,
    fieldPath,
    basePath = '/api/v1'
) {
    const { operation, schema } = findOperation(document, method, endpoint, basePath);
    const queryMatch = String(fieldPath).match(/^query\.([^.]+)$/);
    const properties = queryMatch
        ? (operation.parameters || [])
            .filter(parameter => parameter.in === 'query' && parameter.name === queryMatch[1])
            .map(parameter => parameter.schema)
        : (schema ? fieldSchema(schema, fieldPath, document) : []);
    const candidates = properties
        .map(property => stringMaxLength(property, document))
        .filter(maximum => maximum !== null);
    return candidates.length ? Math.max(...candidates) : null;
}

function stringLength(value) {
    return Array.from(value).length;
}

function applicableSchema(schema, value, document) {
    const resolved = referencedSchema(schema, document);
    const alternatives = resolved.anyOf || resolved.oneOf;
    if (!alternatives) return resolved;
    if (value === null) return null;
    const matching = alternatives.filter(branch => {
        if (isNullSchema(branch, document)) return false;
        const candidate = referencedSchema(branch, document);
        if (Array.isArray(value)) return candidate.type === 'array' || Boolean(candidate.items);
        if (typeof value === 'string') return isStringSchema(candidate, document);
        if (typeof value === 'object') return candidate.type === 'object' || Boolean(candidate.properties);
        return candidate.type === typeof value;
    });
    return matching.length ? matching[0] : resolved;
}

function validateSchema(schema, value, path, document, errors, seen = new Set()) {
    if (value === null || value === undefined) return;
    const resolved = referencedSchema(schema, document, seen);
    const applicable = applicableSchema(resolved, value, document);
    if (!applicable) return;

    if (typeof value === 'string') {
        const maximum = stringMaxLength(applicable, document);
        const actual = stringLength(value);
        if (maximum !== null && actual > maximum) {
            errors.push({ fieldPath: path, code: 'max_length', maximum, actual });
        }
        return;
    }

    if (Array.isArray(value)) {
        if (applicable.items) {
            value.forEach((entry, index) => validateSchema(
                applicable.items, entry, `${path}[${index}]`, document, errors, seen
            ));
        }
        return;
    }

    if (typeof value !== 'object') return;

    for (const [field, propertySchema] of Object.entries(applicable.properties || {})) {
        if (Object.hasOwn(value, field)) {
            const nextPath = path ? `${path}.${field}` : field;
            validateSchema(propertySchema, value[field], nextPath, document, errors, seen);
        }
    }

    for (const rule of applicable['x-bcd-derived-string-constraints'] || []) {
        const parts = rule.fields || [];
        if (!parts.length || !parts.every(field => typeof value[field] === 'string')) continue;
        const hasFieldError = parts.some(field => {
            const fieldPath = path ? `${path}.${field}` : field;
            return errors.some(validationError => validationError.fieldPath === fieldPath);
        });
        if (hasFieldError) continue;
        const combined = parts.map(field => value[field]).join(rule.separator ?? '');
        const actual = stringLength(combined);
        if (Number.isInteger(rule.maxLength) && actual > rule.maxLength) {
            const field = parts.at(-1);
            errors.push({
                fieldPath: path ? `${path}.${field}` : field,
                derivedField: rule.field,
                code: 'max_length',
                maximum: rule.maxLength,
                actual
            });
        }
    }
}

/** Validate bounded strings in a payload against the operation's request schema. */
export function validateRequestPayload(
    document,
    method,
    endpoint,
    payload,
    { basePath = '/api/v1' } = {}
) {
    const { schema } = findOperation(document, method, endpoint, basePath);
    if (!schema) {
        if (payload === null || payload === undefined) return { valid: true, errors: [] };
        throw new RequestConstraintError('schema_unavailable', 'The OpenAPI operation has no JSON request body schema.');
    }
    const errors = [];
    validateSchema(schema, payload, '', document, errors);
    return { valid: errors.length === 0, errors };
}

/** Validate query parameter values against the operation's OpenAPI parameter schemas. */
export function validateRequestParameters(
    document,
    method,
    endpoint,
    parameters,
    { basePath = '/api/v1' } = {}
) {
    const { operation } = findOperation(document, method, endpoint, basePath);
    const errors = [];
    for (const parameter of operation.parameters || []) {
        if (parameter.in !== 'query' || !Object.hasOwn(parameters || {}, parameter.name)) continue;
        validateSchema(
            parameter.schema || {},
            parameters[parameter.name],
            `query.${parameter.name}`,
            document,
            errors
        );
    }
    return { valid: errors.length === 0, errors };
}
