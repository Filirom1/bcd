import { describe, expect, it, vi } from 'vitest';

import {
    queryValue,
    readRouteQuery,
    routeQueryString,
    writeRouteQuery,
} from '../../../src/bcd_web_vue/js/utils/routeQueryState.js';

describe('route query state helpers', () => {
    it('normalizes scalar and repeated route values', () => {
        expect(queryValue(['first', 'second'])).toBe('first');
        expect(queryValue(null)).toBe('');
        expect(readRouteQuery({ query: { cql: ['title'] } })).toEqual({ cql: ['title'] });
        expect(routeQueryString({ cql: 'title', page: '2' })).toBe(
            routeQueryString({ page: '2', cql: 'title' }),
        );
    });

    it('pushes only changed query state', async () => {
        const route = { path: '/catalog', query: { cql: 'old' } };
        const router = { push: vi.fn() };

        expect(writeRouteQuery(route, router, { cql: 'old' })).toBeNull();
        await writeRouteQuery(route, router, { cql: 'new' });

        expect(router.push).toHaveBeenCalledWith({
            path: '/catalog',
            query: { cql: 'new' },
        });
    });
});
