import { describe, expect, it } from 'vitest';

import cases from '../../../src/shared/cql_parser_cases.json';
import { buildUsageCql } from '../../../src/bcd_web_vue/js/utils/usageCql.js';

const builderCases = cases.filter(({ builder }) => builder);

describe('usage CQL generation uses standard CQL syntax', () => {
    it.each(builderCases)('$name', ({ source, builder }) => {
        expect(buildUsageCql(builder)).toBe(source);
    });

    it('preserves compiled text-field filters alongside graphical filters', () => {
        expect(buildUsageCql({
            filters: { shelf: ['BD-A'] },
            filterLabels: { shelf: { 'BD-A': 'BD-A' } },
            searchFieldsAll: { title: ['Les aventures'] },
            searchFieldIndexes: { title: 'dc.title' },
        })).toBe('bcd.shelf ==/ignorecase "BD-A" AND dc.title all "Les aventures"');
    });

    it('rebuilds independent same-field conditions and discrete publication years', () => {
        expect(buildUsageCql({
            searchFieldConditions: [
                { field: 'subject', relation: '=', values: ['chat'] },
                { field: 'subject', relation: '=', values: ['chien'] },
                { field: 'publication_year', relation: 'year', values: [2010, 2015] },
            ],
            searchFieldIndexes: { subject: 'dc.subject' },
        })).toBe(
            'dc.subject = "chat" AND dc.subject = "chien" AND (dc.date = 2010 OR dc.date = 2015)',
        );
    });

    it('matches a normalized facet key when its display label is not loaded', () => {
        expect(buildUsageCql({ filters: { shelf: ['bd-a'] } }))
            .toBe('bcd.shelf ==/ignorecase "bd-a"');
    });

    it('keeps line searches as any clauses so numeric terms remain text', () => {
        expect(buildUsageCql({
            search: '1984\norwell',
            searchMode: 'lines',
        })).toBe('cql.serverChoice any "1984"\nOR cql.serverChoice any "orwell"');
    });

    it('preserves AND groups for repeated CQL any and server-choice equality clauses', () => {
        expect(buildUsageCql({
            searchFieldsAnyGroups: [
                { subject: ['chat'] },
                { subject: ['chien'] },
            ],
            searchAnyGroups: [
                { relation: '=', values: ['a'] },
                { relation: '=', values: ['b'] },
            ],
            searchFieldIndexes: { subject: 'dc.subject' },
        })).toBe(
            'cql.serverChoice = "a" AND cql.serverChoice = "b" AND dc.subject any "chat" AND dc.subject any "chien"',
        );
    });

    it('rebuilds exact and all server-choice groups without broadening them', () => {
        expect(buildUsageCql({
            searchAnyGroups: [
                { relation: 'exact', values: ['a'] },
                { relation: 'exact', values: ['b'] },
                { relation: 'all', values: ['a', 'b'] },
                { relation: 'all', values: ['c', 'd'] },
            ],
        })).toBe(
            'cql.serverChoice exact "a" AND cql.serverChoice exact "b" '
            + 'AND (cql.serverChoice all "a" OR cql.serverChoice all "b") '
            + 'AND (cql.serverChoice all "c" OR cql.serverChoice all "d")',
        );
    });

    it('rebuilds prefix-stripped barcode lists with the explicit any relation', () => {
        expect(buildUsageCql({
            barcodeConstraints: [['101', '102']],
            sortBy: 'loans',
            direction: 'desc',
        })).toBe('bcd.barcode any "101 102" sortBy stats.loanCount/sort.descending');
    });

    it('keeps decimal range bounds strict when rebuilding CQL', () => {
        expect(buildUsageCql({
            advanced: { rotation_min: '2', rotation_max: '5' },
            strictBounds: { rotation_min: '>' },
        })).toBe('stats.rotation > "2" AND stats.rotation <= "5"');
    });

    it('uses OR when including records missing a publication year alongside a year range', () => {
        expect(buildUsageCql({
            advanced: {
                publication_year_min: '2000',
                publication_year_max: '2001',
                include_missing_publication_year: true,
            },
        })).toBe('(dc.date within "2000 2001" OR bcd.missingPublicationYear = "true")');
    });

    it('omits compiled constraints for the facet currently being counted', () => {
        expect(buildUsageCql({
            searchFieldsAll: { type: ['Livre'], title: ['Les aventures'] },
            searchFieldIndexes: { type: 'dc.type', title: 'dc.title' },
            searchFieldOptions: { type: 'medium_type', title: null },
            omitField: 'medium_type',
        })).toBe('dc.title all "Les aventures"');
    });

    it('keeps negative CQL constraints when counting their own facet', () => {
        expect(buildUsageCql({
            excludeFilters: { author: ['Mr Tan'] },
            omitField: 'author',
        })).toBe('dc.creator <> "Mr Tan"');
        expect(buildUsageCql({
            searchFieldsNone: { creator: ['Mr Tan'] },
            searchFieldIndexes: { creator: 'dc.creator' },
            searchFieldOptions: { creator: 'author' },
            omitField: 'author',
        })).toBe('dc.creator <> "Mr Tan"');
    });

    it('preserves excluded facet filters alongside the other query constraints', () => {
        expect(buildUsageCql({
            filters: { medium_type: ['BD'] },
            filterLabels: { medium_type: { BD: 'Bande dessinée' } },
            excludeFilters: { author: ['Mr Tan'] },
            omitField: 'author',
        })).toBe('dc.type ==/ignorecase "Bande dessinée" NOT dc.creator == "Mr Tan"');
    });

    it('keeps case-sensitive CQL distinct from a case-insensitive graphical facet', () => {
        expect(buildUsageCql({
            filters: { medium_type: ['Livre'] },
            searchFieldsExact: { type: ['Livre'] },
            searchFieldIndexes: { type: 'dc.type' },
        })).toBe('dc.type ==/ignorecase "Livre" AND dc.type exact "Livre"');
    });
});
