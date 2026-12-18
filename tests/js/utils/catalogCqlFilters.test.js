import { describe, expect, it } from 'vitest';

import {
    buildCatalogCql,
    DEFAULT_CATALOG_FILTERS,
    parseCatalogCqlState,
} from '../../../src/bcd_web_vue/js/utils/catalogCqlFilters.js';

describe('catalog CQL advanced filters', () => {
    it('translates all advanced filter values into canonical CQL and restores them', () => {
        const filters = {
            ...DEFAULT_CATALOG_FILTERS,
            availability: 'reserved',
            status: 'on_loan',
            condition: 'damaged',
            loanable: 'false',
            acquired_after: '2021-01-01',
            acquired_before: '2024-01-01',
            medium_type: 'Bande "dessinée"',
            level: 'CE2',
            language: 'fr',
            title: 'Harry Potter',
            subtitle: 'Le prisonnier',
            author: 'Mr Tan',
            contributor: 'Nicolas',
            publisher: 'Gallimard',
            subject: 'magie',
            target_audience: 'Jeunesse',
            collection: 'Romans',
            binding_type: 'broché',
            dewey_number: '843',
            series_number: '3',
            publication_year_min: '2010',
            publication_year_max: '2020',
        };
        const query = buildCatalogCql('cql.serverChoice all "potter"', filters);

        expect(query).toContain('bcd.availability == "reserved"');
        expect(query).toContain('bcd.status == "on_loan" AND bcd.condition == "damaged"');
        expect(query).toContain('dc.type == "Bande \\"dessinée\\""');
        expect(query).toContain('dc.title all "Harry Potter"');
        expect(query).toContain('dc.creator all "Mr Tan"');
        expect(query).toContain('bcd.targetAudience all "Jeunesse"');
        expect(query).toContain('bcd.seriesNumber all "3"');

        expect(parseCatalogCqlState(query)).toEqual({
            query: '(cql.serverChoice all "potter")',
            filters,
        });
    });

    it('keeps manual boolean queries intact when no advanced filters are selected', () => {
        const query = '(dc.title all "Petit Prince" OR dc.creator = "Ponti")';

        expect(buildCatalogCql(query, DEFAULT_CATALOG_FILTERS)).toBe(query);
        expect(parseCatalogCqlState(query)).toEqual({
            query,
            filters: DEFAULT_CATALOG_FILTERS,
        });
    });

    it('does not extract filters from an expression with a top-level OR', () => {
        const query = 'dc.language == "fr" AND dc.title all "a" OR dc.title all "b"';

        expect(parseCatalogCqlState(query)).toEqual({
            query,
            filters: DEFAULT_CATALOG_FILTERS,
        });
    });

    it('does not extract repeated fields, unsupported relations, or unsupported French operators', () => {
        const repeated = 'dc.subject all "chat" AND dc.subject all "chien"';
        const relation = 'dc.type all "bande"';
        const frenchOr = 'dc.language == "fr" AND dc.title all "a" OU dc.title all "b"';

        expect(parseCatalogCqlState(repeated)).toEqual({
            query: repeated,
            filters: DEFAULT_CATALOG_FILTERS,
        });
        expect(parseCatalogCqlState(relation)).toEqual({
            query: relation,
            filters: DEFAULT_CATALOG_FILTERS,
        });
        expect(parseCatalogCqlState(frenchOr)).toEqual({
            query: 'dc.title all "a" OU dc.title all "b"',
            filters: { ...DEFAULT_CATALOG_FILTERS, language: 'fr' },
        });
    });

    it('makes free text and configured prefixed barcodes valid when adding facets', () => {
        const filters = { ...DEFAULT_CATALOG_FILTERS, language: 'fr' };

        expect(buildCatalogCql('harry potter', filters)).toBe(
            'cql.serverChoice all "harry potter" AND (dc.language == "fr")',
        );
        expect(buildCatalogCql('.1234', filters, { barcodePrefixes: ['.', 'BCD-'] })).toBe(
            'bcd.barcode exact ".1234" AND (dc.language == "fr")',
        );
    });

    it('preserves explicit CQL relations when adding facets', () => {
        const filters = { ...DEFAULT_CATALOG_FILTERS, language: 'fr' };
        const query = 'dc.type all "bande"';

        expect(buildCatalogCql(query, filters)).toBe(
            '(dc.type all "bande") AND (dc.language == "fr")',
        );
    });
});
