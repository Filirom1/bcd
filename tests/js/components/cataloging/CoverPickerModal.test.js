import { afterEach, describe, expect, it, vi } from 'vitest';
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';

import CoverPickerModal from '../../../../src/bcd_web_vue/js/components/cataloging/CoverPickerModal.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';

const mountedWrappers = [];
const translation = key => key;

function findInDocument(selector) {
    const element = document.body.querySelector(selector);
    if (!element) throw new Error(`Element not found: ${selector}`);
    return new DOMWrapper(element);
}

function mountModal(props = {}) {
    const wrapper = mount(CoverPickerModal, {
        attachTo: document.body,
        props: { open: true, recordId: 42, ...props },
        global: { mocks: { $t: translation } }
    });
    mountedWrappers.push(wrapper);
    return wrapper;
}

afterEach(() => {
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    vi.restoreAllMocks();
});

describe('CoverPickerModal', () => {
    it('starts a streamed lookup and displays each provider result as it arrives', async () => {
        let streamOptions;
        vi.spyOn(apiClient, 'postEventStream').mockImplementation((_url, _body, _params, options) => {
            streamOptions = options;
            return new Promise(() => {});
        });
        const wrapper = mountModal();
        await flushPromises();

        expect(apiClient.postEventStream).toHaveBeenCalledWith(
            '/catalog/records/42/cover-options/stream',
            {},
            {},
            expect.objectContaining({ skipGlobalLoading: true })
        );
        expect(document.body.querySelectorAll('[data-provider]')).toHaveLength(6);
        expect(findInDocument('[data-testid="cover-provider-bnf"]').text())
            .toContain('cataloging.cover_provider_pending');
        expect(findInDocument('.modal').classes()).toContain('modal-priority');
        expect(findInDocument('.modal-backdrop').classes()).toContain('modal-priority-backdrop');

        streamOptions.onEvent({
            source: 'bnf',
            status: 'candidate',
            identifier: '9782070612758',
            cover_url: 'https://openapi.bnf.fr/cover?id=ark',
            fallback_urls: []
        });
        await wrapper.vm.$nextTick();

        const bnf = findInDocument('[data-testid="cover-provider-bnf"]');
        expect(bnf.get('img').attributes('src')).toBe('https://openapi.bnf.fr/cover?id=ark');
        expect(bnf.get('[data-testid="select-cover-bnf"]').attributes('disabled')).toBeDefined();

        await bnf.get('img').trigger('load');
        await wrapper.vm.$nextTick();
        expect(bnf.get('[data-testid="select-cover-bnf"]').attributes('disabled')).toBeUndefined();
        expect(bnf.text()).toContain('cataloging.cover_provider_available');
        expect(bnf.get('[data-testid="bnf-cover-attribution"]').text())
            .toContain('cataloging.bnf_cover_attribution');

        await bnf.get('[data-testid="select-cover-bnf"]').trigger('click');
        expect(wrapper.emitted('select')).toEqual([[
            expect.objectContaining({
                source: 'bnf',
                identifier: '9782070612758',
                cover_url: 'https://openapi.bnf.fr/cover?id=ark',
                retrieved_at: expect.any(String)
            })
        ]]);
        expect(wrapper.emitted('close')).toHaveLength(1);
    });

    it('hides providers as soon as their settings report them disabled', async () => {
        let streamOptions;
        vi.spyOn(apiClient, 'postEventStream').mockImplementation((_url, _body, _params, options) => {
            streamOptions = options;
            return new Promise(() => {});
        });
        const wrapper = mountModal();
        await flushPromises();

        expect(document.body.querySelector('[data-testid="cover-provider-google_books"]')).not.toBeNull();
        streamOptions.onEvent({ source: 'google_books', status: 'disabled' });
        await wrapper.vm.$nextTick();

        expect(wrapper.find('[data-testid="cover-provider-google_books"]').exists()).toBe(false);
        expect(wrapper.vm.providers.find(provider => provider.source === 'google_books').status)
            .toBe('disabled');
    });

    it('shows provider rate limits separately from a genuine no-cover result', async () => {
        let streamOptions;
        vi.spyOn(apiClient, 'postEventStream').mockImplementation((_url, _body, _params, options) => {
            streamOptions = options;
            return new Promise(() => {});
        });
        const wrapper = mountModal();
        await flushPromises();

        streamOptions.onEvent({ source: 'google_books', status: 'rate_limited' });
        streamOptions.onEvent({ source: 'bnf', status: 'not_found' });
        await wrapper.vm.$nextTick();

        expect(findInDocument('[data-testid="cover-provider-google_books"]').text())
            .toContain('cataloging.cover_provider_rate_limited');
        expect(findInDocument('[data-testid="cover-provider-bnf"]').text())
            .toContain('cataloging.cover_provider_not_found');
    });

    it('tries fallback image URLs and keeps failed previews unselectable', async () => {
        let streamOptions;
        let resolveStream;
        vi.spyOn(apiClient, 'postEventStream').mockImplementation((_url, _body, _params, options) => {
            streamOptions = options;
            return new Promise(resolve => { resolveStream = resolve; });
        });
        const wrapper = mountModal();
        await flushPromises();
        streamOptions.onEvent({
            source: 'amazon',
            status: 'candidate',
            identifier: '9782070612758',
            cover_url: 'https://images-na.ssl-images-amazon.com/first.jpg',
            fallback_urls: ['https://m.media-amazon.com/second.jpg']
        });
        await wrapper.vm.$nextTick();

        const amazon = findInDocument('[data-testid="cover-provider-amazon"]');
        await amazon.get('img').trigger('error');
        await wrapper.vm.$nextTick();
        expect(amazon.get('img').attributes('src')).toBe('https://m.media-amazon.com/second.jpg');
        await amazon.get('img').trigger('load');
        resolveStream({
            identifier: '9782070612758',
            providers: [{
                source: 'amazon',
                status: 'candidate',
                cover_url: 'https://images-na.ssl-images-amazon.com/first.jpg',
                fallback_urls: ['https://m.media-amazon.com/second.jpg']
            }]
        });
        await flushPromises();
        expect(amazon.get('img').attributes('src')).toBe('https://m.media-amazon.com/second.jpg');
        expect(amazon.get('[data-testid="select-cover-amazon"]').attributes('disabled')).toBeUndefined();

        await amazon.get('img').trigger('error');
        await wrapper.vm.$nextTick();
        expect(amazon.text()).toContain('cataloging.cover_provider_image_error');
        expect(wrapper.vm.providers.find(provider => provider.source === 'amazon').status).toBe('error');
        expect(amazon.get('[data-testid="select-cover-amazon"]').attributes('disabled')).toBeDefined();
    });
});
