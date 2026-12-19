import { afterEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import CatalogExport from '../../../../src/bcd_web_vue/js/components/catalog/CatalogExport.js';

const mountedWrappers = [];

function mountExport(selectedCount = 0) {
    const wrapper = mount(CatalogExport, {
        props: { show: true, selectedCount },
        global: {
            stubs: {
                Modal: {
                    template: '<div><slot name="header" /><slot /><slot name="footer" /></div>'
                }
            },
            mocks: { $t: key => key }
        }
    });
    mountedWrappers.push(wrapper);
    return wrapper;
}

afterEach(() => {
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
});

describe('CatalogExport', () => {
    it('offers the supported formats and disables selection when nothing is selected', () => {
        const wrapper = mountExport();
        const formatOptions = wrapper.findAll('[data-testid="catalog-export-format"] option');

        expect(formatOptions.map(option => option.element.value)).toEqual(['csv', 'marc21', 'unimarc']);
        expect(wrapper.get('[data-testid="catalog-export-selection"]').element.disabled).toBe(true);
        expect(wrapper.get('[data-testid="catalog-export-confirm"]').element.disabled).toBe(false);
    });

    it('emits the chosen format and scope', async () => {
        const wrapper = mountExport(3);
        wrapper.vm.selectedFormat = 'unimarc';

        expect(wrapper.vm.selectedScope).toBe('selection');
        await wrapper.get('[data-testid="catalog-export-confirm"]').trigger('click');

        expect(wrapper.emitted('export')).toEqual([[{ format: 'unimarc', scope: 'selection' }]]);
    });

    it('does not export an empty selection even if the scope becomes stale', () => {
        const wrapper = mountExport();
        wrapper.vm.selectedScope = 'selection';

        wrapper.vm.handleExport();

        expect(wrapper.emitted('export')).toBeUndefined();
    });
});
