import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import ActiveLoansReport from '../../../../src/bcd_web_vue/js/components/reports/ActiveLoansReport.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';

beforeEach(() => {
    const items = [
        {
            circulation_id: 1,
            borrower_id: 'B-101',
            borrower_name: 'Amira Benali',
            bibliographic_record_id: 9,
            title: 'Le Petit Prince',
            subtitle: 'Histoire d’un petit prince',
            class_name: 'CM2',
            checkout_date: '2030-01-01',
            due_date: '2030-01-10',
            days_until_due: 3,
            is_overdue: false
        },
        {
            circulation_id: 2,
            borrower_id: 'B-102',
            borrower_name: 'Louis Martin',
            bibliographic_record_id: 10,
            title: 'Matilda',
            class_name: null,
            checkout_date: '2030-01-01',
            due_date: '2029-12-20',
            days_until_due: -12,
            is_overdue: true
        }
    ];
    vi.spyOn(apiClient, 'get').mockResolvedValue({
        items,
        total_active_loans: items.length,
        limit: 10,
        offset: 0,
    });
});

afterEach(() => {
    vi.restoreAllMocks();
});

describe('ActiveLoansReport', () => {
    it('groups active loans by class and maps due-date badges', async () => {
        const wrapper = mount(ActiveLoansReport, {
            global: {
                stubs: { ReportFilters: true, HelpPanel: true }
            }
        });
        await flushPromises();

        expect(wrapper.find('h1.page-title').exists()).toBe(true);
        expect(wrapper.find('.report-header-summary').exists()).toBe(false);
        expect(wrapper.vm.groupedData).toEqual({
            CM2: [expect.objectContaining({ borrower_name: 'Amira Benali' })],
            'reports.activeLoans.noClass': [expect.objectContaining({ borrower_name: 'Louis Martin' })]
        });
        expect(wrapper.find('.record-title-link').text()).toBe('Le Petit Prince : Histoire d’un petit prince');
        expect(wrapper.findAll('.card-header .badge').map(badge => badge.text())).toEqual([
            '1 reports.summary.classPageRows',
            '1 reports.summary.classPageRows',
        ]);
        expect(wrapper.vm.getDaysUntilDueBadge(-1, true)).toBe('bg-danger');
        expect(wrapper.vm.getDaysUntilDueBadge(2, false)).toBe('bg-warning text-dark');
        expect(wrapper.vm.getDaysUntilDueBadge(8, false)).toBe('bg-success');

    });

    it('shows loans from every class after selecting All classes', async () => {
        const allLoans = [
            { circulation_id: 1, borrower_id: 'B-101', borrower_name: 'Amira', class_name: 'CP' },
            { circulation_id: 2, borrower_id: 'B-102', borrower_name: 'Louis', class_name: 'CE1' }
        ];
        apiClient.get.mockImplementation(async (endpoint, params = {}) => {
            if (endpoint === '/classes') return [{ id: 1, name: 'CP' }];
            const loans = params.class_name
                ? allLoans.filter(loan => loan.class_name === params.class_name)
                : allLoans;
            return {
                items: loans,
                total_active_loans: loans.length,
                limit: params.limit,
                offset: params.offset || 0
            };
        });

        const wrapper = mount(ActiveLoansReport, {
            global: {
                stubs: { ReportHeader: true, DataTable: true }
            }
        });
        await flushPromises();

        const classSelect = wrapper.find('select');
        await classSelect.setValue('CP');
        await flushPromises();
        await classSelect.setValue('');
        await flushPromises();

        const reportCalls = apiClient.get.mock.calls.filter(([endpoint]) => endpoint === '/reports/active-loans');
        expect(reportCalls.at(-1)[1]).toEqual({ limit: 10, offset: 0 });
        expect(Object.keys(wrapper.vm.groupedData)).toEqual(['CP', 'CE1']);
        expect(wrapper.find('.pagination').exists()).toBe(true);
    });

    it('shows the full filtered total without presenting a page group count as a class total', async () => {
        const items = Array.from({ length: 10 }, (_, index) => ({
            circulation_id: index + 1,
            borrower_id: `B-${index + 1}`,
            borrower_name: `Borrower ${index + 1}`,
            class_name: 'CM2',
        }));
        apiClient.get.mockResolvedValue({
            items,
            total_active_loans: 1201,
            limit: 10,
            offset: 0,
        });
        const wrapper = mount(ActiveLoansReport, {
            global: {
                stubs: { ReportHeader: true, ReportFilters: true, DataTable: true }
            }
        });
        await flushPromises();

        expect(wrapper.vm.totalItems).toBe(1201);
        expect(wrapper.vm.groupedData.CM2).toHaveLength(10);
        expect(wrapper.find('.card-header .badge').text()).toBe('10 reports.summary.classPageRows');
    });
});
