import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import HelpPanel from '../../../../src/bcd_web_vue/js/components/ui/HelpPanel.js';
import { useAppState } from '../../../../src/bcd_web_vue/js/composables/useAppState.js';

beforeEach(() => {
    vi.stubGlobal('marked', {
        parse: (val) => `<p>${val}</p>`
    });
    const { setLocale } = useAppState();
    setLocale('fr');
});

afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

describe('HelpPanel', () => {
    it('fetches correct markdown content for checkout section', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('### Étape 1', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper = mount(HelpPanel, {
            props: { section: 'checkout' },
            global: { mocks: { $t: key => key } }
        });
        expect(fetchMock).not.toHaveBeenCalled();
        await wrapper.find('button').trigger('click');
        await flushPromises();
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith('/help/fr/emprunter.md');
        expect(wrapper.vm.error).toBe(false);
        await vi.waitFor(() => {
            expect(wrapper.vm.renderedMarkdown).toBe('<h3>Étape 1</h3>\n');
        });
    });

    it('updates help file content on language switch', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response('### Étape 1', { status: 200 }))
            .mockResolvedValueOnce(new Response('### Step 1', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper = mount(HelpPanel, {
            props: { section: 'checkout' },
            global: { mocks: { $t: key => key } }
        });
        expect(fetchMock).not.toHaveBeenCalled();
        await wrapper.find('button').trigger('click');
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith('/help/fr/emprunter.md');

        const { setLocale } = useAppState();
        setLocale('en');
        await flushPromises();

        expect(fetchMock).toHaveBeenCalledWith('/help/en/checkout.md');
    });

    it('falls back to the English help file when the active locale file is missing', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
            .mockResolvedValueOnce(new Response('### Return help', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper = mount(HelpPanel, {
            props: { section: 'return' },
            global: { mocks: { $t: key => key } }
        });
        await wrapper.find('button').trigger('click');
        await flushPromises();
        await flushPromises();

        expect(fetchMock).toHaveBeenNthCalledWith(1, '/help/fr/retourner.md');
        expect(fetchMock).toHaveBeenNthCalledWith(2, '/help/en/return.md');
        expect(wrapper.vm.error).toBe(false);
        await vi.waitFor(() => {
            expect(wrapper.vm.renderedMarkdown).toContain('Return help');
        });
    });

    it('uses the documented French file for every contextual help section', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('# Help', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);
        const expectedFiles = {
            checkout: 'emprunter.md',
            return: 'retourner.md',
            catalog: 'catalogue.md',
            cataloging: 'catalogage.md',
            borrowers: 'eleves.md',
            classes: 'classes.md',
            reports: 'rapports.md',
            settings: 'parametres.md',
            inventory: 'inventaire.md',
            collections: 'fonds.md'
        };

        for (const [section, filename] of Object.entries(expectedFiles)) {
            const wrapper = mount(HelpPanel, {
                props: { section },
                global: { mocks: { $t: key => key } }
            });
            await wrapper.find('button').trigger('click');
            await flushPromises();
            expect(fetchMock).toHaveBeenCalledWith(`/help/fr/${filename}`);
            wrapper.unmount();
        }
    });

    it('displays error state when content is missing', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('Not Found', { status: 404 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper = mount(HelpPanel, {
            props: { section: 'checkout' },
            global: { mocks: { $t: key => key } }
        });
        await wrapper.find('button').trigger('click');
        await flushPromises();

        expect(wrapper.vm.error).toBe(true);
        expect(wrapper.vm.renderedMarkdown).toBe('');
    });

    it('supports multiple simultaneous instances with unique IDs', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response('### Étape 1', { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const wrapper1 = mount(HelpPanel, {
            props: { section: 'checkout' },
            global: { mocks: { $t: key => key } }
        });
        const wrapper2 = mount(HelpPanel, {
            props: { section: 'return' },
            global: { mocks: { $t: key => key } }
        });
        await wrapper1.find('button').trigger('click');
        await wrapper2.find('button').trigger('click');
        await flushPromises();

        expect(wrapper1.vm.offcanvasId).not.toBe(wrapper2.vm.offcanvasId);
        expect(wrapper1.find('button').attributes('aria-controls')).toBe(wrapper1.vm.offcanvasId);
        expect(wrapper2.find('button').attributes('aria-controls')).toBe(wrapper2.vm.offcanvasId);
    });
});
