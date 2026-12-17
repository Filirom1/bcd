import { afterEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';

import ExternalCatalogSourcesSection from '../../../../src/bcd_web_vue/js/components/settings/ExternalCatalogSourcesSection.js';
import { apiClient } from '../../../../src/bcd_web_vue/js/api/client.js';
import { useNotification } from '../../../../src/bcd_web_vue/js/composables/useNotification.js';

afterEach(() => {
    vi.restoreAllMocks();
    useNotification().clear();
});

describe('ExternalCatalogSourcesSection', () => {
    it('exposes SPARQL endpoints for catalog profiles, including Wikidata', () => {
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: {
                providers: [
                    { source: 'bnf', label: 'BnF', endpoint_protocols: ['sru', 'sparql'] },
                    { source: 'wikidata', label: 'Wikidata (SPARQL)', endpoint_protocols: ['sparql'] }
                ],
                settings: {
                    catalog_provider_order: ['bnf', 'wikidata'],
                    catalog_provider_settings: {
                        bnf: { timeout: 2, identifier_types: ['isbn'] },
                        wikidata: { timeout: 5, identifier_types: ['isbn', 'issn'] }
                    },
                    catalog_endpoints: {
                        bnf: [{ id: 'bnf-sparql', protocol: 'sparql', url: 'https://data.bnf.fr/sparql' }],
                        wikidata: [{ id: 'wikidata-sparql', protocol: 'sparql', url: 'https://query.wikidata.org/sparql' }]
                    }
                }
            }
        });

        expect(wrapper.vm.sources.map(source => source.key)).toEqual(['bnf', 'wikidata']);
        expect(wrapper.vm.endpointProtocolLabel('sparql')).toBe('SPARQL');
        expect(wrapper.vm.endpointProviders.map(source => source.key)).toEqual(['bnf', 'wikidata']);
        expect(wrapper.vm.canTestEndpoint({ protocol: 'sparql', url: 'https://example.org/sparql' })).toBe(true);
        expect(wrapper.vm.canTestEndpoint({
            protocol: 'sparql', url: 'https://example.org/sparql', username: 'reader'
        })).toBe(false);
        expect(wrapper.find('#bnf-sparql-username').exists()).toBe(true);
    });

    it('prefills SPARQL URLs from the selected provider profile', () => {
        const providers = [
            {
                source: 'bnf', label: 'BnF', endpoint_protocols: ['sru', 'sparql'],
                endpoint_defaults: { sparql: { url: 'https://data.bnf.fr/sparql' } }
            },
            {
                source: 'sudoc', label: 'SUDOC', endpoint_protocols: ['sru', 'z3950-unimarc'],
                endpoint_defaults: { sru: { url: 'https://www.sudoc.abes.fr/cbs/sru/' } }
            },
            {
                source: 'wikidata', label: 'Wikidata', endpoint_protocols: ['sparql'],
                endpoint_defaults: { sparql: { url: 'https://query.wikidata.org/sparql' } }
            }
        ];
        const settings = {
            catalog_provider_settings: Object.fromEntries(providers.map(provider => [provider.source, {
                enabled: true, timeout: 2, identifier_types: ['isbn']
            }])),
            catalog_endpoints: {
                bnf: [{ id: 'bnf-sru', protocol: 'sru', enabled: true, url: 'https://old.example/sru' }],
                sudoc: []
            }
        };
        const wrapper = mount(ExternalCatalogSourcesSection, { props: { providers, settings } });
        const bnf = wrapper.vm.sources.find(source => source.key === 'bnf');
        const sudoc = wrapper.vm.sources.find(source => source.key === 'sudoc');
        const wikidata = wrapper.vm.sources.find(source => source.key === 'wikidata');

        wrapper.vm.setEndpointProtocol(bnf, settings.catalog_endpoints.bnf[0], 'sparql');
        expect(settings.catalog_endpoints.bnf[0].url).toBe('https://data.bnf.fr/sparql');

        settings.catalog_endpoints.bnf.push({
            id: 'bnf-sparql-saved', protocol: 'sparql', enabled: true,
            url: 'https://saved.example/sparql'
        });
        const switchedEndpoint = settings.catalog_endpoints.bnf[0];
        switchedEndpoint.protocol = 'sparql';
        wrapper.vm.setEndpointProtocol(bnf, switchedEndpoint, 'sparql');
        expect(switchedEndpoint.url).toBe('https://saved.example/sparql');

        wrapper.vm.addProviderEndpoint(sudoc);
        const sudocEndpoint = settings.catalog_endpoints.sudoc[0];
        expect(sudocEndpoint.protocol).toBe('sru');
        expect(sudocEndpoint.url).toBe('https://www.sudoc.abes.fr/cbs/sru/');
        expect(sudoc.endpoint_protocols).not.toContain('sparql');

        wrapper.vm.addProviderEndpoint(wikidata);
        expect(settings.catalog_endpoints.wikidata[0].url).toBe('https://query.wikidata.org/sparql');
    });

    it('prefills SRU and Z39.50 connection settings from provider defaults', () => {
        const providers = [{
            source: 'bnf', label: 'BnF', endpoint_protocols: ['sru', 'z3950-intermarc'],
            endpoint_defaults: {
                sru: { url: 'https://catalogue.bnf.fr/api/SRU' },
                'z3950-intermarc': {
                    host: 'z3950.bnf.fr', port: 2211, database: 'TOUT-UTF8', record_encoding: 'utf-8'
                }
            }
        }];
        const settings = {
            catalog_provider_settings: {
                bnf: { enabled: true, timeout: 2, identifier_types: ['isbn'] }
            },
            catalog_endpoints: {
                bnf: [{
                    id: 'bnf-z3950', protocol: 'z3950-intermarc', host: 'z3950.bnf.fr',
                    port: 2211, database: 'TOUT-UTF8', username: 'Z3950', password: 'saved-password',
                    record_encoding: 'utf-8', enabled: true
                }]
            }
        };
        const wrapper = mount(ExternalCatalogSourcesSection, { props: { providers, settings } });
        const bnf = wrapper.vm.sources[0];

        wrapper.vm.addProviderEndpoint(bnf);
        expect(settings.catalog_endpoints.bnf[1]).toMatchObject({
            protocol: 'sru', url: 'https://catalogue.bnf.fr/api/SRU'
        });

        wrapper.vm.addProviderEndpoint(bnf);
        const z3950Endpoint = settings.catalog_endpoints.bnf[2];
        wrapper.vm.setEndpointProtocol(bnf, z3950Endpoint, 'z3950-intermarc');
        expect(z3950Endpoint).toMatchObject({
            protocol: 'z3950-intermarc', host: 'z3950.bnf.fr', port: 2211,
            database: 'TOUT-UTF8', username: 'Z3950', password: 'saved-password',
            record_encoding: 'utf-8'
        });
    });

    it('exposes configurable cover providers beside catalog sources', () => {
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: {
                settings: {
                    cover_custom_url_enabled: true, cover_custom_url_timeout: 2,
                    cover_amazon_enabled: true, cover_amazon_timeout: 2,
                    cover_openlibrary_enabled: true, cover_openlibrary_timeout: 2,
                    cover_google_books_enabled: true, cover_google_books_timeout: 2,
                    cover_geobib_enabled: true, cover_geobib_timeout: 2
                }
            }
        });

        expect(wrapper.vm.coverSources.map(source => source.key)).toEqual([
            'custom_url', 'amazon', 'openlibrary', 'google_books', 'geobib'
        ]);
        expect(wrapper.find('[data-testid="external-cover-sources"]').exists()).toBe(true);
        expect(wrapper.find('[data-testid="cover-archive-tools"]').exists()).toBe(true);
    });

    it('tests a cover source through the cover-source endpoint', async () => {
        vi.spyOn(apiClient, 'post').mockResolvedValue({
            source: 'amazon', status: 'reachable', ok: true, found: true
        });
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: {
                settings: {
                    cover_custom_url_enabled: true,
                    cover_image_url_pattern: '',
                    cover_amazon_enabled: true,
                    cover_amazon_timeout: 2
                }
            }
        });

        await wrapper.vm.testCoverSource(
            wrapper.vm.coverSources.find(source => source.key === 'amazon')
        );

        expect(apiClient.post).toHaveBeenCalledWith(
            '/admin/settings/cover-sources/amazon/test',
            {
                cover_amazon_enabled: true,
                cover_amazon_timeout: 2,
                cover_image_url_pattern: ''
            }
        );
    });

    it('uses an error notification when a source is unavailable', async () => {
        vi.spyOn(apiClient, 'post').mockResolvedValue({
            source: 'google_books', status: 'error', ok: false
        });
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: {
                providers: [{
                    source: 'google_books', label: 'cataloging.source_google_books',
                    test_query: '9782070612758', identifier_types: ['isbn'], endpoint_protocols: []
                }],
                settings: {
                    catalog_provider_settings: {
                        google_books: { enabled: true, timeout: 2, identifier_types: ['isbn'] }
                    },
                    bnf_enabled: true, bnf_timeout: 2,
                    google_books_enabled: true, google_books_timeout: 2,
                    sudoc_enabled: true, sudoc_timeout: 3
                }
            }
        });

        const googleBooks = wrapper.vm.sources.find(source => source.key === 'google_books');
        await wrapper.vm.testSource(googleBooks);

        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'error' })
        ]);
    });

    it('uses a warning notification when a source is disabled', async () => {
        vi.spyOn(apiClient, 'post').mockResolvedValue({
            source: 'google_books', status: 'disabled', ok: false
        });
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: {
                providers: [{
                    source: 'google_books', label: 'cataloging.source_google_books',
                    test_query: '9782070612758', identifier_types: ['isbn'], endpoint_protocols: []
                }],
                settings: {
                    catalog_provider_settings: {
                        google_books: { enabled: false, timeout: 2, identifier_types: ['isbn'] }
                    },
                    google_books_enabled: false
                }
            }
        });

        const googleBooks = wrapper.vm.sources.find(source => source.key === 'google_books');
        await wrapper.vm.testSource(googleBooks);

        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'warning' })
        ]);
    });

    it('uploads a selected cover ZIP and reports the import summary', async () => {
        vi.spyOn(apiClient, 'post').mockResolvedValue({ imported: 3, associated: 2, skipped: 1 });
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: { settings: {} }
        });
        const file = new File(['zip'], 'covers.zip', { type: 'application/zip' });

        await wrapper.vm.importCoverArchive({ target: { files: [file], value: 'selected' } });

        const [endpoint, formData] = apiClient.post.mock.calls[0];
        expect(endpoint).toBe('/admin/covers/import');
        expect(formData.get('file')).toBe(file);
        expect(useNotification().notifications.value).toEqual([
            expect.objectContaining({ type: 'success' })
        ]);
    });

    it('downloads the local cover archive', async () => {
        vi.spyOn(apiClient, 'download').mockResolvedValue();
        const wrapper = mount(ExternalCatalogSourcesSection, {
            props: { settings: {} }
        });

        await wrapper.vm.exportCoverArchive();

        expect(apiClient.download).toHaveBeenCalledWith(
            '/admin/covers/export', 'bcd-covers.zip'
        );
    });
});
