import { describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import ReportHeader from '../../../../src/bcd_web_vue/js/components/ui/ReportHeader.js';

describe('ReportHeader', () => {
    it('renders the report title and delegates the single selection-print action', async () => {
        const wrapper = mount(ReportHeader, {
            props: {
                title: 'Overdue report',
                question: 'Which books are overdue?',
                showNotices: true,
                printAllCount: 12,
            },
            global: { stubs: { HelpPanel: true } }
        });

        expect(wrapper.find('h1.page-title').text()).toContain('Overdue report');
        expect(wrapper.find('p').text()).toBe('Which books are overdue?');
        expect(wrapper.findAll('button')).toHaveLength(2);
        expect(wrapper.findAll('button')[1].text()).toContain('reports.print');
        await wrapper.findAll('button')[0].trigger('click');
        await wrapper.findAll('button')[1].trigger('click');

        expect(wrapper.emitted('print-notices')).toHaveLength(1);
        expect(wrapper.emitted('print-all')).toHaveLength(1);
        expect(wrapper.emitted('print')).toBeUndefined();
    });

    it('hides the notices action when it is not requested', () => {
        const wrapper = mount(ReportHeader, {
            props: { title: 'Collection' },
            global: { stubs: { HelpPanel: true } }
        });
        expect(wrapper.findAll('button')).toHaveLength(0);
    });
});
