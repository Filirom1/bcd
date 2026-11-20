import { describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import SearchProgressPanel from '../../../../src/bcd_web_vue/js/components/ui/SearchProgressPanel.js';

describe('SearchProgressPanel', () => {
    it('renders the shared search heading, progress state, description, and provider slot', () => {
        const wrapper = mount(SearchProgressPanel, {
            props: {
                busy: true,
                description: 'Preparing preview for lot 1 of 2.',
                steps: [{ id: 'bnf', label: 'BnF', status: 'searching', detail: 'Searching' }]
            },
            slots: {
                providers: '<div data-testid="provider-phases">Provider phases</div>'
            },
            attrs: { 'data-testid': 'enrichment-search-status', role: 'status' }
        });

        expect(wrapper.classes()).toEqual(expect.arrayContaining(['border', 'rounded-3', 'bg-light']));
        expect(wrapper.attributes('data-testid')).toBe('enrichment-search-status');
        expect(wrapper.attributes('role')).toBe('status');
        expect(wrapper.text()).toContain('cataloging.search_status_title');
        expect(wrapper.text()).toContain('cataloging.external_searching');
        expect(wrapper.text()).toContain('Preparing preview for lot 1 of 2.');
        expect(wrapper.find('.spinner-border').exists()).toBe(true);
        expect(wrapper.find('[data-testid="provider-phases"]').exists()).toBe(true);
    });

    it('renders completion and unavailable-source warning states', () => {
        const wrapper = mount(SearchProgressPanel, {
            props: { busy: false, warning: true }
        });

        expect(wrapper.text()).toContain('cataloging.external_search_complete');
        expect(wrapper.find('.bi-check-circle-fill').exists()).toBe(true);
        expect(wrapper.find('[data-testid="search-provider-warning"]').exists()).toBe(true);
    });
});
