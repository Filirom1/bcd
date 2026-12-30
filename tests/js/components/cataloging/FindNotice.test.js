import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import FindNotice from '../../../../src/bcd_web_vue/js/components/cataloging/FindNotice.js';
import NoticeEnrichmentReviewModal from '../../../../src/bcd_web_vue/js/components/catalog/NoticeEnrichmentReviewModal.js';

function mountLookup() {
    return mount(FindNotice, {
        global: { mocks: { $t: key => key } }
    });
}

const providerConfiguration = {
    sources: [
        {
            source: 'bnf', label: 'BnF', order: 0, enabled: true, has_enabled_endpoints: true,
            enabled_identifier_types: ['isbn']
        },
        {
            source: 'google_books', label: 'Google Books', order: 1,
            enabled: true, has_enabled_endpoints: true, enabled_identifier_types: ['isbn']
        },
        {
            source: 'sudoc', label: 'SUDOC', order: 2, enabled: true,
            has_enabled_endpoints: true, enabled_identifier_types: ['issn']
        }
    ]
};

const localMiss = (
    inputType = 'isbn',
    sources = inputType === 'text' ? ['bnf', 'google_books', 'sudoc'] : ['bnf', 'google_books']
) => ({
    items: [], total: 0, input_type: inputType,
    identifier_type: inputType === 'isbn' ? 'isbn' : inputType === 'issn' ? 'issn' : null,
    external_sources: sources
});

function mockLocalSearch(...responses) {
    return vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
        if (endpoint === '/catalog/external-sources') return providerConfiguration;
        if (endpoint === '/catalog/notices/search') return responses.shift() ?? localMiss();
        throw new Error(`Unexpected endpoint: ${endpoint}`);
    });
}

afterEach(() => vi.restoreAllMocks());

