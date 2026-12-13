import { afterEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import NoticeEnrichmentReviewModal from '../../../../src/bcd_web_vue/js/components/catalog/NoticeEnrichmentReviewModal.js';
import { altHeld } from '../../../../src/bcd_web_vue/js/composables/useKeyboardShortcuts.js';
import { resetTestTranslator, setTestTranslator } from '../../helpers/i18n.js';

const wrappers = [];

function makeRecord(recordId) {
    return {
        record_id: recordId,
        has_current_record: true,
        title: `Book ${recordId}`,
        identifier: 'isbn:9782010000003',
        status: 'found',
        selected_candidate_id: `bnf-${recordId}`,
        candidates: [
            {
                candidate_id: `bnf-${recordId}`,
                source: 'bnf',
                title: `Book ${recordId}`,
                authors: ['Author, Example'],
                publication_year: 2009,
                external_identifier: '9782010000003',
                field_count: 1,
                fields: {
                    publisher: {
                        current: 'Local publisher', proposed: 'BnF publisher', source: 'bnf',
                        identifier_type: 'isbn', match_score: 1
                    }
                }
            },
            {
                candidate_id: `google-${recordId}`,
                source: 'google_books',
                title: `Book ${recordId}`,
                authors: ['Author, Example'],
                external_identifier: '9782010000003',
                field_count: 1,
                fields: {
                    publisher: {
                        current: 'Local publisher', proposed: 'Google publisher', source: 'google_books',
                        identifier_type: 'title_author', match_score: 0.9
                    }
                }
            }
        ]
    };
}

function mountReview(records = [makeRecord(1)], extraProps = {}) {
    const wrapper = mount(NoticeEnrichmentReviewModal, {
        props: { show: true, preview: { records }, lotIndex: 1, lotTotal: 2, ...extraProps },
        global: { stubs: { Modal: true } }
    });
    wrappers.push(wrapper);
    return wrapper;
}

afterEach(() => {
    wrappers.splice(0).forEach(wrapper => wrapper.unmount());
    altHeld.value = false;
    resetTestTranslator();
});

describe('NoticeEnrichmentReviewModal', () => {
    it('shows the selected candidate matching criterion and confidence score', () => {
        setTestTranslator((key, params = {}) => key === 'catalog.notice_enrichment.match_score'
            ? `score: ${params.score}%`
            : key);
        const wrapper = mountReview();
        const details = wrapper.findAll('[data-testid="candidate-match-details"]');

        expect(details[0].text()).toContain('catalog.notice_enrichment.criteria.isbn');
        expect(details[0].text()).toContain('score: 100%');
        expect(details[1].text()).toContain('catalog.notice_enrichment.criteria.title_author');
        expect(details[1].text()).toContain('score: 90%');
    });

    it('shows the notice-selection shortcut hint while Alt is held in cataloging review', () => {
        altHeld.value = true;
        const wrapper = mountReview([makeRecord(1)], { context: 'cataloging' });

        expect(wrapper.get('[data-review-approve]').text()).toContain('N');
    });

    it('hides empty current values in cataloging even when comparing a draft', () => {
        const record = makeRecord(1);
        record.candidates[0].fields.publisher.current = null;
        const wrapper = mountReview([record], { context: 'cataloging' });

        expect(wrapper.find('[data-testid="current-field-value"]').exists()).toBe(false);
        expect(wrapper.get('[data-testid="proposed-field-value"]').classes()).toContain('col-md-10');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.current_value');
        expect(wrapper.text()).toContain('BnF publisher');
    });

    it('shows current values when comparing against an existing cataloging record', () => {
        const record = makeRecord(1);
        record.has_current_record = true;
        record.candidates[0].fields.publisher.current = 'Existing publisher';
        const wrapper = mountReview([record], { context: 'cataloging' });

        expect(wrapper.get('[data-testid="current-field-value"]').text())
            .toContain('Existing publisher');
        expect(wrapper.get('[data-testid="proposed-field-value"]').classes()).toContain('col-md-5');
    });

    it('localizes binding types and edits them using canonical option values', async () => {
        setTestTranslator(key => ({
            'bibliographic.binding_hardcover': 'Relié',
            'bibliographic.binding_paperback': 'Broché',
            'bibliographic.binding_spiral': 'Spirale',
            'bibliographic.binding_other': 'Autre'
        })[key] || key);
        const record = makeRecord(1);
        record.candidates[0].fields = {
            binding_type: {
                current: 'hardcover', proposed: 'paperback', source: 'bnf',
                identifier_type: 'isbn', match_score: 1
            }
        };
        const wrapper = mountReview([record]);

        expect(wrapper.get('[data-testid="current-field-value"]').text()).toContain('Relié');
        expect(wrapper.get('[data-testid="proposed-field-value"]').text()).toContain('Broché');

        await wrapper.get('[data-testid="proposed-field-value"] button').trigger('click');
        const selector = wrapper.get('[data-testid="proposed-field-value"] select');
        expect(selector.element.value).toBe('paperback');
        expect(selector.findAll('option').map(option => option.text()).slice(1)).toEqual([
            'Relié', 'Broché', 'Spirale', 'Autre'
        ]);
        await selector.setValue('hardcover');

        expect(wrapper.vm.records[0].fieldRows[0].value).toBe('hardcover');
    });

    it('edits an empty illustrations value with a typed yes/no selector', async () => {
        const record = makeRecord(1);
        record.candidates[0].fields = {
            has_illustrations: {
                current: null, proposed: true, source: 'bnf',
                identifier_type: 'isbn', match_score: 1
            }
        };
        const wrapper = mountReview([record]);
        wrapper.vm.selectFieldValue(wrapper.vm.records[0].fieldRows[0], 'keep_current');
        await wrapper.vm.$nextTick();

        const selector = wrapper.get('select');
        expect(selector.findAll('option').map(option => option.element.value)).toEqual([
            '', 'true', 'false'
        ]);
        await selector.setValue('false');

        expect(wrapper.vm.records[0].fieldRows[0].value).toBe(false);
    });

    it('pressing Enter approves the selected candidate in cataloging review', () => {
        const wrapper = mountReview([makeRecord(1)], { context: 'cataloging' });

        expect(wrapper.vm.records[0].selectedCandidate.candidate_id).toBe('bnf-1');
        expect(wrapper.find('[data-testid="proposed-field-review"]').exists()).toBe(true);
        expect(wrapper.text()).toContain('catalog.notice_enrichment.current_value');
        expect(wrapper.text()).toContain('catalog.notice_enrichment.proposed_value');

        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(wrapper.emitted('approve')).toBeUndefined();
        document.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter', repeat: true, bubbles: true
        }));
        expect(wrapper.emitted('approve')).toBeUndefined();
        document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }));

        expect(wrapper.emitted('approve')).toHaveLength(1);
        expect(wrapper.emitted('approve')[0][0].candidateSelections).toEqual({});
    });

    it('allows Enter while providers are pending but ignores Enter when editing text', () => {
        const pendingReview = mountReview([makeRecord(1)], {
            context: 'cataloging', pending: true
        });
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }));
        expect(pendingReview.emitted('approve')).toHaveLength(1);

        const review = mountReview([makeRecord(1)], { context: 'cataloging' });
        const input = document.createElement('input');
        input.type = 'text';
        document.body.appendChild(input);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        input.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }));
        expect(review.emitted('approve')).toBeUndefined();
        input.remove();
    });

    it('preserves cataloging choices while external candidates are added', async () => {
        const record = makeRecord(1);
        const wrapper = mountReview([record], { context: 'cataloging', pending: true });
        wrapper.vm.setFieldChoice('selected-field', 'use_proposed');
        wrapper.vm.fieldEdits['selected-field'] = 'Edited value';

        await wrapper.setProps({
            preview: { records: [{
                ...record,
                candidates: [...record.candidates, {
                    candidate_id: 'external:2', candidate_type: 'external', source: 'bnf', fields: {}
                }]
            }] }
        });

        expect(wrapper.vm.fieldChoices['selected-field']).toBe('use_proposed');
        expect(wrapper.vm.fieldEdits['selected-field']).toBe('Edited value');
        expect(wrapper.vm.records[0].candidateOptions).toHaveLength(3);
    });

    it('keeps cataloging Compare compact, shows five proposals first, and reveals the next ones on demand', async () => {
        const record = makeRecord(1);
        record.candidates = Array.from({ length: 7 }, (_, index) => ({
            ...record.candidates[0],
            candidate_id: `proposal-${index + 1}`,
            title: `Proposal ${index + 1}`
        }));
        record.selected_candidate_id = 'proposal-1';
        const wrapper = mountReview([record], { context: 'cataloging' });

        expect(wrapper.vm.records[0].candidateOptions).toHaveLength(5);
        expect(wrapper.findAll('input[type="radio"]')).toHaveLength(5);
        expect(wrapper.text()).not.toContain('cataloging.enrichment_review_heading');
        expect(wrapper.text()).not.toContain('cataloging.enrichment_review_help');
        expect(wrapper.text()).not.toContain('cataloging.enrichment_fields_available');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.page_summary');
        expect(wrapper.find('.card-header').exists()).toBe(false);
        expect(wrapper.get('[data-testid="show-next-candidates"]').exists()).toBe(true);
        expect(wrapper.get('[data-review-approve]').exists()).toBe(true);

        await wrapper.get('[data-testid="show-next-candidates"]').trigger('click');

        expect(wrapper.vm.records[0].candidateOptions).toHaveLength(7);
        expect(wrapper.findAll('input[type="radio"]')).toHaveLength(7);
        expect(wrapper.find('[data-testid="show-next-candidates"]').exists()).toBe(false);
    });

    it('removes lot and candidate summaries while retaining compact policy controls', () => {
        const wrapper = mountReview();
        const policy = wrapper.get('fieldset');

        expect(wrapper.find('[data-testid="enrichment-lot-summary"]').exists()).toBe(false);
        expect(wrapper.find('.card-header').exists()).toBe(false);
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.policy_title');
        expect(policy.find('.form-check:not(.form-switch)').exists()).toBe(true);
        expect(policy.find('#enrichment-policy-fill').exists()).toBe(false);
        expect(wrapper.get('[data-testid="policy-help-icon"]').attributes('title'))
            .toBe('catalog.notice_enrichment.policy_field_help');
        expect(wrapper.get('[data-review-approve]').text()).toContain('common.save');
        expect(wrapper.get('button[aria-label="common.cancel"]').attributes('title')).toBe('common.cancel');
        expect(wrapper.get('[data-review-approve]').find('i').exists()).toBe(false);
        expect(wrapper.get('button[aria-label="common.cancel"]').find('i').exists()).toBe(false);
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.policy_field_help');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.field_value_help');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.candidates');
    });

    it('renders provider cover previews and current-versus-proposed cover choices', async () => {
        const record = makeRecord(1);
        const coverUrl = 'https://books.google.com/books/content?id=google-volume';
        record.candidates[0].cover_url = coverUrl;
        record.candidates[0].external_identifier = null;
        record.candidates[0].fields.cover_image = {
            current: 'current-cover.jpg', proposed: coverUrl, source: 'bnf',
            identifier_type: 'isbn', match_score: 1
        };
        const wrapper = mountReview([record]);

        expect(wrapper.get('[data-testid="candidate-cover-image"]').attributes('src')).toBe(coverUrl);
        const coverRow = wrapper.findAll('.row.border-bottom').find(row => row.text().includes('cover_image'));
        expect(coverRow.get('[data-testid="current-field-value"] img').attributes('src'))
            .toBe('/covers/current-cover.jpg');
        expect(coverRow.get('[data-testid="proposed-field-value"] img').attributes('src'))
            .toBe(coverUrl);

        await coverRow.find('[data-testid="proposed-field-value"] button').trigger('click');
        expect(wrapper.vm.records[0].fieldRows.find(field => field.field === 'cover_image').choice)
            .toBe('use_proposed');
        expect(wrapper.vm.editingFieldKey).toBeNull();
    });

    it('keeps the selected proposal readable and hides technical lookup errors and duplicate metadata', () => {
        const record = makeRecord(1);
        record.error = 'ConnectTimeout';
        const wrapper = mountReview([record]);

        expect(wrapper.find('.card-header').exists()).toBe(false);
        expect(wrapper.text()).toContain('Book 1');
        expect(wrapper.text()).toContain('Author, Example');
        expect(wrapper.text()).toContain('2009');
        expect(wrapper.text().match(/cataloging.source_google_books/g)).toHaveLength(1);
        expect(wrapper.text()).not.toContain('ConnectTimeout');
        expect(wrapper.text()).not.toContain('9782010000003');
        expect(wrapper.text()).not.toContain('100%');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.candidate_fields_short');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.best_candidate');
        expect(wrapper.text()).not.toContain('catalog.notice_enrichment.candidates');
    });

    it('keeps fill-missing as the default and offers overwrite through one switch', async () => {
        const wrapper = mountReview();
        const overwrite = wrapper.get('#enrichment-policy-overwrite');

        expect(wrapper.vm.policy).toBe('fill_missing');
        expect(overwrite.attributes('type')).toBe('checkbox');
        expect(overwrite.element.checked).toBe(false);

        await overwrite.setValue(true);
        expect(wrapper.vm.policy).toBe('overwrite');
        await overwrite.setValue(false);
        expect(wrapper.vm.policy).toBe('fill_missing');
    });

    it('shows candidate metadata and computes field actions for fill-missing by default', () => {
        const wrapper = mountReview();

        expect(wrapper.vm.policy).toBe('fill_missing');
        expect(wrapper.vm.pageRecords[0].candidateOptions).toHaveLength(2);
        expect(wrapper.vm.pageRecords[0].candidateOptions[0].selected).toBe(true);
        expect(wrapper.vm.pageRecords[0].fieldRows[0].willApply).toBe(false);
        expect(wrapper.vm.pageRecords[0].fieldRows[0].action).toBe('keep_current');
        expect(wrapper.vm.applicableCount).toBe(0);
        expect(wrapper.vm.pageRecords[0].candidateOptions[0].fieldRows[0].field).toBe('publisher');
    });

    it('auto-grows description textareas and hides their internal scrollbar', () => {
        const wrapper = mountReview();
        const textarea = { value: 'A long description', scrollHeight: 132, style: {} };

        wrapper.vm.handleDescriptionInput('1:bnf-1:description:use_proposed', { target: textarea });

        expect(wrapper.vm.fieldEdits['1:bnf-1:description:use_proposed']).toBe('A long description');
        expect(textarea.style).toEqual({
            height: '132px',
            overflowY: 'hidden',
            resize: 'none'
        });
    });

    it('uses the lot-wide preset as default and permits per-field overrides', () => {
        const wrapper = mountReview();
        wrapper.vm.policy = 'overwrite';
        expect(wrapper.vm.pageRecords[0].fieldRows[0].willApply).toBe(true);
        expect(wrapper.vm.applicableCount).toBe(1);

        wrapper.vm.setFieldChoice('1:bnf-1:publisher', 'keep_current');
        expect(wrapper.vm.pageRecords[0].fieldRows[0].willApply).toBe(false);
        expect(wrapper.vm.applicableCount).toBe(0);

        wrapper.vm.policy = 'fill_missing';
        wrapper.vm.setFieldChoice('1:bnf-1:publisher', 'use_proposed');
        expect(wrapper.vm.pageRecords[0].fieldRows[0].willApply).toBe(true);
    });

    it('allows selecting an alternative whole-document candidate and emits field choices', () => {
        const wrapper = mountReview();
        wrapper.vm.selectCandidate(1, 'google-1');
        wrapper.vm.setFieldChoice('1:google-1:publisher', 'use_proposed');
        wrapper.vm.approve();

        expect(wrapper.vm.pageRecords[0].selectedCandidate.candidate_id).toBe('google-1');
        expect(wrapper.emitted('approve')[0][0]).toEqual({
            policy: 'fill_missing',
            fieldChoices: { '1:google-1:publisher': 'use_proposed' },
            fieldEdits: {},
            candidateSelections: { 1: 'google-1' }
        });
    });

    it('selects and opens either value for inline editing', () => {
        const wrapper = mountReview();
        let row = wrapper.vm.pageRecords[0].fieldRows[0];

        wrapper.vm.selectFieldValue(row, 'keep_current');
        wrapper.vm.setFieldEdit(row.currentEditKey, 'Edited local publisher');
        row = wrapper.vm.pageRecords[0].fieldRows[0];
        expect(row.choice).toBe('keep_current');
        expect(row.willApply).toBe(true);
        expect(wrapper.vm.fieldEdits[row.currentEditKey]).toBe('Edited local publisher');

        wrapper.vm.selectFieldValue(row, 'use_proposed');
        row = wrapper.vm.pageRecords[0].fieldRows[0];
        expect(row.choice).toBe('use_proposed');
        expect(wrapper.vm.editingFieldKey).toBe(row.proposedEditKey);
    });

    it('keeps the lot-wide policy when the next lot preview is loaded', async () => {
        const wrapper = mountReview();
        wrapper.vm.policy = 'overwrite';
        await wrapper.setProps({ preview: { records: [makeRecord(2)] } });

        expect(wrapper.vm.policy).toBe('overwrite');
        expect(wrapper.vm.currentPage).toBe(1);
        expect(wrapper.vm.fieldChoices).toEqual({});
    });

    it('paginates notice cards in pages of ten and emits stop', () => {
        const wrapper = mountReview(Array.from({ length: 11 }, (_, index) => makeRecord(index + 1)));
        expect(wrapper.vm.pageRecords).toHaveLength(10);
        expect(wrapper.vm.pageCount).toBe(2);
        wrapper.vm.nextPage();
        expect(wrapper.vm.currentPage).toBe(2);
        expect(wrapper.vm.pageRecords).toHaveLength(1);
        wrapper.vm.cancel();
        expect(wrapper.emitted('cancel')).toHaveLength(1);
    });
});
