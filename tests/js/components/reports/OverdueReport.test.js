import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import OverdueReport from '../../../../src/bcd_web_vue/js/components/reports/OverdueReport.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';

const mockOverdueResponse = {
    items: [
        { borrower_id: 'B-101', borrower_name: 'Amira Benali', borrower_class: 'CP', title: 'Stuart Little', subtitle: 'A family adventure', due_date: '2030-01-10', days_overdue: 10, record_id: 1, item_id: 'I-001' },
        { borrower_id: 'B-102', borrower_name: 'Louis Martin', class_name: null, title: 'Matilda', due_date: '2030-01-11', days_overdue: 9, record_id: 2, item_id: 'I-002' }
    ],
    total_overdue: 1001,
    limit: 10,
    offset: 0,
};

beforeEach(() => {
    vi.spyOn(apiClient, 'get').mockImplementation(async (endpoint) => {
        if (endpoint === '/reports/overdue') {
            return mockOverdueResponse;
        }
        return [];
    });
});

afterEach(() => {
    vi.restoreAllMocks();
});

describe('OverdueReport', () => {
    it('loads overdue data and groups it by class', async () => {
        const wrapper = mount(OverdueReport, {
            global: {
                stubs: {
                    ReportFilters: true,
                    HelpPanel: true
                }
            }
        });
        await flushPromises();

        expect(wrapper.find('h1.page-title').exists()).toBe(true);
        expect(wrapper.find('.report-header-summary').exists()).toBe(false);
        expect(wrapper.vm.loading).toBe(false);
        expect(wrapper.vm.groupedData).toEqual({
            'CP': [expect.objectContaining({ borrower_name: 'Amira Benali', title: 'Stuart Little' })],
            'reports.overdue.noClass': [expect.objectContaining({ borrower_name: 'Louis Martin', title: 'Matilda' })]
        });
        expect(wrapper.find('.record-title-link').text()).toBe('Stuart Little : A family adventure');
        expect(wrapper.vm.totalItems).toBe(1001);
        expect(wrapper.findAll('.card-header .badge').map(badge => badge.text())).toEqual([
            '1 reports.summary.classPageRows',
            '1 reports.summary.classPageRows',
        ]);
        const open = vi.spyOn(window, 'open').mockImplementation(() => null);
        wrapper.vm.printNotices();
        expect(open).toHaveBeenCalledWith('/#/reports/overdue/notices', '_blank');
    });
});
