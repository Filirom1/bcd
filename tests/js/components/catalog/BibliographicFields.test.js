import { describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import BibliographicFields from '../../../../src/bcd_web_vue/js/components/catalog/BibliographicFields.js';

describe('BibliographicFields schema limits', () => {
    it('uses API-provided lengths and preserves the distinct ISBN input limit', () => {
        const limits = {
            title: 500,
            subtitle: 480,
            publisher: 200,
            collection: 190,
            series_number: 50,
            medium_type: 50,
            level: 45,
            language: 10,
            country_code: 5,
            dimensions: 50,
            physical_size: 100
        };
        const wrapper = mount(BibliographicFields, {
            props: {
                modelValue: {
                    title: '', subtitle: '', isbn: '', publisher: '', collection: '',
                    series_number: '', medium_type: '', target_audience: '', level: '',
                    language: '', country_code: '', binding_type: '', dimensions: '',
                    physical_size: '', publication_year: null, page_count: null,
                    has_illustrations: false, keywords: [], authors: [], illustrators: [],
                    description: ''
                },
                fieldMaxLength: field => limits[field] ?? null
            },
            global: { mocks: { $t: key => key, t: key => key } }
        });

        expect(wrapper.get('[data-testid="isbn-input"]').attributes('maxlength')).toBe('17');
        const lengths = [...wrapper.element.querySelectorAll('input[maxlength]')]
            .map(input => input.getAttribute('maxlength'));
        expect(lengths).toContain('480');
        expect(lengths).toContain('190');
        expect(lengths).toContain('45');
        expect(lengths).toContain('5');
        expect(wrapper.element.querySelector('input[maxlength="500"]')).not.toBeNull();
    });
});
