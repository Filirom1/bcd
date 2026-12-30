import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import BibliographicForm from '../../../../src/bcd_web_vue/js/components/cataloging/BibliographicForm.js';
import CoverPickerModal from '../../../../src/bcd_web_vue/js/components/cataloging/CoverPickerModal.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';
import { resetOpenApiDocumentCache } from '../../../../src/bcd_web_vue/js/api/openapiConstraints.js';

const mountedWrappers = [];

function mountForm(props = {}, { renderFields = false } = {}) {
    const wrapper = mount(BibliographicForm, {
        props,
        global: {
            stubs: renderFields ? {} : { BibliographicFields: true },
            mocks: { $t: key => key }
        }
    });
    mountedWrappers.push(wrapper);
    return wrapper;
}

beforeEach(() => {
    resetOpenApiDocumentCache();
    vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
        if (endpoint !== '/openapi.json') return {};
        const properties = {
            isbn: { type: 'string', maxLength: 22 },
            title: { type: 'string', maxLength: 500 },
            subtitle: { type: 'string', maxLength: 500 },
            publisher: { type: 'string', maxLength: 200 },
            collection: { type: 'string', maxLength: 200 },
            series_number: { type: 'string', maxLength: 50 },
            language: { type: 'string', maxLength: 10 },
            country_code: { type: 'string', maxLength: 5 },
            level: { type: 'string', maxLength: 50 },
            medium_type: { type: 'string', maxLength: 50 },
            dimensions: { type: 'string', maxLength: 50 },
            physical_size: { type: 'string', maxLength: 100 },
            cover_image: { type: 'string', maxLength: 50 }
        };
        const body = { content: { 'application/json': { schema: { $ref: '#/components/schemas/RecordWrite' } } } };
        return {
            paths: {
                '/api/v1/catalog/bibliographic': { post: { requestBody: body } },
                '/api/v1/catalog/records/{record_id}': { patch: { requestBody: body } }
            },
            components: { schemas: { RecordWrite: { type: 'object', properties } } }
        };
    });
    useNotification().clear();
});

afterEach(() => {
    resetOpenApiDocumentCache();
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    useNotification().clear();
    vi.restoreAllMocks();
});

