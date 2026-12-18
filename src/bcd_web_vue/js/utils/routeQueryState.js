/** Shared normalization and navigation helpers for page query-string state. */
export const queryValue = value => Array.isArray(value) ? String(value[0] ?? '') : String(value ?? '');
export const readRouteQuery = route => route?.query || {};

export const routeQueryString = query => JSON.stringify(Object.fromEntries(
    Object.keys(query || {}).sort().map(key => [key, query[key]])
));

export function writeRouteQuery(route, router, query, { path = route.path } = {}) {
    if (routeQueryString(query) === routeQueryString(readRouteQuery(route))) return null;
    return Promise.resolve(router.push({
        ...(path ? { path } : {}),
        query,
    }));
}
