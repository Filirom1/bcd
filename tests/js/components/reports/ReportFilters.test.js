import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import ReportFilters from '../../../../src/bcd_web_vue/js/components/reports/ReportFilters.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';

const mountFilters = props => mount(ReportFilters, {
    props: {
        showPeriod: true,
        showLimit: true,
        showClass: true,
        showMediumType: true,
        period: 'month',
        limit: 25,
        classFilter: '',
        mediumTypeFilter: '',
        mediumTypeOptions: ['Book', 'Magazine'],
        ...props
    }
});

afterEach(() => {
    vi.restoreAllMocks();
});

describe('ReportFilters', () => {
    it('loads class names and emits every filter update', async () => {
        vi.spyOn(apiClient, 'get').mockResolvedValue([
            { id: 1, name: 'CP' },
            { id: 2, name: 'CM2' }
        ]);
        const wrapper = mountFilters();
        await flushPromises();

        expect(apiClient.get).toHaveBeenCalledWith('/classes');
        expect(wrapper.vm.classes).toEqual(['CP', 'CM2']);
        expect(wrapper.findAll('select')).toHaveLength(4);

        const selects = wrapper.findAll('select');
        expect(wrapper.findAll('label')).toHaveLength(3);
        expect(selects[2].attributes('aria-label')).toBeTruthy();

        await selects[0].setValue('week');
        await selects[1].setValue('50');
        await selects[2].setValue('CM2');
        await selects[3].setValue('Magazine');

        expect(wrapper.emitted('update:period')).toEqual([['week']]);
        expect(wrapper.emitted('update:limit')).toEqual([[50]]);
        expect(wrapper.emitted('update:classFilter')).toEqual([['CM2']]);
        expect(wrapper.emitted('update:mediumTypeFilter')).toEqual([['Magazine']]);
        expect(wrapper.emitted('filter-change')).toHaveLength(4);
    });

    it('accepts the object-shaped classes response', async () => {
        vi.spyOn(apiClient, 'get').mockResolvedValue({ classes: ['CE1', 'CE2'] });
        const wrapper = mountFilters();
        await flushPromises();

        expect(wrapper.vm.classes).toEqual(['CE1', 'CE2']);
    });

    it('distinguishes an empty class list from a failed classes request and offers retry', async () => {
        const get = vi.spyOn(apiClient, 'get').mockResolvedValue({ unexpected: true });
        const wrapper = mountFilters();
        await flushPromises();
        expect(wrapper.vm.classes).toEqual([]);
        expect(wrapper.vm.classesError).toBe(true);
        wrapper.unmount();

        get.mockResolvedValueOnce([]);
        const failedWrapper = mountFilters();
        await flushPromises();
        expect(failedWrapper.vm.classes).toEqual([]);
        expect(failedWrapper.vm.classesError).toBe(false);
        get.mockRejectedValueOnce(new Error('offline'));
        await failedWrapper.vm.loadClasses();
        await flushPromises();
        expect(failedWrapper.vm.classesError).toBe(true);
        expect(failedWrapper.text()).toContain('reports.classesLoadError');
        get.mockResolvedValueOnce([]);
        await failedWrapper.findAll('button').find(button => button.text().includes('common.retry')).trigger('click');
        await flushPromises();
        expect(failedWrapper.vm.classesError).toBe(false);
    });
});
