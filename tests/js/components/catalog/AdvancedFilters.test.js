import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import AdvancedFilters from '../../../../src/bcd_web_vue/js/components/catalog/AdvancedFilters.js';
import { DEFAULT_CATALOG_FILTERS } from '../../../../src/bcd_web_vue/js/utils/catalogCqlFilters.js';
import { setTestTranslator } from '../../helpers/i18n.js';

describe('AdvancedFilters', () => {
    it('shows notice metadata filters and emits one apply event with their values', async () => {
        setTestTranslator(key => key);
        const wrapper = mount(AdvancedFilters, {
            props: {
                filters: { ...DEFAULT_CATALOG_FILTERS },
                settings: {},
                shelfLocations: [],
                viewMode: 'table',
                visibleColumns: [],
            },
            global: {
                stubs: {
                    FilterSelect: true,
                    ColumnSelector: true,
                },
            },
        });

        const advancedToggle = wrapper.findAll('button')
            .find(button => button.text().includes('catalog.advanced_filters'));
        await advancedToggle.trigger('click');

        for (const field of [
            'title', 'subtitle', 'author', 'contributor', 'publisher', 'subject',
            'target_audience', 'collection', 'binding_type', 'dewey_number', 'series_number',
        ]) {
            expect(wrapper.find(`#catalog-filter-${field}`).exists()).toBe(true);
        }
        for (const field of ['identifier', 'description', 'coverage', 'dimensions', 'physical_size']) {
            expect(wrapper.find(`#catalog-filter-${field}`).exists()).toBe(false);
        }

        await wrapper.get('#catalog-filter-author').setValue('Mr Tan');
        expect(wrapper.emitted('apply')).toBeUndefined();
        await wrapper.findAll('button')
            .find(button => button.text().includes('catalog.apply_filters'))
            .trigger('click');
        expect(wrapper.emitted('apply')).toHaveLength(1);
        expect(wrapper.emitted('apply').at(-1)[0].author).toBe('Mr Tan');
        expect(wrapper.emitted('update:filters')).toBeUndefined();
        wrapper.unmount();
    });

    it('loads suggestions from the catalog for new notice fields', async () => {
        setTestTranslator(key => key);
        const valueLoader = vi.fn().mockResolvedValue([{ key: 'Mr Tan', label: 'Mr Tan' }]);
        const appliedFilters = {
            ...DEFAULT_CATALOG_FILTERS,
            medium_type: 'Bande dessinée',
            author: 'Existing author',
        };
        const wrapper = mount(AdvancedFilters, {
            props: {
                filters: appliedFilters,
                settings: {},
                shelfLocations: [],
                viewMode: 'table',
                visibleColumns: [],
                valueLoader,
                query: 'dc.title all "Petit Prince"',
            },
            global: {
                stubs: {
                    FilterSelect: true,
                    ColumnSelector: true,
                },
            },
        });
        const toggle = wrapper.findAll('button')
            .find(button => button.text().includes('catalog.advanced_filters'));
        await toggle.trigger('click');
        await wrapper.get('#catalog-filter-author').setValue('Mr Tan');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(valueLoader).toHaveBeenCalledWith(
            'dc.creator', 'Mr Tan', 'dc.title all "Petit Prince"', 'author'
        );
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toContain('Mr Tan');
        wrapper.unmount();
    });
});
