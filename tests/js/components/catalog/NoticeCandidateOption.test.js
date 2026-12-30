import { afterEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import NoticeCandidateOption from '../../../../src/bcd_web_vue/js/components/catalog/NoticeCandidateOption.js';

const mountOption = (candidate, translate = (key, values = {}) => (
    key === 'cataloging.source_with_protocol'
        ? `${values.source} (${values.protocol})`
        : key
)) => {
    globalThis.__testTranslate = translate;
    return mount(NoticeCandidateOption, {
        props: { candidate, mode: 'radio' }
    });
};

afterEach(() => {
    document.body.innerHTML = '';
});

describe('NoticeCandidateOption', () => {
    it.each([
        ['catalog_protocol', 'sparql', 'cataloging.source_bnf (SPARQL)'],
        ['catalog_protocol', 'sru', 'cataloging.source_bnf (SRU)'],
        ['catalog_protocol', 'z3950-intermarc', 'cataloging.source_bnf (Z39.50 · INTERMARC)'],
        ['catalog_protocol', 'z3950-unimarc', 'cataloging.source_bnf (Z39.50 · UNIMARC)'],
        ['_catalog_protocol', 'sru', 'cataloging.source_bnf (SRU)'],
        ['_catalog_protocol', 'z3950-intermarc', 'cataloging.source_bnf (Z39.50 · INTERMARC)'],
        ['_catalog_protocol', 'z3950-unimarc', 'cataloging.source_bnf (Z39.50 · UNIMARC)']
    ])('labels external %s results with generic source and protocol notation', (protocolField, protocol, label) => {
        const wrapper = mountOption({
            candidate_id: `bnf:${protocol}`,
            candidate_type: 'external',
            source: 'bnf',
            [protocolField]: protocol,
            title: 'A BnF book'
        });

        expect(wrapper.text()).toContain(label);
    });

    it('uses the same source and protocol notation for SUDOC', () => {
        const wrapper = mountOption({
            candidate_id: 'sudoc:z3950:1',
            candidate_type: 'external',
            source: 'sudoc',
            catalog_protocol: 'z3950-sudoc',
            title: 'A Sudoc book'
        });

        expect(wrapper.text()).toContain('cataloging.source_sudoc (z3950-sudoc)');
    });

    it('uses a provider-specific translation key for future Z39.50 sources', () => {
        const wrapper = mountOption({
            candidate_id: 'future_library:z3950:1',
            candidate_type: 'external',
            source: 'future_library',
            catalog_protocol: 'z3950-future-library-unimarc',
            title: 'A catalog book'
        });

        expect(wrapper.text()).toContain(
            'cataloging.source_future_library (z3950-future-library-unimarc)'
        );
    });

    it('shows the language of the localized title instead of the work language', () => {
        const wrapper = mountOption({
            candidate_id: 'wikidata:book:1',
            candidate_type: 'external',
            source: 'wikidata',
            catalog_protocol: 'sparql',
            title: 'Harry Potter et la Chambre des Secrets',
            title_language: 'fr',
            language: 'en'
        });

        expect(wrapper.text()).toContain(' · fr');
        expect(wrapper.text()).not.toContain(' · en');
    });

    it('keeps a fixed cover frame and placeholder until the image loads', async () => {
        const wrapper = mountOption({
            candidate_id: 'bnf:9780000000000',
            candidate_type: 'external',
            title: 'A book',
            cover_url: 'https://books.example/cover.jpg'
        });
        const frame = wrapper.get('[data-testid="candidate-cover-frame"]');

        expect(frame.element.style.width).toBe('3rem');
        expect(frame.element.style.aspectRatio).toBe('3 / 4');
        expect(frame.get('[data-testid="candidate-cover-placeholder"]').exists()).toBe(true);
        expect(frame.get('[data-testid="candidate-cover-image"]').attributes('src'))
            .toBe('https://books.example/cover.jpg');

        await frame.get('[data-testid="candidate-cover-image"]').trigger('load');

        expect(frame.find('[data-testid="candidate-cover-placeholder"]').exists()).toBe(false);
    });

    it('attributes a loaded BnF cover with the retrieval date, but not its fallback', async () => {
        globalThis.__testTranslate = (key, params) => (key === 'cataloging.bnf_cover_attribution'
            ? `BnF cover accessed ${params.date}`
            : key);
        const wrapper = mountOption({
            candidate_id: 'bnf:9780000000002',
            candidate_type: 'external',
            source: 'bnf',
            title: 'A BnF book',
            isbn: '9780000000002',
            cover_url: 'https://openapi.bnf.fr/cover.jpg'
        }, (key, params = {}) => (key === 'cataloging.bnf_cover_attribution'
            ? `BnF cover accessed ${params.date}`
            : key));
        const image = wrapper.get('[data-testid="candidate-cover-image"]');

        expect(wrapper.find('[data-testid="bnf-cover-attribution"]').exists()).toBe(false);
        await image.trigger('load');
        expect(wrapper.get('[data-testid="bnf-cover-attribution"]').text())
            .toMatch(/^BnF cover accessed /);

        await image.trigger('error');
        expect(wrapper.find('[data-testid="bnf-cover-attribution"]').exists()).toBe(false);
        expect(wrapper.get('[data-testid="candidate-cover-image"]').attributes('src'))
            .toBe('https://covers.openlibrary.org/b/isbn/9780000000002-M.jpg?default=false');
    });

    it('reserves the same cover frame when a proposal has no cover', () => {
        const wrapper = mountOption({
            candidate_id: 'bnf:9780000000001',
            candidate_type: 'external',
            title: 'A book without a cover'
        });
        const frame = wrapper.get('[data-testid="candidate-cover-frame"]');

        expect(frame.element.style.width).toBe('3rem');
        expect(frame.element.style.aspectRatio).toBe('3 / 4');
        expect(frame.get('[data-testid="candidate-cover-placeholder"]').exists()).toBe(true);
        expect(frame.find('[data-testid="candidate-cover-image"]').exists()).toBe(false);
    });
});