describe('BibliographicForm', () => {
    it('rejects a blank title before calling the API', async () => {
        const post = vi.spyOn(apiClient, 'post');
        const wrapper = mountForm({ isbn: '978-2-07-061275-8' });

        wrapper.vm.formData.title = '   ';
        await wrapper.vm.submitRecord();

        expect(post).not.toHaveBeenCalled();
        expect(wrapper.emitted('record-created')).toBeUndefined();
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error', message: 'cataloging.error_title_required' })
        ]);
    });

    it('reports only form fields manually changed since the selected notice was prefilled', async () => {
        const wrapper = mountForm({ initialTitle: 'Provider title', isbn: '9782123456789' });
        await wrapper.vm.$nextTick();

        wrapper.vm.formData.title = 'My title';
        wrapper.vm.formData.authors = ['My author'];

        expect(wrapper.vm.getManualEdits()).toEqual({
            title: 'My title',
            authors: ['My author']
        });
    });

    it('blocks overlong provider-prefilled fields before calling the API', async () => {
        const post = vi.spyOn(apiClient, 'post');
        const wrapper = mountForm();
        wrapper.vm.formData.title = 'T'.repeat(501);

        await wrapper.vm.submitRecord();

        expect(post).not.toHaveBeenCalledWith('/catalog/bibliographic', expect.anything());
        expect(wrapper.vm.constraintErrors.title).toContain('validation.max_length');
    });

    it('builds the complete create payload and emits the created record', async () => {
        const created = { id: 42, title: 'Le Petit Prince' };
        const post = vi.spyOn(apiClient, 'post').mockResolvedValue(created);
        const wrapper = mountForm({ isbn: 'isbn:9782070612758' });

        Object.assign(wrapper.vm.formData, {
            title: 'Le Petit Prince',
            subtitle: 'Édition scolaire',
            authors: ['Antoine de Saint-Exupéry'],
            illustrators: ['Antoine de Saint-Exupéry'],
            publisher: 'Gallimard',
            publication_year: 1943,
            collection: 'Folio junior',
            series_number: '12',
            language: 'fr',
            country_code: 'FR',
            binding_type: 'paperback',
            level: 'CM2',
            medium_type: 'Livre',
            target_audience: 'child',
            keywords: ['aventure', 'amitié'],
            description: 'Un aviateur rencontre un enfant venu d’une autre planète.',
            dewey_number: '843',
            page_count: 96,
            has_illustrations: true,
            dimensions: '18 x 11 cm',
            physical_size: '96 pages',
            cover_image: '9782070612758.jpg',
            external_links: ''
        });

        await wrapper.vm.submitRecord();

        expect(post).toHaveBeenCalledWith('/catalog/bibliographic', {
            isbn: '9782070612758',
            title: 'Le Petit Prince',
            subtitle: 'Édition scolaire',
            authors: ['Antoine de Saint-Exupéry'],
            illustrators: ['Antoine de Saint-Exupéry'],
            publisher: 'Gallimard',
            publication_year: 1943,
            collection: 'Folio junior',
            series_number: '12',
            language: 'fr',
            country_code: 'FR',
            binding_type: 'paperback',
            level: 'CM2',
            medium_type: 'Livre',
            target_audience: 'child',
            keywords: ['aventure', 'amitié'],
            description: 'Un aviateur rencontre un enfant venu d’une autre planète.',
            dewey_number: '843',
            page_count: 96,
            has_illustrations: true,
            dimensions: '18 x 11 cm',
            physical_size: '96 pages',
            cover_image: '9782070612758.jpg',
            external_links: ''
        });
        expect(wrapper.emitted('record-created')).toEqual([[created]]);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'cataloging.record_created' })
        ]);
    });

    it('prefills an existing record and sends a PATCH update payload', async () => {
        const existing = {
            id: 7,
            isbn: 'isbn:9782070612758',
            title: 'Ancien titre',
            authors: ['Auteur'],
            illustrators: [],
            language: 'fr',
            country_code: 'FR',
            binding_type: 'hardcover',
            medium_type: 'Livre',
            target_audience: 'child',
            dewey_number: '800',
            page_count: '',
            has_illustrations: false,
            physical_size: '96 pages',
            cover_image: 'old-cover.jpg'
        };
        const updated = { ...existing, title: 'Nouveau titre' };
        const patch = vi.spyOn(apiClient, 'patch').mockResolvedValue(updated);
        const wrapper = mountForm({ existingRecord: existing });

        expect(wrapper.vm.formData).toMatchObject({
            isbn: '9782070612758',
            title: 'Ancien titre',
            country_code: 'FR',
            binding_type: 'hardcover',
            dewey_number: '800',
            has_illustrations: false,
            physical_size: '96 pages',
            cover_image: 'old-cover.jpg'
        });

        wrapper.vm.formData.title = 'Nouveau titre';
        wrapper.vm.formData.page_count = '';
        await wrapper.vm.submitRecord();

        expect(patch).toHaveBeenCalledWith('/catalog/records/7', expect.objectContaining({
            isbn: '9782070612758',
            title: 'Nouveau titre',
            page_count: null,
            publication_year: null,
            country_code: 'FR',
            binding_type: 'hardcover',
            dewey_number: '800'
        }));
        expect(wrapper.emitted('record-created')).toEqual([[updated]]);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'cataloging.record_updated' })
        ]);
    });

    it('reports API validation failures without emitting a record', async () => {
        vi.spyOn(apiClient, 'post').mockRejectedValue(new Error('invalid title'));
        const wrapper = mountForm();
        wrapper.vm.formData.title = 'Titre valide';

        await wrapper.vm.submitRecord();

        expect(wrapper.emitted('record-created')).toBeUndefined();
        expect(wrapper.vm.loading).toBe(false);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error', message: 'invalid title' })
        ]);
    });

    it('resets every bibliographic field when a new scan starts in the mounted form', async () => {
        const wrapper = mountForm({ sessionKey: 1, isbn: '9781111111111', initialTitle: 'First book' });
        Object.assign(wrapper.vm.formData, {
            subtitle: 'Old subtitle', authors: ['Old author'], illustrators: ['Old illustrator'],
            publisher: 'Old publisher', publication_year: 1999, collection: 'Old series',
            series_number: '9', language: 'en', country_code: 'US', binding_type: 'hardcover',
            level: 'CM2', medium_type: 'Magazine', target_audience: 'adult', keywords: ['old'],
            description: 'Old description', dewey_number: '999', page_count: 999,
            has_illustrations: true, dimensions: 'old', physical_size: 'old size', cover_image: 'old.jpg',
            external_links: 'https://example.org/old'
        });

        await wrapper.setProps({ sessionKey: 2, isbn: '9782222222222', initialTitle: 'Second book' });

        expect(wrapper.vm.formData).toMatchObject({
            isbn: '9782222222222', title: 'Second book', subtitle: '', authors: [], illustrators: [],
            publisher: '', publication_year: null, collection: '', series_number: '', language: '',
            country_code: '', binding_type: null, level: '', medium_type: 'Livre',
            target_audience: 'child', keywords: [], description: '', dewey_number: '',
            page_count: null, has_illustrations: null, dimensions: '', physical_size: '', cover_image: '',
            external_links: ''
        });
    });

    it('offers a direct path back to Compare without showing search status or resetting edits', async () => {
        const wrapper = mountForm({ showCompare: true });
        wrapper.vm.formData.title = 'Keep my current edits';

        expect(wrapper.find('[data-testid="lookup-status-summary"]').exists()).toBe(false);
        expect(wrapper.find('[data-testid="search-provider-warning"]').exists()).toBe(false);
        await wrapper.get('[data-testid="return-to-compare"]').trigger('click');

        expect(wrapper.emitted('compare')).toHaveLength(1);
        expect(wrapper.vm.formData.title).toBe('Keep my current edits');
    });

    it('prefills BNF data, chooses the cover source, and emits cancellation', () => {
        const wrapper = mountForm({
            isbn: '978-000-000-0000',
            bnfData: {
                _source: 'google_books',
                isbn: 'isbn:978-207-061275-8',
                title: 'Le Petit Prince',
                authors: ['Antoine de Saint-Exupéry'],
                cover_url: 'https://books.example/cover.jpg',
                publication_year: 1943,
                has_illustrations: true
            }
        });

        expect(wrapper.vm.isBnfData).toBe(true);
        expect(wrapper.vm.lookupSource).toBe('google_books');
        expect(wrapper.vm.formData).toMatchObject({
            isbn: '9782070612758',
            title: 'Le Petit Prince',
            authors: ['Antoine de Saint-Exupéry'],
            publication_year: 1943,
            has_illustrations: true
        });
        expect(wrapper.vm.coverPreviewUrl).toBe('https://books.example/cover.jpg');

        const localCoverWrapper = mountForm({
            isbn: '978-207-061275-8',
            bnfData: { isbn: '9782070612758', cover_image: 'cover.jpg' }
        });
        const image = {
            src: 'http://localhost/covers/cover.jpg',
            style: {},
            getAttribute: () => '/covers/cover.jpg'
        };
        localCoverWrapper.vm.handleCoverError({ target: image });
        expect(image.src).toContain('covers.openlibrary.org/b/isbn/9782070612758');

        wrapper.vm.cancel();
        expect(wrapper.emitted('cancel')).toHaveLength(1);
    });

    it('reserves a right-side cover panel and shows a placeholder while the cover loads', async () => {
        const wrapper = mountForm({
            bnfData: {
                _source: 'google_books',
                title: 'Le Petit Prince',
                cover_url: 'https://books.example/cover.jpg'
            }
        }, { renderFields: true });

        const layout = wrapper.get('[data-testid="basic-information-layout"]');
        const preview = layout.get('[data-testid="cataloging-cover-preview"]');
        const frame = preview.get('[data-testid="cataloging-cover-frame"]');

        expect(layout.get('.col-lg-9 [data-testid="cataloging-source-message"]').text())
            .toContain('cataloging.google_books_data_found');
        expect(preview.get('[data-testid="cataloging-cover-image"]').attributes('src'))
            .toBe('https://books.example/cover.jpg');
        expect(layout.get('[data-testid="basic-info-aside"]').element.lastElementChild)
            .toBe(preview.element);
        expect(preview.classes()).toContain('align-items-start');
        expect(frame.element.parentElement).toBe(preview.element);
        expect(frame.classes()).not.toContain('border');
        expect(frame.classes()).not.toContain('shadow-sm');
        expect(preview.get('[data-testid="cataloging-cover-placeholder"]').exists()).toBe(true);

        await preview.get('[data-testid="cataloging-cover-image"]').trigger('load');

        expect(wrapper.vm.coverPreviewLoaded).toBe(true);
        expect(preview.find('[data-testid="cataloging-cover-placeholder"]').exists()).toBe(false);
    });

    it('keeps the right-side placeholder when external metadata has no cover', () => {
        const wrapper = mountForm({
            bnfData: { title: 'Le Petit Prince' }
        }, { renderFields: true });

        const preview = wrapper.get('[data-testid="cataloging-cover-preview"]');

        expect(preview.get('[data-testid="cataloging-cover-frame"]').exists()).toBe(true);
        expect(preview.get('[data-testid="cataloging-cover-placeholder"]').exists()).toBe(true);
        expect(preview.find('[data-testid="cataloging-cover-image"]').exists()).toBe(false);
    });

    it('shows a saved record cover when restoring its bibliographic step', () => {
        const wrapper = mountForm({
            existingRecord: {
                id: 42,
                title: 'Le Petit Prince',
                cover_image: 'saved-cover.jpg'
            }
        });

        expect(wrapper.vm.coverPreviewUrl).toBe('/covers/saved-cover.jpg');
    });

    it('opens the provider picker by clicking the existing cover placeholder', async () => {
        const stream = vi.spyOn(apiClient, 'postEventStream').mockResolvedValue({
            identifier: '9782070612758', providers: []
        });
        const wrapper = mountForm({
            existingRecord: { id: 42, isbn: 'isbn:9782070612758', title: 'Le Petit Prince' }
        }, { renderFields: true });

        await wrapper.get('[data-testid="cataloging-cover-frame"]').trigger('click');
        await flushPromises();

        expect(wrapper.findComponent(CoverPickerModal).props('open')).toBe(true);
        expect(stream).toHaveBeenCalledWith(
            '/catalog/records/42/cover-options/stream', {}, {}, expect.any(Object)
        );
    });

    it('includes the explicit cover selection in the notice PATCH payload', async () => {
        const existing = {
            id: 42, isbn: 'isbn:9782070612758', title: 'Le Petit Prince', cover_image: 'old.jpg'
        };
        const patch = vi.spyOn(apiClient, 'patch').mockResolvedValue(existing);
        const wrapper = mountForm({ existingRecord: existing });
        const selection = {
            source: 'bnf',
            identifier: '9782070612758',
            cover_url: 'https://openapi.bnf.fr/couverture/image?ark=example'
        };

        wrapper.findComponent(CoverPickerModal).vm.$emit('select', selection);
        wrapper.vm.formData.title = 'Le Petit Prince';
        await wrapper.vm.submitRecord();

        expect(patch).toHaveBeenCalledWith('/catalog/records/42', expect.objectContaining({
            cover_selection: selection
        }));
        expect(patch.mock.calls[0][1]).not.toHaveProperty('cover_image');
    });
});
