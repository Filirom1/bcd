import { afterEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';
import fr from '../../../../src/bcd_web_vue/locales/fr.json';
import { setTestTranslator } from '../../helpers/i18n.js';

import NoticeEnrichmentSetupModal from '../../../../src/bcd_web_vue/js/components/catalog/NoticeEnrichmentSetupModal.js';

const wrappers = [];
const defaultSettings = {
    catalog_provider_order: ['bnf', 'google_books', 'sudoc'],
    catalog_provider_settings: {
        bnf: { enabled: true },
        google_books: { enabled: true },
        sudoc: { enabled: true }
    }
};

function mountSetup(props = {}) {
    const wrapper = mount(NoticeEnrichmentSetupModal, {
        props: {
            show: true,
            selectedCount: 2,
            ...props,
            settings: { ...defaultSettings, ...props.settings }
        },
        global: { stubs: { Modal: true } }
    });
    wrappers.push(wrapper);
    return wrapper;
}

afterEach(() => {
    wrappers.splice(0).forEach(wrapper => wrapper.unmount());
    sessionStorage.clear();
});

describe('NoticeEnrichmentSetupModal', () => {
    it('offers supported candidate preferences with none checked by default', () => {
        const wrapper = mountSetup();
        expect(wrapper.vm.fieldOptions).toHaveLength(18);
        expect(wrapper.vm.fieldOptions.map(field => field.value)).not.toContain('medium_type');
        expect(wrapper.vm.fieldOptions.map(field => field.value)).toContain('external_links');
        expect(wrapper.vm.fields).toEqual([]);
        expect(wrapper.vm.providerOptions.map(provider => provider.value)).toEqual([
            'bnf', 'google_books', 'sudoc'
        ]);
        expect(wrapper.vm.selectedProviders).toEqual(['bnf', 'google_books', 'sudoc']);
        expect(wrapper.vm.useIdentifiers).toBe(true);
        expect(wrapper.vm.useTitleAuthor).toBe(true);
        expect(wrapper.vm.minimumMatchScore).toBe(75);
    });

    it('retains methods, providers, threshold, and preferred fields across remounts', async () => {
        const first = mountSetup();
        first.vm.fields = ['publisher', 'description'];
        first.vm.selectedProviders = ['google_books'];
        first.vm.useIdentifiers = false;
        first.vm.useTitleAuthor = true;
        first.vm.minimumMatchScore = 90;
        await first.vm.$nextTick();
        first.unmount();
        wrappers.splice(wrappers.indexOf(first), 1);

        const reopened = mountSetup();
        expect(reopened.vm.fields).toEqual(['publisher', 'description']);
        expect(reopened.vm.selectedProviders).toEqual(['google_books']);
        expect(reopened.vm.useIdentifiers).toBe(false);
        expect(reopened.vm.useTitleAuthor).toBe(true);
        expect(reopened.vm.minimumMatchScore).toBe(90);
    });

    it('shows a short visible title explaining the purpose of the checkboxes', () => {
        const wrapper = mountSetup();

        const legends = wrapper.findAll('legend');
        expect(legends.map(legend => legend.text())).toEqual([
            'catalog.notice_enrichment.search_methods_title',
            'catalog.notice_enrichment.providers_legend',
            'catalog.notice_enrichment.fields_legend'
        ]);
        expect(legends[0].classes()).toContain('fs-6');
        expect(legends[0].classes()).toContain('fw-semibold');
        expect(wrapper.find('small.form-text').exists()).toBe(true);
    });

    it('toggles between prioritizing all candidate fields and clearing preferences', () => {
        const wrapper = mountSetup();

        wrapper.vm.toggleFields();
        expect(wrapper.vm.fields).toEqual(wrapper.vm.fieldOptions.map(field => field.value));

        wrapper.vm.toggleFields();
        expect(wrapper.vm.fields).toEqual([]);
    });

    it('starts enrichment with selected candidate preferences and closes the chooser', () => {
        const wrapper = mountSetup();
        wrapper.vm.fields = ['publisher', 'description'];

        wrapper.vm.start();

        expect(wrapper.emitted('start')).toEqual([[
            ['publisher', 'description'],
            {
                providers: ['bnf', 'google_books', 'sudoc'],
                useIdentifiers: true,
                useTitleAuthor: true,
                minimumMatchScore: 75
            }
        ]]);
        expect(wrapper.emitted('close')).toBeUndefined();
    });

    it('starts with no candidate preferences so every supported field can still be enriched', () => {
        const wrapper = mountSetup();
        wrapper.vm.start();

        expect(wrapper.emitted('start')).toEqual([[
            [],
            {
                providers: ['bnf', 'google_books', 'sudoc'],
                useIdentifiers: true,
                useTitleAuthor: true,
                minimumMatchScore: 75
            }
        ]]);
    });

    it('shows independent search checkboxes and a conditional threshold slider', async () => {
        const wrapper = mountSetup();
        const identifiers = wrapper.get('[data-testid="enrichment-use-identifiers"]');
        const titleAuthor = wrapper.get('[data-testid="enrichment-use-title-author"]');
        expect(identifiers.element.checked).toBe(true);
        expect(titleAuthor.element.checked).toBe(true);
        expect(identifiers.element.closest('.form-check-inline')).not.toBeNull();
        expect(titleAuthor.element.closest('.form-check-inline')).not.toBeNull();

        const threshold = wrapper.get('[data-testid="enrichment-minimum-match-score"]');
        expect(threshold.element.value).toBe('75');
        expect(threshold.classes()).toContain('my-0');

        const matchValue = wrapper.get('[data-testid="enrichment-minimum-match-value"]');
        expect(matchValue.element.parentElement).toBe(threshold.element.parentElement);
        expect(threshold.element.parentElement.classList).toContain('flex-nowrap');
        expect(threshold.attributes()).toMatchObject({ min: '50', max: '100', step: '5' });

        await titleAuthor.setValue(false);
        expect(wrapper.find('[data-testid="enrichment-minimum-match-score"]').exists()).toBe(false);
        await identifiers.setValue(false);
        expect(wrapper.find('[data-testid="enrichment-search-method-required"]').exists()).toBe(true);
        expect(wrapper.get('[data-testid="start-notice-enrichment"]').element.disabled).toBe(true);
    });

    it('supports identifier-only or title-author-only search and requires one method', () => {
        const wrapper = mountSetup();
        wrapper.vm.useIdentifiers = false;
        wrapper.vm.minimumMatchScore = 85;
        wrapper.vm.start();

        expect(wrapper.emitted('start')[0]).toEqual([
            [],
            {
                providers: ['bnf', 'google_books', 'sudoc'],
                useIdentifiers: false,
                useTitleAuthor: true,
                minimumMatchScore: 85
            }
        ]);

        wrapper.vm.useTitleAuthor = false;
        wrapper.vm.useIdentifiers = true;
        wrapper.vm.start();
        expect(wrapper.emitted('start')[1][1]).toMatchObject({
            providers: ['bnf', 'google_books', 'sudoc'],
            useIdentifiers: true, useTitleAuthor: false
        });

        wrapper.vm.useIdentifiers = false;
        wrapper.vm.start();
        expect(wrapper.emitted('start')).toHaveLength(2);
    });

    it('offers only enabled providers and requires at least one selected provider', async () => {
        const wrapper = mountSetup({ settings: {
            catalog_provider_order: ['bnf', 'google_books', 'sudoc'],
            catalog_provider_settings: {
                bnf: { enabled: true },
                google_books: { enabled: false },
                sudoc: { enabled: false }
            }
        } });

        expect(wrapper.vm.providerOptions.map(provider => provider.value)).toEqual(['bnf']);
        expect(wrapper.vm.selectedProviders).toEqual(['bnf']);
        wrapper.vm.selectedProviders = [];
        await wrapper.vm.$nextTick();
        wrapper.vm.start();
        expect(wrapper.find('[data-testid="enrichment-provider-required"]').exists()).toBe(true);
        expect(wrapper.get('[data-testid="start-notice-enrichment"]').element.disabled).toBe(true);
        expect(wrapper.emitted('start')).toBeUndefined();
    });

    it('sorts preferred fields alphabetically by the translated label', () => {
        setTestTranslator(key => {
            const prefix = 'catalog.notice_enrichment.fields.';
            return key.startsWith(prefix)
                ? fr.catalog.notice_enrichment.fields[key.slice(prefix.length)]
                : key;
        });
        const wrapper = mountSetup();
        const labels = wrapper.vm.fieldOptions.map(field => field.label);

        expect(labels).toEqual([...labels].sort((left, right) => left.localeCompare(
            right, 'fr', { sensitivity: 'base' }
        )));
    });

    it('keeps the prioritize-all button on the preferred-fields heading row', () => {
        const wrapper = mountSetup();
        const header = wrapper.get('[data-testid="preferred-fields-header"]');
        const button = header.get('[data-testid="toggle-enrichment-fields"]');

        expect(header.get('span').text()).toBe('catalog.notice_enrichment.fields_legend');
        expect(button.element.parentElement).toBe(header.element);
    });

    it('uses a compact native multi-select for preferred fields', () => {
        const wrapper = mountSetup();
        const select = wrapper.get('[data-testid="enrichment-preferred-fields"]');
        expect(select.element.multiple).toBe(true);
        expect(select.attributes('size')).toBe('5');
        expect(select.findAll('option')).toHaveLength(18);
    });

    it('does not start with no selected records or while busy', () => {
        const emptySelection = mountSetup({ selectedCount: 0 });
        emptySelection.vm.fields = ['publisher'];
        emptySelection.vm.start();
        expect(emptySelection.emitted('start')).toBeUndefined();

        const busy = mountSetup({ busy: true });
        busy.vm.fields = ['publisher'];
        busy.vm.start();
        expect(busy.emitted('start')).toBeUndefined();
    });
});
