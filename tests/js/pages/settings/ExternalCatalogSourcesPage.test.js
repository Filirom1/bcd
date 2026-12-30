import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, shallowMount } from '@vue/test-utils';

import ExternalCatalogSourcesPage from '../../../../src/bcd_web_vue/js/pages/ExternalCatalogSourcesPage.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';
import { primeOpenApiCache, resetOpenApiDocumentCache } from '../../helpers/openapi.js';

const sourceSettings = {
    id: 1,
    catalog_provider_order: ['bnf', 'google_books', 'sudoc'],
    catalog_endpoints: {},
    cover_custom_url_enabled: true,
    cover_custom_url_timeout: 2,
    cover_image_url_pattern: '',
    cover_amazon_enabled: true,
    cover_amazon_timeout: 2,
    cover_openlibrary_enabled: true,
    cover_openlibrary_timeout: 2,
    cover_google_books_enabled: true,
    cover_google_books_timeout: 2,
    cover_geobib_enabled: true,
    cover_geobib_timeout: 2,
    cover_download_delay_seconds: 60
};
const catalogConfiguration = {
    sources: [
        { source: 'bnf', enabled: true, timeout: 2, enabled_identifier_types: ['isbn'] },
        { source: 'google_books', enabled: true, timeout: 2, enabled_identifier_types: ['isbn'] },
        { source: 'sudoc', enabled: true, timeout: 3, enabled_identifier_types: ['issn'] }
    ]
};

function mockSettingsGet() {
    return vi.spyOn(apiClient, 'get').mockImplementation(async endpoint => {
        if (endpoint === '/admin/settings') return { ...sourceSettings };
        if (endpoint === '/health') return { version: '1.4.0' };
        if (endpoint === '/catalog/external-sources') return catalogConfiguration;
        throw new Error(`Unexpected endpoint: ${endpoint}`);
    });
}

beforeEach(async () => {
    await primeOpenApiCache();
    useNotification().clear();
});

afterEach(() => {
    resetOpenApiDocumentCache();
    vi.restoreAllMocks();
    useNotification().clear();
});

describe('ExternalCatalogSourcesPage', () => {
    it('blocks an overlong cover URL pattern before saving', async () => {
        mockSettingsGet();
        const put = vi.spyOn(apiClient, 'put');
        const wrapper = shallowMount(ExternalCatalogSourcesPage);
        await flushPromises();

        wrapper.vm.settings.cover_image_url_pattern = 'U'.repeat(2001);
        await wrapper.vm.saveSettings();

        expect(put).not.toHaveBeenCalled();
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error', message: 'validation.max_length' })
        ]);
    });

    it('loads and saves catalog and cover source settings', async () => {
        mockSettingsGet();
        const put = vi.spyOn(apiClient, 'put').mockResolvedValue({});
        const wrapper = shallowMount(ExternalCatalogSourcesPage);
        await flushPromises();

        const section = wrapper.findComponent({ name: 'ExternalCatalogSourcesSection' });
        expect(section.props('fieldMaxLength')('cover_image_url_pattern')).toBe(2000);

        wrapper.vm.settings.catalog_provider_settings.google_books.enabled = false;
        wrapper.vm.settings.catalog_provider_settings.google_books.timeout = 9;
        wrapper.vm.settings.cover_geobib_enabled = false;
        wrapper.vm.settings.cover_geobib_timeout = 14;
        wrapper.vm.settings.cover_image_url_pattern = 'https://covers.example/{isbn}.jpg';
        wrapper.vm.settings.cover_download_delay_seconds = 18;
        await wrapper.vm.saveSettings();

        expect(put).toHaveBeenCalledWith('/admin/settings', {
            updates: {
                catalog_provider_order: ['bnf', 'google_books', 'sudoc'],
                catalog_provider_settings: {
                    bnf: { enabled: true, timeout: 2, identifier_types: ['isbn'] },
                    google_books: { enabled: false, timeout: 9, identifier_types: ['isbn'] },
                    sudoc: { enabled: true, timeout: 3, identifier_types: ['issn'] }
                },
                catalog_endpoints: {},
                cover_custom_url_enabled: true,
                cover_custom_url_timeout: 2,
                cover_image_url_pattern: 'https://covers.example/{isbn}.jpg',
                cover_amazon_enabled: true,
                cover_amazon_timeout: 2,
                cover_openlibrary_enabled: true,
                cover_openlibrary_timeout: 2,
                cover_google_books_enabled: true,
                cover_google_books_timeout: 2,
                cover_geobib_enabled: false,
                cover_geobib_timeout: 14,
                cover_download_delay_seconds: 18
            }
        });
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success', message: 'settings.save_success' })
        ]);
    });
});