describe('FindNotice', () => {
    it('uses the standard primary-blue style for the ISBN/notice lookup action', () => {
        const wrapper = mountLookup();

        expect(wrapper.get('.cataloging-search-actions').exists()).toBe(true);
        expect(wrapper.get('.cataloging-search-actions button[type="submit"]').classes())
            .toContain('btn-primary');
    });

    it('normalizes identifiers and classifies unsupported press barcodes', async () => {
        mockLocalSearch();
        const wrapper = mountLookup();
        await flushPromises();

        expect(wrapper.vm.normalizeISBN('978-2 1234-5678-9')).toBe('9782123456789');
        expect(wrapper.vm.normalizeISBN('17629330')).toBe('1762-9330');
        expect(wrapper.vm.classifyInput('3780237306003').kind).toBe('unsupported_barcode');
        expect(wrapper.vm.classifyInput('9771144165005', providerConfiguration.sources)).toMatchObject({
            kind: 'ean977', identifierType: 'issn', sources: ['sudoc']
        });
        expect(wrapper.vm.classifyInput('Le Petit Prince', providerConfiguration.sources)).toMatchObject({
            kind: 'text', sources: ['bnf', 'google_books', 'sudoc']
        });
    });

    it('prefills the lookup field from restored route state', () => {
        const wrapper = mount(FindNotice, {
            props: { initialQuery: 'Le Petit Prince' },
            global: { mocks: { $t: key => key } }
        });

        expect(wrapper.vm.query).toBe('Le Petit Prince');
    });

    it('always opens Compare for text searches, even when a provider returns a default result', async () => {
        const get = mockLocalSearch(localMiss('text', [
            'bnf', 'google_books', 'sudoc'
        ]));
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async (_url, body) => (
            body.source === 'bnf'
                ? { status: 'found', source: 'bnf', data: {
                    title: 'Foufours', authors: ['Yann'], publication_year: 2005
                } }
                : { status: 'not_found', source: body.source, items: [] }
        ));
        const wrapper = mount(FindNotice, {
            props: { initialQuery: 'foufours' },
            global: { mocks: { $t: key => key } }
        });

        await wrapper.get('#notice-search-input').trigger('keydown.enter');
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/notices/search', {
            q: 'foufours', limit: 20, offset: 0
        }, { skipGlobalLoading: true });
        expect(post.mock.calls.map(call => call[1].source)).toEqual([
            'bnf', 'google_books', 'sudoc'
        ]);
        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
        expect(wrapper.emitted('review-available').at(-1)).toEqual([true]);
        expect(wrapper.find('[data-testid="external-search-stepper"]').exists()).toBe(false);
        expect(wrapper.vm.openSearchProgress()).toBe(true);
        await flushPromises();
        expect(wrapper.find('[data-testid="external-search-stepper"]').exists()).toBe(true);
        const reviewModal = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(reviewModal.vm.records[0].selectedCandidate.title).toBe('Foufours');
        const candidate = wrapper.vm.candidateReview.records[0].candidates[0];
        expect(candidate.search_criterion).toBe('title');
        expect(candidate.fields.publication_year).toMatchObject({
            identifier_type: null,
            match_score: 1
        });
        const details = reviewModal.find('[data-testid="candidate-match-details"]');
        expect(details.text()).toContain('catalog.notice_enrichment.criteria.title');
        expect(details.text()).toContain('catalog.notice_enrichment.match_score');
        expect(reviewModal.vm.records[0].candidateOptions[0].score).toBe(1);
        expect(wrapper.vm.candidateReview.records[0].has_current_record).toBe(false);

        wrapper.vm.setComparisonCurrentRecord({ publication_year: 2001 });

        expect(wrapper.vm.candidateReview.records[0].has_current_record).toBe(true);
        expect(wrapper.vm.candidateReview.records[0].candidates[0]
            .fields.publication_year.current).toBe(2001);
    });

    it('ranks text-search candidates by title similarity across providers', async () => {
        mockLocalSearch(localMiss('text'));
        vi.spyOn(apiClient, 'post').mockImplementation(async (_url, body) => {
            const results = {
                bnf: [
                    { title: 'Science & vie · la publication Gautier Normand' },
                    { title: 'Destination Jules Verne' }
                ],
                google_books: [{ title: 'Science & vie' }],
                sudoc: [{ title: 'Science & vie' }]
            };
            return {
                status: 'results',
                source: body.source,
                items: results[body.source]
            };
        });
        const wrapper = mount(FindNotice, {
            props: { initialQuery: 'Science & vie' },
            global: { mocks: { $t: key => key } }
        });

        await wrapper.get('#notice-search-input').trigger('keydown.enter');
        await flushPromises();

        const candidates = wrapper.vm.candidateResults;
        expect(candidates.map(candidate => candidate.source)).toEqual([
            'google_books', 'sudoc', 'bnf', 'bnf'
        ]);
        expect(candidates.map(candidate => candidate._score)).toEqual([1, 1, 0.571, 0]);
        expect(wrapper.vm.candidateReview.records[0].candidates[0].search_criterion).toBe('title');
        const details = wrapper.find('[data-testid="candidate-match-details"]');
        expect(details.text()).toContain('catalog.notice_enrichment.criteria.title');
        expect(details.text()).toContain('catalog.notice_enrichment.match_score');
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal).vm.records[0]
            .candidateOptions[0].score).toBe(1);
    });

    it('can refocus the lookup field after returning to cataloging', async () => {
        const wrapper = mount(FindNotice, {
            attachTo: document.body,
            global: { mocks: { $t: key => key } }
        });
        await wrapper.vm.focusQuery();

        expect(document.activeElement).toBe(wrapper.find('input').element);
        wrapper.unmount();
    });

    it('keeps local and provider proposals separate when identifiers match', async () => {
        const get = mockLocalSearch({
            items: [{
                notice_id: 4,
                title: 'Wapiti',
                identifier_type: 'isbn',
                identifier: '9781234567897',
                isbn: '9781234567897',
                cover_image: 'local-wapiti.jpg',
                copies: 12
            }],
            total: 1,
            input_type: 'text',
            external_sources: ['bnf', 'google_books', 'sudoc']
        });
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body) => Promise.resolve(
            body.source === 'bnf'
                ? {
                    status: 'results', source: 'bnf', total: 1,
                    items: [{ title: 'Wapiti', isbn: '9781234567897', _source: 'bnf' }]
                }
                : body.source === 'google_books'
                    ? {
                        status: 'results', source: 'google_books', total: 1,
                        items: [{
                            title: 'Wapiti nouvelle édition',
                            cover_url: 'https://books.example/wapiti.jpg'
                        }]
                    }
                    : { status: 'not_found', source: 'sudoc', items: [] }
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = 'Wapiti';

        await wrapper.vm.search();
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/notices/search', {
            q: 'Wapiti', limit: 20, offset: 0
        }, { skipGlobalLoading: true });
        expect(post.mock.calls.map(call => call[1].source)).toEqual([
            'bnf', 'google_books', 'sudoc'
        ]);
        expect(post.mock.calls.every(call => call[1].include_external_on_local_match)).toBe(true);
        expect(wrapper.vm.localResults[0].title).toBe('Wapiti');
        expect(wrapper.vm.candidateResults).toHaveLength(3);
        expect(wrapper.vm.candidateResults.map(candidate => candidate.source)).toEqual([
            'local', 'bnf', 'google_books'
        ]);
        expect(wrapper.vm.showCandidateReview).toBe(true);
        const review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.find('[data-review-approve]').classes()).toContain('btn-success');
        expect(review.find('[data-review-approve]').text()).toContain('cataloging.enrichment_add_copies');
        const reviewOptions = review.vm.records[0].candidateOptions;
        expect(review.findAll('[data-testid="local-candidate-group-heading"]')).toHaveLength(1);
        expect(review.findAll('[data-testid="external-candidate-group-heading"]')).toHaveLength(1);
        expect(review.findAll('[data-testid="local-candidate-group-heading"], [data-testid="external-candidate-group-heading"]')
            .map(heading => heading.attributes('data-testid'))).toEqual([
                'local-candidate-group-heading', 'external-candidate-group-heading'
            ]);
        expect(reviewOptions.map(candidate => candidate.title)).toEqual([
            'Wapiti', 'Wapiti', 'Wapiti nouvelle édition'
        ]);
        expect(reviewOptions.slice(1).map(candidate => candidate.source)).toEqual([
            'bnf', 'google_books'
        ]);
        expect(wrapper.text()).toContain('cataloging.source_bnf');
        expect(wrapper.findAll('.notice-enrichment-review img')[0].attributes('src'))
            .toBe('/covers/local-wapiti.jpg');
        expect(wrapper.findAll('.notice-enrichment-review img')[2].attributes('src'))
            .toBe('https://books.example/wapiti.jpg');
        const coverFrames = wrapper.findAll('[data-testid="candidate-cover-frame"]');
        expect(coverFrames).toHaveLength(3);
        expect(coverFrames.every(frame => frame.element.style.width === '3rem')).toBe(true);
        expect(coverFrames.every(frame => frame.element.style.aspectRatio === '3 / 4')).toBe(true);
        expect(wrapper.findAll('[data-testid="candidate-cover-placeholder"]')).toHaveLength(3);
        await wrapper.findAll('[data-testid="candidate-cover-image"]')[0].trigger('load');
        expect(coverFrames[0].find('[data-testid="candidate-cover-placeholder"]').exists()).toBe(false);
        expect(coverFrames[1].find('[data-testid="candidate-cover-placeholder"]').exists()).toBe(true);
        const localCandidate = reviewOptions.find(
            candidate => candidate.candidate_type === 'local'
        );
        review.vm.selectCandidate('cataloging-lookup', localCandidate.candidate_id);
        review.vm.approve();
        expect(wrapper.emitted('notice-selected')).toEqual([[expect.objectContaining({
            notice_id: 4,
            title: 'Wapiti'
        })]]);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
        expect(wrapper.vm.candidateReview.records[0].selected_candidate_id).toBe('local:4');
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal).vm.records[0]
            .selectedCandidate.candidate_id).toBe('local:4');
    });

    it('routes an exact local title match to the existing notice instead of creating a duplicate', async () => {
        mockLocalSearch({
            items: [{
                notice_id: 38,
                title: 'Foufours a peur du noir',
                authors: ['Yann'],
                publication_year: 1991
            }],
            total: 1,
            input_type: 'text',
            external_sources: ['bnf', 'google_books']
        });
        vi.spyOn(apiClient, 'post').mockImplementation(async (_url, body) => ({
            status: body.source === 'sudoc' ? 'not_found' : 'found',
            source: body.source,
            data: {
                title: 'Foufours a peur du noir',
                authors: ['Yann'],
                publication_year: 1991,
                publisher: body.source === 'bnf' ? 'Publisher BnF' : 'Publisher Google'
            }
        }));
        const wrapper = mountLookup();
        wrapper.vm.query = 'Foufours a peur du noir';

        await wrapper.vm.search();
        await flushPromises();

        expect(wrapper.vm.candidateResults).toHaveLength(3);
        const review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        const bnfCandidate = review.vm.records[0].candidateOptions.find(
            candidate => candidate.source === 'bnf'
        );
        expect(bnfCandidate.matching_local_candidate_id).toBe('local:38');
        review.vm.selectCandidate('cataloging-lookup', bnfCandidate.candidate_id);
        expect(review.get('[data-review-approve]').text()).toContain('cataloging.enrichment_add_copies');
        review.vm.approve();

        expect(wrapper.emitted('notice-selected')).toEqual([[
            expect.objectContaining({ notice_id: 38, title: 'Foufours a peur du noir' })
        ]]);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
    });

    it('defers local ISBN provider searches until Compare is opened', async () => {
        mockLocalSearch({
            items: [{
                notice_id: 12,
                title: 'Local Wapiti',
                isbn: '9782123456789',
                identifier: '9782123456789'
            }],
            total: 1,
            input_type: 'isbn',
            identifier_type: 'isbn',
            normalized_identifier: 'isbn:9782123456789',
            external_sources: ['bnf', 'google_books']
        });
        const pending = {};
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body) => (
            new Promise(resolve => { pending[body.source] = resolve; })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        const searchPromise = wrapper.vm.search();
        await searchPromise;
        await flushPromises();

        expect(post).not.toHaveBeenCalled();
        expect(wrapper.vm.showCandidateReview).toBe(false);
        expect(wrapper.emitted('notice-selected')).toEqual([[
            expect.objectContaining({ notice_id: 12, title: 'Local Wapiti' })
        ]]);
        expect(wrapper.emitted('review-available')).toEqual([[true]]);
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual(['found', 'waiting', 'waiting']);
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(post).toHaveBeenCalledTimes(2);
        expect(post.mock.calls.every(call => call[1].include_external_on_local_match)).toBe(true);
        let review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.vm.records[0].selectedCandidate.candidate_type).toBe('local');
        expect(wrapper.find('[data-testid="external-search-status"]').exists()).toBe(false);
        expect(wrapper.vm.openSearchProgress()).toBe(true);
        await flushPromises();
        expect(wrapper.find('[data-testid="external-search-status"]')
            .text()).toContain('cataloging.external_searching');

        pending.bnf({ status: 'found', source: 'bnf', data: {
            title: 'BnF Wapiti edition', isbn: '9782123456789'
        } });
        await flushPromises();
        review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.vm.records[0].candidateOptions).toHaveLength(2);
        expect(review.vm.records[0].selectedCandidate.candidate_type).toBe('local');
        expect(review.find('[data-review-approve]').element.disabled).toBe(false);
        const bnfCandidate = review.vm.records[0].candidateOptions.find(
            candidate => candidate.source === 'bnf'
        );
        review.vm.selectCandidate('cataloging-lookup', bnfCandidate.candidate_id);

        pending.google_books({ status: 'found', source: 'google_books', data: {
            title: 'Google Wapiti edition', isbn: '9782123456789'
        } });
        await flushPromises();

        review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.vm.records[0].candidateOptions.map(candidate => candidate.title)).toEqual([
            'Local Wapiti', 'BnF Wapiti edition', 'Google Wapiti edition'
        ]);
        expect(review.vm.records[0].candidateOptions.slice(1)
            .map(candidate => candidate.external_identifier)).toEqual([
                '9782123456789', '9782123456789'
            ]);
        expect(review.vm.records[0].selectedCandidate.source).toBe('bnf');
        expect(review.find('[data-review-approve]').element.disabled).toBe(false);
        expect(wrapper.vm.openSearchProgress()).toBe(true);
        await flushPromises();
        expect(wrapper.find('[data-testid="external-search-status"]')
            .text()).toContain('cataloging.external_search_complete');
        expect(wrapper.findAll('[data-testid="workflow-step-count"]').map(count => count.text()))
            .toEqual(['(1)', '(1)', '(1)']);
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(wrapper.find('[data-testid="external-search-status"]').exists()).toBe(false);
        review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        const googleCandidate = review.vm.records[0].candidateOptions.find(
            candidate => candidate.source === 'google_books'
        );
        review.vm.selectCandidate('cataloging-lookup', googleCandidate.candidate_id);
        expect(review.get('[data-review-approve]').text()).toContain('cataloging.enrichment_add_copies');
        review.vm.approve();
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
        expect(wrapper.emitted('notice-selected')).toHaveLength(2);
        expect(wrapper.emitted('notice-selected')[1][0]).toMatchObject({
            notice_id: 12, title: 'Local Wapiti'
        });
    });

    it('does not start local ISBN provider searches until Compare is opened', async () => {
        mockLocalSearch({
            items: [{ notice_id: 13, title: 'Local notice', isbn: '9782123456789' }],
            total: 1,
            input_type: 'isbn',
            identifier_type: 'isbn',
            normalized_identifier: 'isbn:9782123456789',
            external_sources: ['bnf', 'google_books']
        });
        const pending = {};
        const signals = {};
        vi.spyOn(apiClient, 'post').mockImplementation((_url, body, _params, options) => (
            new Promise(resolve => {
                pending[body.source] = resolve;
                signals[body.source] = options.signal;
            })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';
        const searchPromise = wrapper.vm.search();
        await searchPromise;
        await flushPromises();

        expect(wrapper.emitted('notice-selected')).toEqual([[
            expect.objectContaining({ notice_id: 13, title: 'Local notice' })
        ]]);
        expect(wrapper.vm.showCandidateReview).toBe(false);
        expect(apiClient.post).not.toHaveBeenCalled();
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(signals.bnf.aborted).toBe(false);
        expect(signals.google_books.aborted).toBe(false);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal)
            .vm.records[0].selectedCandidate.title).toBe('Local notice');
        wrapper.vm.cancelCandidateReview();
        expect(signals.bnf.aborted).toBe(true);
        expect(signals.google_books.aborted).toBe(true);

        pending.bnf({ status: 'not_found', source: 'bnf', items: [] });
        pending.google_books({ status: 'not_found', source: 'google_books', items: [] });
        await flushPromises();
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
    });

    it('routes a locally known ISSN directly to adding copies', async () => {
        mockLocalSearch({
            items: [{ notice_id: 15, title: 'Local periodical', issn: '1163-7706', identifier_type: 'issn' }],
            total: 1,
            input_type: 'issn',
            identifier_type: 'issn',
            external_sources: ['sudoc']
        });
        vi.spyOn(apiClient, 'post').mockResolvedValue({ status: 'not_found', source: 'sudoc' });
        const wrapper = mountLookup();
        wrapper.vm.query = '1163-7706';

        await wrapper.vm.search();
        await flushPromises();

        expect(wrapper.emitted('notice-selected')).toEqual([[
            expect.objectContaining({ notice_id: 15, title: 'Local periodical' })
        ]]);
        expect(apiClient.post).not.toHaveBeenCalled();
        expect(wrapper.emitted('review-available').at(-1)).toEqual([true]);
        expect(wrapper.vm.candidateReview.records[0].candidates[0].candidate_type).toBe('local');
    });

    it('allows force-continuing with a secondary-provider proposal while the priority provider is pending', async () => {
        mockLocalSearch(localMiss());
        const pending = {};
        const signals = {};
        vi.spyOn(apiClient, 'post').mockImplementation((_url, body, _params, options) => (
            new Promise(resolve => {
                pending[body.source] = resolve;
                signals[body.source] = options.signal;
            })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';
        const searchPromise = wrapper.vm.search();
        await flushPromises();

        pending.google_books({ status: 'found', source: 'google_books', data: {
            title: 'Available Google proposal', isbn: '9782123456789'
        } });
        await flushPromises();
        expect(wrapper.find('[data-testid="force-continue-search"]').exists()).toBe(true);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();

        await wrapper.get('[data-testid="force-continue-search"]').trigger('click');
        expect(wrapper.emitted('lookup-success')?.[0][0].title).toBe('Available Google proposal');
        expect(signals.bnf.aborted).toBe(true);
        expect(wrapper.vm.sourceStates.find(state => state.source === 'bnf').status).toBe('skipped');

        pending.bnf({ status: 'not_found', source: 'bnf' });
        await searchPromise;
    });

    it('advances when the priority ISBN provider finds a proposal without waiting for the secondary provider', async () => {
        mockLocalSearch(localMiss('isbn', ['bnf', 'google_books']));
        const pending = {};
        const signals = {};
        vi.spyOn(apiClient, 'post').mockImplementation((_url, body, _params, options) => (
            new Promise(resolve => {
                pending[body.source] = resolve;
                signals[body.source] = options.signal;
            })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';
        const searchPromise = wrapper.vm.search();
        await flushPromises();

        expect(wrapper.vm.showCandidateReview).toBe(false);
        const pendingReview = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(pendingReview.vm.records[0].candidateOptions).toHaveLength(0);
        expect(pendingReview.find('[data-testid="candidate-waiting"]').exists()).toBe(true);
        expect(pendingReview.find('[data-review-approve]').element.disabled).toBe(true);
        expect(wrapper.find('[data-testid="external-search-status"]').exists()).toBe(true);
        pending.bnf({ status: 'found', source: 'bnf', data: {
            title: 'First ISBN proposal', isbn: '9782123456789', authors: ['First Author']
        } });
        await flushPromises();

        expect(wrapper.vm.showCandidateReview).toBe(false);
        expect(wrapper.emitted('lookup-success')?.[0][0].title).toBe('First ISBN proposal');
        expect(signals.google_books.aborted).toBe(true);
        expect(wrapper.vm.sourceStates.find(state => state.source === 'google_books').status)
            .toBe('skipped');
        const sourceStepper = wrapper.get('[data-testid="external-search-stepper"]');
        expect(sourceStepper.classes()).toEqual(expect.arrayContaining(['d-flex', 'flex-wrap', 'gap-1']));
        const sourceStatusChips = sourceStepper.findAll('[data-testid="workflow-step"]');
        expect(sourceStatusChips[0].classes()).toContain('border-warning');
        expect(sourceStatusChips[1].classes()).toContain('border-success');
        expect(sourceStatusChips[2].classes()).toContain('border-secondary');

        pending.google_books({ status: 'not_found', source: 'google_books' });
        await searchPromise;
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal)
            .find('[data-testid="proposed-field-review"]').exists()).toBe(true);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal).vm.records[0]
            .selectedCandidate.title).toBe('First ISBN proposal');
    });

    it('runs the identifier lookup on Enter from the scanner field', async () => {
        const get = mockLocalSearch({
            items: [], total: 0, input_type: 'unsupported_barcode', external_sources: []
        });
        const wrapper = mountLookup();
        wrapper.vm.query = '3780237306003';

        await wrapper.get('#notice-search-input').trigger('keydown.enter');
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/notices/search', {
            q: '3780237306003', limit: 20, offset: 0
        }, { skipGlobalLoading: true });
    });

    it('searches for Wapiti after an unsupported press barcode', async () => {
        const get = mockLocalSearch(
            { items: [], total: 0, input_type: 'unsupported_barcode', external_sources: [] },
            { items: [{ notice_id: 7, title: 'Wapiti' }], total: 1, input_type: 'text', external_sources: [] }
        );
        const wrapper = mountLookup();
        wrapper.vm.query = '3780237306003';

        await wrapper.vm.search();
        await flushPromises();
        expect(wrapper.emitted('unsupported-barcode')).toEqual([[{ barcode: '3780237306003' }]]);

        wrapper.vm.titleQuery = 'Wapiti';
        await wrapper.vm.searchTitle();
        await flushPromises();

        expect(get).toHaveBeenLastCalledWith('/catalog/notices/search', {
            q: 'Wapiti', limit: 20, offset: 0
        }, { skipGlobalLoading: true });
        expect(wrapper.vm.localResults[0].title).toBe('Wapiti');
    });

    it('runs the title search on Enter', async () => {
        const get = mockLocalSearch({
            items: [], total: 0, input_type: 'text', external_sources: []
        });
        const wrapper = mountLookup();
        wrapper.vm.query = '3780237306003';
        wrapper.vm.classification = wrapper.vm.classifyInput(wrapper.vm.query);
        wrapper.vm.titleQuery = 'Wapiti';
        await wrapper.vm.$nextTick();

        await wrapper.get('#title-search-input').trigger('keydown.enter');
        await flushPromises();

        expect(get).toHaveBeenCalledWith('/catalog/notices/search', {
            q: 'Wapiti', limit: 20, offset: 0
        }, { skipGlobalLoading: true });
    });

    it('searches BnF and Google Books concurrently and reuses the enrichment review for multiple proposals', async () => {
        mockLocalSearch(localMiss());
        const pending = {};
        const signals = {};
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body, _params, options) => (
            new Promise(resolve => {
                pending[body.source] = resolve;
                signals[body.source] = options.signal;
            })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        const searchPromise = wrapper.vm.search();
        await flushPromises();

        expect(post.mock.calls.map(call => call[1].source)).toEqual(['bnf', 'google_books']);
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual(['not_found', 'searching', 'searching']);
        expect(post.mock.calls.map(call => call[1].source)).not.toContain('sudoc');
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();

        pending.google_books({ status: 'found', source: 'google_books', data: {
            title: 'Google book', authors: ['Google Author'], publisher: 'Google Publisher'
        } });
        await flushPromises();
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
        expect(signals.bnf.aborted).toBe(false);

        pending.bnf({ status: 'found', source: 'bnf', data: {
            title: 'BnF book', authors: ['BnF Author'], publisher: 'BnF Publisher'
        } });
        await searchPromise;

        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual(['not_found', 'found', 'found']);
        const review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.exists()).toBe(true);
        expect(review.vm.records[0].candidateOptions.map(candidate => candidate.source))
            .toEqual(['bnf', 'google_books']);
        const googleCandidate = review.vm.records[0].candidateOptions[1];
        review.vm.selectCandidate('cataloging-lookup', googleCandidate.candidate_id);
        review.vm.setFieldChoice(`cataloging-lookup:${googleCandidate.candidate_id}:publisher`, 'use_proposed');
        review.vm.approve();

        expect(wrapper.emitted('lookup-success')).toEqual([[
            expect.objectContaining({
                title: 'Google book',
                authors: ['Google Author'],
                publisher: 'Google Publisher',
                _source: 'google_books'
            })
        ]]);
    });

    it('retries one provider and replaces its candidate before returning to Compare', async () => {
        mockLocalSearch(localMiss('text', ['bnf', 'google_books', 'sudoc']));
        const responses = {
            bnf: [
                { status: 'results', source: 'bnf', items: [{ title: 'Old BnF proposal' }] },
                { status: 'results', source: 'bnf', items: [{ title: 'Updated BnF proposal' }] }
            ],
            google_books: [
                { status: 'results', source: 'google_books', items: [{ title: 'Google proposal' }] }
            ],
            sudoc: [{ status: 'not_found', source: 'sudoc' }]
        };
        const post = vi.spyOn(apiClient, 'post').mockImplementation(async (_url, body) =>
            responses[body.source].shift()
        );
        const wrapper = mountLookup();
        wrapper.vm.query = 'Wapiti';

        await wrapper.vm.search();
        await flushPromises();
        expect(wrapper.vm.candidateResults.map(candidate => candidate.title)).toEqual([
            'Old BnF proposal', 'Google proposal'
        ]);
        wrapper.vm.openSearchProgress();
        await wrapper.vm.$nextTick();

        const bnfStep = wrapper.findAll('[data-testid="workflow-step"]')[1];
        expect(bnfStep.get('button').attributes('aria-label')).toBe('cataloging.retry_source');
        await bnfStep.get('button').trigger('click');
        await flushPromises();

        expect(post.mock.calls.map(call => call[1].source)).toEqual([
            'bnf', 'google_books', 'sudoc', 'bnf'
        ]);
        expect(wrapper.vm.remoteResults.map(candidate => candidate.title)).toEqual([
            'Google proposal', 'Updated BnF proposal'
        ]);
        expect(wrapper.vm.candidateResults.map(candidate => candidate.title)).toEqual([
            'Updated BnF proposal', 'Google proposal'
        ]);
        expect(wrapper.get('[data-testid="back-to-compare"]').exists()).toBe(true);
        await wrapper.get('[data-testid="back-to-compare"]').trigger('click');
        await wrapper.vm.$nextTick();

        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal).vm.records[0]
            .candidateOptions.map(candidate => candidate.title)).toEqual([
                'Updated BnF proposal', 'Google proposal'
            ]);
    });

    it('cancels in-flight provider requests when continuing with manual entry', async () => {
        mockLocalSearch(localMiss());
        const pending = {};
        const signals = {};
        vi.spyOn(apiClient, 'post').mockImplementation((_url, body, _params, options) => (
            new Promise(resolve => {
                pending[body.source] = resolve;
                signals[body.source] = options.signal;
            })
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        const searchPromise = wrapper.vm.search();
        await flushPromises();
        wrapper.vm.switchToManualEntry();

        expect(signals.bnf.aborted).toBe(true);
        expect(signals.google_books.aborted).toBe(true);
        pending.bnf({ status: 'found', data: { title: 'Late BnF result' } });
        pending.google_books({ status: 'found', data: { title: 'Late Google result' } });
        await searchPromise;

        expect(wrapper.emitted('manual-entry')).toHaveLength(1);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
    });

    it('auto-advances when Google Books is the default proposal and keeps Compare opt-in', async () => {
        mockLocalSearch(localMiss());
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body) => Promise.resolve(
            body.source === 'bnf'
                ? { status: 'not_found', source: 'bnf' }
                : { status: 'found', source: 'google_books', data: { title: 'Google book' } }
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        await wrapper.vm.search();
        await flushPromises();

        expect(post.mock.calls.map(call => call[1].source)).toEqual(['bnf', 'google_books']);
        expect(wrapper.emitted('lookup-success')?.[0][0].title).toBe('Google book');
        expect(wrapper.vm.showCandidateReview).toBe(false);
        expect(wrapper.vm.openCandidateReview()).toBe(true);
        await flushPromises();
        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.findComponent(NoticeEnrichmentReviewModal).vm.records[0]
            .selectedCandidate.title).toBe('Google book');
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual(['not_found', 'not_found', 'found']);
    });

    it('uses SUDOC only for an ISSN and for a derived EAN-977 ISSN', async () => {
        mockLocalSearch(
            localMiss('issn', ['sudoc']),
            localMiss('ean977', ['sudoc'])
        );
        const post = vi.spyOn(apiClient, 'post')
            .mockResolvedValueOnce({ status: 'not_found', source: 'sudoc' })
            .mockResolvedValueOnce({ status: 'not_found', source: 'sudoc' });
        const wrapper = mountLookup();

        wrapper.vm.query = '1163-7706';
        await wrapper.vm.search();
        await flushPromises();
        wrapper.vm.query = '9771144165005';
        await wrapper.vm.search();
        await flushPromises();

        expect(post.mock.calls).toHaveLength(2);
        expect(post.mock.calls.every(call => call[1].source === 'sudoc')).toBe(true);
    });

    it('shows the actual provider error in the status chip hover text', async () => {
        mockLocalSearch(localMiss());
        vi.spyOn(apiClient, 'post').mockImplementation(async (_url, body) => body.source === 'google_books'
            ? { status: 'error', source: 'google_books', error: 'HTTP 503: quota exceeded' }
            : { status: 'not_found', source: 'bnf' });
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        await wrapper.vm.search();
        await flushPromises();
        wrapper.vm.openSearchProgress();
        await wrapper.vm.$nextTick();

        const googleBooksStep = wrapper.findAll('[data-testid="workflow-step"]')[2];
        expect(googleBooksStep.attributes('title')).toContain('HTTP 503: quota exceeded');
        expect(googleBooksStep.attributes('aria-label')).toContain('HTTP 503: quota exceeded');
    });

    it('settles both ISBN lookups when BnF is disabled and offers manual entry after misses', async () => {
        mockLocalSearch(localMiss());
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body) => Promise.resolve(
            body.source === 'bnf'
                ? { status: 'disabled', source: 'bnf' }
                : { status: 'not_found', source: 'google_books' }
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = '9782123456789';

        await wrapper.vm.search();
        await flushPromises();

        expect(post.mock.calls.map(call => call[1].source)).toEqual(['bnf', 'google_books']);
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual(['not_found', 'disabled', 'not_found']);
        expect(wrapper.find('[data-testid="search-provider-warning"]').exists()).toBe(true);
        expect(wrapper.vm.openSearchProgress()).toBe(true);
        await flushPromises();
        expect(wrapper.find('[data-testid="search-provider-warning"]').exists()).toBe(true);
        expect(wrapper.findAll('[data-testid="workflow-step"]')[1].classes()).toContain('border-danger');
        expect(wrapper.get('[data-testid="continue-manual-from-progress"]').exists()).toBe(true);
        expect(wrapper.emitted('lookup-not-found')).toBeUndefined();
    });

    it('queries text providers concurrently and keeps their candidates selectable', async () => {
        mockLocalSearch(
            localMiss('text', ['bnf', 'google_books', 'sudoc'])
        );
        const post = vi.spyOn(apiClient, 'post').mockImplementation((_url, body) => Promise.resolve(
            body.source === 'sudoc'
                ? { status: 'not_found', source: 'sudoc', items: [] }
                : {
                    status: 'results',
                    source: body.source,
                    items: [{
                        title: body.source === 'bnf' ? 'Le Petit Prince' : 'Le Petit Prince illustré',
                        _source: body.source,
                        ...(body.source === 'google_books'
                            ? { cover_url: 'https://books.example/cover.jpg' } : {})
                    }],
                    total: 1
                }
        ));
        const wrapper = mountLookup();
        wrapper.vm.query = 'Le Petit Prince';

        const searchPromise = wrapper.vm.search();
        await flushPromises();
        expect(post.mock.calls.map(call => call[1].source)).toEqual([
            'bnf', 'google_books', 'sudoc'
        ]);
        expect(wrapper.vm.sourceStates.map(state => state.status)).toEqual([
            'not_found', 'found', 'found', 'not_found'
        ]);
        await searchPromise;

        expect(wrapper.vm.remoteResults).toHaveLength(2);
        expect(wrapper.vm.candidateResults.map(candidate => candidate.title)).toEqual([
            'Le Petit Prince', 'Le Petit Prince illustré'
        ]);
        expect(wrapper.vm.showCandidateReview).toBe(true);
        expect(wrapper.find('[data-testid="external-search-status"]').exists()).toBe(false);
        expect(wrapper.emitted('lookup-success')).toBeUndefined();
        const review = wrapper.findComponent(NoticeEnrichmentReviewModal);
        expect(review.vm.records[0].selectedCandidate.source).toBe('bnf');
        const googleCandidate = review.vm.records[0].candidateOptions.find(
            candidate => candidate.source === 'google_books'
        );
        review.vm.selectCandidate('cataloging-lookup', googleCandidate.candidate_id);
        review.vm.approve();
        expect(wrapper.emitted('lookup-success')).toEqual([[
            expect.objectContaining({
                title: 'Le Petit Prince illustré',
                _source: 'google_books'
            })
        ]]);
    });

    it('keeps provider status available for retry when text providers return no candidates', async () => {
        mockLocalSearch(
            localMiss('text', ['bnf', 'google_books', 'sudoc'])
        );
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue({
            status: 'not_found',
            items: []
        });
        const wrapper = mountLookup();
        wrapper.vm.query = 'Le Petit Prince';

        await wrapper.vm.search();
        await flushPromises();

        expect(post.mock.calls.map(call => call[1].source)).toEqual([
            'bnf', 'google_books', 'sudoc'
        ]);
        expect(wrapper.vm.showSearchProgress).toBe(true);
        expect(wrapper.get('[data-testid="continue-manual-from-progress"]').exists()).toBe(true);
        expect(wrapper.findAll('[data-testid="workflow-step"]')[1]
            .get('button').attributes('aria-label')).toBe('cataloging.retry_source');
        expect(wrapper.emitted('lookup-not-found')).toBeUndefined();
    });

    it('always exposes manual entry and preserves the scanned value', () => {
        const wrapper = mountLookup();
        wrapper.vm.query = '3780237306003';

        wrapper.vm.switchToManualEntry();

        expect(wrapper.emitted('manual-entry')).toEqual([[
            expect.objectContaining({
                value: '3780237306003', originalInput: '3780237306003'
            })
        ]]);
    });
});
