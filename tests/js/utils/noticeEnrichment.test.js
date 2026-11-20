import { describe, expect, it } from 'vitest';

import {
    buildNoticeEnrichmentApplyPayload,
    formatEditableValue,
    parseEditedValue,
    NOTICE_ENRICHMENT_LOT_SIZE,
    splitRecordIdsIntoLots
} from '../../../src/bcd_web_vue/js/utils/noticeEnrichment.js';

const preview = {
    records: [
        {
            record_id: 7,
            selected_candidate_id: 'bnf:isbn:one',
            candidates: [
                {
                    candidate_id: 'bnf:isbn:one',
                    fields: {
                        publisher: {
                            current: 'Local publisher', proposed: 'BnF publisher', source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        },
                        description: {
                            current: null, proposed: 'BnF summary', source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        }
                    }
                },
                {
                    candidate_id: 'google:title:two',
                    fields: {
                        publisher: {
                            current: 'Local publisher', proposed: 'Google publisher', source: 'google_books',
                            identifier_type: 'title_author', match_score: 0.9
                        }
                    }
                }
            ]
        },
        { record_id: 8, candidates: [], selected_candidate_id: null }
    ]
};

describe('notice enrichment helpers', () => {
    it('deduplicates notice IDs and creates ordered lots of ten', () => {
        const ids = Array.from({ length: 25 }, (_, index) => index + 1);
        expect(NOTICE_ENRICHMENT_LOT_SIZE).toBe(10);
        expect(splitRecordIdsIntoLots([...ids, 1])).toEqual([
            ids.slice(0, 10), ids.slice(10, 20), ids.slice(20)
        ]);
    });

    it('builds a fill-missing payload from the selected whole-document candidate', () => {
        expect(buildNoticeEnrichmentApplyPayload(preview, ['publisher', 'description'])).toEqual({
            fields: ['publisher', 'description'],
            records: [{
                record_id: 7,
                candidate_id: 'bnf:isbn:one',
                values: {
                    description: {
                        value: 'BnF summary', expected_current: null, source: 'bnf',
                        identifier_type: 'isbn', match_score: 1,
                        apply_mode: 'fill_missing'
                    }
                }
            }]
        });
    });

    it('includes a validated provider cover selection only when the proposal is approved', () => {
        const coverPreview = {
            records: [{
                record_id: 20,
                selected_candidate_id: 'bnf:cover',
                candidates: [{
                    candidate_id: 'bnf:cover',
                    source: 'bnf',
                    external_identifier: '9782010000003',
                    cover_url: 'https://openapi.bnf.fr/couverture/image/cover',
                    fields: {
                        cover_image: {
                            current: null,
                            proposed: 'https://openapi.bnf.fr/couverture/image/cover',
                            source: 'bnf', identifier_type: 'isbn', match_score: 1
                        }
                    }
                }]
            }]
        };

        expect(buildNoticeEnrichmentApplyPayload(coverPreview, ['cover_image']).records[0].values.cover_image)
            .toMatchObject({
                value: 'https://openapi.bnf.fr/couverture/image/cover',
                expected_current: null,
                source: 'bnf',
                cover_selection: {
                    source: 'bnf',
                    identifier_type: 'isbn',
                    identifier: '9782010000003',
                    cover_url: 'https://openapi.bnf.fr/couverture/image/cover'
                }
            });
        expect(buildNoticeEnrichmentApplyPayload(
            coverPreview, ['cover_image'], 'overwrite', {}, { '20:bnf:cover:cover_image': 'keep_current' }
        ).records).toEqual([]);
    });

    it('uses field choices to keep or overwrite independently of the lot-wide preset', () => {
        expect(buildNoticeEnrichmentApplyPayload(
            preview,
            ['publisher'],
            'fill_missing',
            { 7: 'google:title:two' },
            { '7:google:title:two:publisher': 'use_proposed' }
        )).toEqual({
            fields: ['publisher'],
            records: [{
                record_id: 7,
                candidate_id: 'google:title:two',
                values: {
                    publisher: {
                        value: 'Google publisher', expected_current: 'Local publisher', source: 'google_books',
                        identifier_type: 'title_author', match_score: 0.9,
                        apply_mode: 'overwrite'
                    }
                }
            }]
        });

        expect(buildNoticeEnrichmentApplyPayload(
            preview,
            ['publisher'],
            'overwrite',
            { 7: 'bnf:isbn:one' },
            { '7:bnf:isbn:one:publisher': 'keep_current' }
        ).records).toEqual([]);
    });

    it('applies edited current or proposed text and parses list and numeric fields', () => {
        const editablePreview = {
            records: [{
                record_id: 12,
                selected_candidate_id: 'bnf:exact',
                candidates: [{
                    candidate_id: 'bnf:exact',
                    fields: {
                        publisher: {
                            current: 'Local House', proposed: 'External House', source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        },
                        authors: {
                            current: ['Old Author'], proposed: ['New Author'], source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        },
                        keywords: {
                            current: null, proposed: ['catalog'], source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        },
                        page_count: {
                            current: null, proposed: 100, source: 'bnf',
                            identifier_type: 'isbn', match_score: 1
                        }
                    }
                }]
            }]
        };
        const key = '12:bnf:exact:publisher';
        const result = buildNoticeEnrichmentApplyPayload(
            editablePreview,
            ['publisher', 'authors', 'keywords', 'page_count'],
            'fill_missing',
            {},
            { [key]: 'keep_current', '12:bnf:exact:authors': 'use_proposed' },
            {
                [`${key}:keep_current`]: 'Local House Editions',
                '12:bnf:exact:authors:use_proposed': 'New Author; Guest Author',
                '12:bnf:exact:keywords:use_proposed': 'catalog; fiction',
                '12:bnf:exact:page_count:use_proposed': '128'
            }
        );

        expect(result.records[0].values).toEqual({
            publisher: {
                value: 'Local House Editions', expected_current: 'Local House', source: 'bnf', identifier_type: 'isbn',
                match_score: 1, apply_mode: 'overwrite', manual_edit: true
            },
            authors: {
                value: ['New Author', 'Guest Author'], expected_current: ['Old Author'], source: 'bnf', identifier_type: 'isbn',
                match_score: 1, apply_mode: 'overwrite', manual_edit: true
            },
            keywords: {
                value: ['catalog', 'fiction'], expected_current: null, source: 'bnf', identifier_type: 'isbn',
                match_score: 1, apply_mode: 'fill_missing', manual_edit: true
            },
            page_count: {
                value: 128, expected_current: null, source: 'bnf', identifier_type: 'isbn',
                match_score: 1, apply_mode: 'fill_missing', manual_edit: true
            }
        });
        expect(formatEditableValue(['One', 'Two'])).toBe('One; Two');
    });

    it('round-trips author names containing commas when a list field is edited', () => {
        const displayed = formatEditableValue(['Hugo, Victor', 'Duras, Marguerite']);

        expect(displayed).toBe('Hugo, Victor; Duras, Marguerite');
        expect(parseEditedValue('authors', 'Hugo, Victor; Duras, Marguerite-Louise')).toEqual([
            'Hugo, Victor', 'Duras, Marguerite-Louise'
        ]);
    });
});
