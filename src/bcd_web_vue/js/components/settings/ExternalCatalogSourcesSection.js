/** Settings for registered external catalog providers and their endpoints. */

const { defineComponent, computed, ref } = Vue;
const { useI18n } = VueI18n;
import { apiClient } from '../../api/client.js';
import { useNotification } from '../../composables/useNotification.js';
import { useErrorHandler } from '../../composables/useErrorHandler.js';
import { endpointProtocolLabel } from '../../utils/catalogProtocol.js';
import DataTable from '../ui/DataTable.js';

export default defineComponent({
    name: 'ExternalCatalogSourcesSection',
    components: { DataTable },

    props: {
        settings: { type: Object, required: true },
        providers: { type: Array, default: () => [] },
        fieldMaxLength: { type: Function, default: () => null }
    },

    setup(props) {
        const { t } = useI18n();
        const { success, error: showError, warning } = useNotification();
        const { handleError } = useErrorHandler(t);
        const testing = ref(null);
        const testStatus = ref({});
        const visibleEndpointPasswords = ref({});
        const coverArchiveInput = ref(null);
        const importingCovers = ref(false);
        const exportingCovers = ref(false);

        const moveProvider = (source, delta) => {
            const order = [...providerOrder.value];
            const index = order.indexOf(source);
            const next = index + delta;
            if (index < 0 || next < 0 || next >= order.length) return;
            [order[index], order[next]] = [order[next], order[index]];
            props.settings.catalog_provider_order = order;
        };
        const setProviderIdentifierType = (source, identifierType, enabled) => {
            const providerSettings = props.settings.catalog_provider_settings[source.key];
            const selected = new Set(providerSettings.identifier_types || source.identifier_types || []);
            if (enabled) selected.add(identifierType);
            else selected.delete(identifierType);
            providerSettings.identifier_types = (source.identifier_types || []).filter(
                type => selected.has(type)
            );
        };

        const endpointsFor = source => props.settings.catalog_endpoints?.[source] || [];
        const canTestEndpoint = endpoint => {
            if (endpoint.protocol === 'sru' || endpoint.protocol === 'sparql') {
                try {
                    const url = new URL(String(endpoint.url || '').trim());
                    const hasUsername = Boolean(String(endpoint.username || '').trim());
                    const hasPassword = Boolean(String(endpoint.password || '').trim());
                    return ['http:', 'https:'].includes(url.protocol)
                        && Boolean(url.hostname)
                        && hasUsername === hasPassword;
                } catch {
                    return false;
                }
            }
            const port = Number(endpoint.port);
            const hasUsername = Boolean(String(endpoint.username || '').trim());
            const hasPassword = Boolean(String(endpoint.password || '').trim());
            return Boolean(
                String(endpoint.host || '').trim()
                && String(endpoint.database || '').trim()
                && Number.isInteger(port)
                && port >= 1
                && port <= 65535
                && hasUsername === hasPassword
            );
        };
        const moveEndpoint = (source, index, delta) => {
            const endpoints = endpointsFor(source);
            const next = index + delta;
            if (next < 0 || next >= endpoints.length) return;
            [endpoints[index], endpoints[next]] = [endpoints[next], endpoints[index]];
        };
        const endpointDefaultsFor = (source, protocol, excludeEndpointId = null) => {
            const defaults = { ...(source.endpoint_defaults?.[protocol] || {}) };
            const configured = endpointsFor(source.key).find(endpoint => (
                endpoint.id !== excludeEndpointId && endpoint.protocol === protocol
            ));
            if (configured) {
                for (const field of ['url', 'host', 'port', 'database', 'username', 'password', 'record_encoding']) {
                    const value = configured[field];
                    if (value !== undefined && value !== null && value !== '') defaults[field] = value;
                }
            }
            return defaults;
        };
        const addEndpoint = (source, protocol, defaultPort) => {
            if (!props.settings.catalog_endpoints) props.settings.catalog_endpoints = {};
            const endpoints = props.settings.catalog_endpoints[source.key]
                || (props.settings.catalog_endpoints[source.key] = []);
            const id = `${source.key}-${protocol}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
            const defaults = endpointDefaultsFor(source, protocol);
            if (protocol === 'sru' || protocol === 'sparql') {
                endpoints.push({ ...defaults, id, protocol, enabled: true, url: defaults.url || '', timeout: null });
            } else {
                endpoints.push({
                    id, protocol, enabled: true, host: '', port: defaultPort || 210,
                    database: '', username: '', password: '', timeout: null, record_encoding: 'utf-8'
                });
            }
        };
        const addProviderEndpoint = source => {
            const protocol = source.endpoint_protocols.includes('sru')
                ? 'sru'
                : source.endpoint_protocols[0];
            if (protocol) addEndpoint(source, protocol, source.default_z3950_port);
        };
        const setEndpointProtocol = (source, endpoint, protocol) => {
            const retained = {
                id: endpoint.id,
                enabled: endpoint.enabled,
                timeout: endpoint.timeout
            };
            for (const field of ['url', 'host', 'port', 'database', 'username', 'password', 'record_encoding']) {
                delete endpoint[field];
            }
            Object.assign(
                endpoint,
                endpointDefaultsFor(source, protocol, endpoint.id),
                retained,
                { protocol }
            );
        };
        const endpointTimeoutValue = (source, endpoint) => endpoint.timeout
            ?? props.settings.catalog_provider_settings[source.key]?.timeout
            ?? source.timeout
            ?? 5;
        const setEndpointTimeout = (endpoint, value) => {
            if (value === '') {
                endpoint.timeout = null;
                return;
            }
            const timeout = Number(value);
            if (Number.isInteger(timeout) && timeout >= 1 && timeout <= 60) {
                endpoint.timeout = timeout;
            }
        };
        const toggleEndpointPassword = endpointId => {
            visibleEndpointPasswords.value[endpointId] = !visibleEndpointPasswords.value[endpointId];
        };
        const removeEndpoint = (source, index) => {
            const endpoints = endpointsFor(source);
            if (endpoints.length > 1) endpoints.splice(index, 1);
        };

        const sourceDefinitions = computed(() => props.providers.map(provider => ({
            ...provider,
            key: provider.source,
            labelKey: provider.labelKey || provider.label || provider.source,
            sample: provider.test_query || ''
        })));
        const providerOrder = computed(() => {
            const saved = props.settings.catalog_provider_order;
            const keys = sourceDefinitions.value.map(source => source.key);
            const order = Array.isArray(saved) ? saved.filter(key => keys.includes(key)) : [];
            return [...order, ...keys.filter(key => !order.includes(key))];
        });
        const sources = computed(() => [...sourceDefinitions.value].sort(
            (left, right) => providerOrder.value.indexOf(left.key) - providerOrder.value.indexOf(right.key)
        ));
        const endpointProviders = computed(() => sources.value.filter(
            source => source.endpoint_protocols?.length
        ));
        const coverSources = [
            { key: 'custom_url', labelKey: 'settings.cover_source_custom_url', enabledKey: 'cover_custom_url_enabled', timeoutKey: 'cover_custom_url_timeout' },
            { key: 'amazon', labelKey: 'settings.cover_source_amazon', enabledKey: 'cover_amazon_enabled', timeoutKey: 'cover_amazon_timeout' },
            { key: 'openlibrary', labelKey: 'settings.cover_source_openlibrary', enabledKey: 'cover_openlibrary_enabled', timeoutKey: 'cover_openlibrary_timeout' },
            { key: 'google_books', labelKey: 'settings.cover_source_google_books', enabledKey: 'cover_google_books_enabled', timeoutKey: 'cover_google_books_timeout' },
            { key: 'geobib', labelKey: 'settings.cover_source_geobib', enabledKey: 'cover_geobib_enabled', timeoutKey: 'cover_geobib_timeout' }
        ];

        const showTestResult = (source, result, statusKey) => {
            testStatus.value[statusKey] = result;
            const message = t('settings.external_source_test_result', {
                source: t(source.labelKey),
                status: t(`settings.external_source_status_${result.status}`)
            });
            if (result.status === 'error') {
                showError(message);
            } else if (result.status === 'disabled') {
                warning(message);
            } else {
                success(message);
            }
        };

        const testSource = async (source) => {
            testing.value = source.key;
            try {
                const result = await apiClient.post(`/admin/settings/external-sources/${source.key}/test`, {
                    query: source.sample
                });
                showTestResult(source, result, source.key);
            } catch (error) {
                handleError(error);
            } finally {
                testing.value = null;
            }
        };

        const testEndpoint = async (source, endpoint) => {
            const statusKey = `endpoint:${endpoint.id}`;
            testing.value = statusKey;
            try {
                const result = await apiClient.post(
                    `/admin/settings/external-sources/${source.key}/endpoints/test`,
                    {
                        endpoint: { ...endpoint },
                        timeout: props.settings.catalog_provider_settings[source.key]?.timeout || source.timeout
                    }
                );
                showTestResult(source, result, statusKey);
            } catch (error) {
                handleError(error);
            } finally {
                testing.value = null;
            }
        };

        const testCoverSource = async (source) => {
            const statusKey = `cover:${source.key}`;
            if (
                source.key === 'custom_url'
                && props.settings.cover_custom_url_enabled
                && !String(props.settings.cover_image_url_pattern || '').trim()
            ) {
                warning(t('settings.cover_source_pattern_required'));
                return;
            }
            testing.value = statusKey;
            try {
                const result = await apiClient.post(
                    `/admin/settings/cover-sources/${source.key}/test`,
                    {
                        [source.enabledKey]: props.settings[source.enabledKey],
                        [source.timeoutKey]: props.settings[source.timeoutKey],
                        cover_image_url_pattern: props.settings.cover_image_url_pattern
                    }
                );
                showTestResult(source, result, statusKey);
            } catch (error) {
                handleError(error);
            } finally {
                testing.value = null;
            }
        };

        const importCoverArchive = async (event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            const formData = new FormData();
            formData.append('file', file);
            importingCovers.value = true;
            try {
                const result = await apiClient.post('/admin/covers/import', formData);
                success(t('settings.covers_import_done', result));
            } catch (error) {
                handleError(error);
            } finally {
                importingCovers.value = false;
                event.target.value = '';
            }
        };

        const exportCoverArchive = async () => {
            exportingCovers.value = true;
            try {
                await apiClient.download('/admin/covers/export', 'bcd-covers.zip');
            } catch (error) {
                handleError(error);
            } finally {
                exportingCovers.value = false;
            }
        };

        return {
            t, sources, endpointProviders, endpointProtocolLabel, providerOrder, moveProvider, setProviderIdentifierType, endpointsFor,
            canTestEndpoint, testEndpoint, endpointTimeoutValue, setEndpointTimeout,
            moveEndpoint, addProviderEndpoint, setEndpointProtocol, removeEndpoint, coverSources, testing, testStatus, testSource, testCoverSource,
            visibleEndpointPasswords, toggleEndpointPassword,
            coverArchiveInput, importingCovers, exportingCovers,
            importCoverArchive, exportCoverArchive
        };
    },

    template: `
        <div class="col-12 mt-4" data-testid="external-catalog-sources">
            <h4 class="border-bottom pb-2 mb-3"><i class="bi bi-cloud-download me-1"></i>{{ t('settings.external_catalog_sources') }}</h4>
            <p class="text-muted small">{{ t('settings.external_catalog_sources_help') }}</p>
            <div class="table-responsive">
                <data-table
                    :columns="[
                        { key: 'source', label: t('settings.external_source') },
                        { key: 'enabled', label: t('settings.external_source_enabled') },
                        { key: 'isbn', label: t('settings.provider_isbn'), width: '8rem' },
                        { key: 'issn', label: t('settings.provider_issn'), width: '8rem' },
                        { key: 'timeout', label: t('settings.external_source_timeout'), width: '12rem' },
                        { key: 'test', label: t('settings.external_source_test'), width: '8rem' },
                    ]"
                    :rows="sources"
                    row-key="key"
                    table-class="table-sm align-middle"
                    bare
                >
                    <template #row="{ row: source }">
                        <td class="fw-semibold">
                            <div class="d-flex align-items-center gap-2">
                                <span>{{ t(source.labelKey) }}</span>
                                <span class="badge text-bg-light">{{ t('settings.provider_priority', { position: providerOrder.indexOf(source.key) + 1 }) }}</span>
                                <span class="d-inline-flex gap-1">
                                    <button type="button" class="btn btn-sm btn-outline-secondary py-0" :aria-label="t('settings.move_up')" :disabled="providerOrder.indexOf(source.key) === 0" @click="moveProvider(source.key, -1)">↑</button>
                                    <button type="button" class="btn btn-sm btn-outline-secondary py-0" :aria-label="t('settings.move_down')" :disabled="providerOrder.indexOf(source.key) === providerOrder.length - 1" @click="moveProvider(source.key, 1)">↓</button>
                                </span>
                            </div>
                        </td>
                        <td>
                            <div class="form-check form-switch mb-0">
                                <input :id="source.key + '-enabled'" v-model="settings.catalog_provider_settings[source.key].enabled" type="checkbox" class="form-check-input" />
                                <label class="form-check-label" :for="source.key + '-enabled'">{{ settings.catalog_provider_settings[source.key].enabled ? t('common.yes') : t('common.no') }}</label>
                            </div>
                        </td>
                        <td v-for="identifierType in ['isbn', 'issn']" :key="source.key + '-' + identifierType">
                            <div v-if="source.identifier_types?.includes(identifierType)" class="form-check form-switch mb-0">
                                <input :id="source.key + '-' + identifierType + '-enabled'" :checked="settings.catalog_provider_settings[source.key].identifier_types?.includes(identifierType)" type="checkbox" class="form-check-input" @change="setProviderIdentifierType(source, identifierType, $event.target.checked)" />
                                <label class="form-check-label" :for="source.key + '-' + identifierType + '-enabled'">{{ settings.catalog_provider_settings[source.key].identifier_types?.includes(identifierType) ? t('common.yes') : t('common.no') }}</label>
                            </div>
                            <span v-else class="text-muted">—</span>
                        </td>
                        <td>
                            <div class="input-group input-group-sm">
                                <input :id="source.key + '-timeout'" v-model.number="settings.catalog_provider_settings[source.key].timeout" type="number" min="1" max="60" class="form-control" />
                                <span class="input-group-text">{{ t('settings.seconds') }}</span>
                            </div>
                        </td>
                        <td>
                            <button v-if="source.sample" type="button" class="btn btn-sm btn-outline-primary" :disabled="testing === source.key" @click="testSource(source)">
                                <span v-if="testing === source.key" class="spinner-border spinner-border-sm"></span>
                                <span v-else>{{ t('settings.test') }}</span>
                            </button>
                            <div v-if="testStatus[source.key]" class="small text-muted mt-1">{{ t('settings.external_source_status_' + testStatus[source.key].status) }}</div>
                        </td>
                    </template>
                </data-table>
            </div>
            <div class="mt-4" data-testid="catalog-endpoints">
                <h5 class="mb-2">{{ t('settings.catalog_endpoints_title') }}</h5>
                <p class="text-muted small">{{ t('settings.catalog_endpoints_help') }}</p>
                <section v-for="source in endpointProviders" :key="source.key" class="border rounded p-3 mb-3">
                    <h6>{{ t(source.labelKey) }}</h6>
                    <div v-for="(endpoint, index) in endpointsFor(source.key)" :key="endpoint.id" class="border-top pt-3 mt-3" :data-testid="'catalog-endpoint-' + endpoint.id">
                        <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                            <div class="d-flex align-items-center gap-2">
                                <strong>{{ t('settings.catalog_endpoint_position', { position: index + 1 }) }}</strong>
                                <span class="d-inline-flex gap-1">
                                    <button type="button" class="btn btn-sm btn-outline-secondary py-0" :aria-label="t('settings.move_up')" :disabled="index === 0" @click="moveEndpoint(source.key, index, -1)">↑</button>
                                    <button type="button" class="btn btn-sm btn-outline-secondary py-0" :aria-label="t('settings.move_down')" :disabled="index === endpointsFor(source.key).length - 1" @click="moveEndpoint(source.key, index, 1)">↓</button>
                                </span>
                            </div>
                            <div class="d-flex align-items-center gap-3">
                                <div class="form-check form-switch mb-0">
                                    <input :id="endpoint.id + '-enabled'" v-model="endpoint.enabled" type="checkbox" class="form-check-input" />
                                    <label class="form-check-label" :for="endpoint.id + '-enabled'">{{ t('settings.external_source_enabled') }}</label>
                                </div>
                                <button type="button" class="btn btn-sm btn-outline-primary" :disabled="testing === 'endpoint:' + endpoint.id || !canTestEndpoint(endpoint)" @click="testEndpoint(source, endpoint)">
                                    <span v-if="testing === 'endpoint:' + endpoint.id" class="spinner-border spinner-border-sm"></span>
                                    <span v-else>{{ t('settings.test') }}</span>
                                </button>
                                <button type="button" class="btn btn-sm btn-outline-danger" :disabled="endpointsFor(source.key).length <= 1" @click="removeEndpoint(source.key, index)">{{ t('settings.remove') }}</button>
                            </div>
                        </div>
                        <div class="row g-2 align-items-end">
                            <div class="col-md-3">
                                <label :for="endpoint.id + '-protocol'" class="form-label">{{ t('settings.catalog_endpoint_protocol') }}</label>
                                <select :id="endpoint.id + '-protocol'" v-model="endpoint.protocol" class="form-select form-select-sm" @change="setEndpointProtocol(source, endpoint, $event.target.value)">
                                    <option v-for="protocol in source.endpoint_protocols" :key="protocol" :value="protocol">{{ endpointProtocolLabel(protocol) }}</option>
                                </select>
                            </div>
                            <div v-if="endpoint.protocol === 'sru' || endpoint.protocol === 'sparql'" class="col-md-7">
                                <label :for="endpoint.id + '-url'" class="form-label">{{ t(endpoint.protocol === 'sparql' ? 'settings.catalog_endpoint_sparql_url' : 'settings.catalog_endpoint_url') }}</label>
                                <input :id="endpoint.id + '-url'" v-model="endpoint.url" type="url" class="form-control form-control-sm" :placeholder="source.endpoint_defaults?.[endpoint.protocol]?.url || 'https://catalogue.example.org/sru'" />
                            </div>
                            <template v-else>
                                <div class="col-md-3"><label :for="endpoint.id + '-host'" class="form-label">{{ t('settings.catalog_endpoint_host') }}</label><input :id="endpoint.id + '-host'" v-model="endpoint.host" class="form-control form-control-sm" /></div>
                                <div class="col-md-2"><label :for="endpoint.id + '-port'" class="form-label">{{ t('settings.catalog_endpoint_port') }}</label><input :id="endpoint.id + '-port'" v-model.number="endpoint.port" type="number" min="1" max="65535" class="form-control form-control-sm" /></div>
                                <div class="col-md-4"><label :for="endpoint.id + '-database'" class="form-label">{{ t('settings.catalog_endpoint_database') }}</label><input :id="endpoint.id + '-database'" v-model="endpoint.database" class="form-control form-control-sm" /></div>
                                <div class="col-md-3"><label :for="endpoint.id + '-username'" class="form-label">{{ t('settings.catalog_endpoint_username') }}</label><input :id="endpoint.id + '-username'" v-model="endpoint.username" class="form-control form-control-sm" autocomplete="off" /></div>
                                <div class="col-md-4">
                                    <label :for="endpoint.id + '-password'" class="form-label">{{ t('settings.catalog_endpoint_password') }}</label>
                                    <div class="input-group input-group-sm">
                                        <input :id="endpoint.id + '-password'" v-model="endpoint.password" :type="visibleEndpointPasswords[endpoint.id] ? 'text' : 'password'" class="form-control" autocomplete="new-password" />
                                        <button type="button" class="btn btn-outline-secondary" :aria-label="t(visibleEndpointPasswords[endpoint.id] ? 'settings.hide_password' : 'settings.show_password')" :title="t(visibleEndpointPasswords[endpoint.id] ? 'settings.hide_password' : 'settings.show_password')" @click="toggleEndpointPassword(endpoint.id)">
                                            <i :class="visibleEndpointPasswords[endpoint.id] ? 'bi bi-eye-slash' : 'bi bi-eye'" aria-hidden="true"></i>
                                        </button>
                                    </div>
                                </div>
                                <div class="col-md-4"><label :for="endpoint.id + '-encoding'" class="form-label">{{ t('settings.catalog_endpoint_encoding') }}</label><select :id="endpoint.id + '-encoding'" v-model="endpoint.record_encoding" class="form-select form-select-sm"><option value="utf-8">UTF-8</option><option value="iso-8859-1">ISO-8859-1</option></select></div>
                            </template>
                            <div class="col-md-2">
                                <label :for="endpoint.id + '-timeout'" class="form-label">{{ t('settings.catalog_endpoint_timeout') }}</label>
                                <div class="input-group input-group-sm">
                                    <input :id="endpoint.id + '-timeout'" :value="endpointTimeoutValue(source, endpoint)" @input="setEndpointTimeout(endpoint, $event.target.value)" type="number" min="1" max="60" class="form-control" />
                                    <span class="input-group-text">{{ t('settings.seconds') }}</span>
                                </div>
                            </div>
                        </div>
                        <div v-if="endpoint.protocol === 'sparql'" class="row g-2 mt-1">
                            <div class="col-md-4">
                                <label :for="endpoint.id + '-username'" class="form-label">{{ t('settings.catalog_endpoint_username') }}</label>
                                <input :id="endpoint.id + '-username'" v-model="endpoint.username" class="form-control form-control-sm" autocomplete="off" />
                            </div>
                            <div class="col-md-4">
                                <label :for="endpoint.id + '-password'" class="form-label">{{ t('settings.catalog_endpoint_password') }}</label>
                                <div class="input-group input-group-sm">
                                    <input :id="endpoint.id + '-password'" v-model="endpoint.password" :type="visibleEndpointPasswords[endpoint.id] ? 'text' : 'password'" class="form-control" autocomplete="new-password" />
                                    <button type="button" class="btn btn-outline-secondary" :aria-label="t(visibleEndpointPasswords[endpoint.id] ? 'settings.hide_password' : 'settings.show_password')" :title="t(visibleEndpointPasswords[endpoint.id] ? 'settings.hide_password' : 'settings.show_password')" @click="toggleEndpointPassword(endpoint.id)">
                                        <i :class="visibleEndpointPasswords[endpoint.id] ? 'bi bi-eye-slash' : 'bi bi-eye'" aria-hidden="true"></i>
                                    </button>
                                </div>
                            </div>
                        </div>
                        <div v-if="testStatus['endpoint:' + endpoint.id]" class="small text-muted mt-2">
                            {{ t('settings.external_source_status_' + testStatus['endpoint:' + endpoint.id].status) }}
                        </div>
                    </div>
                    <button type="button" class="btn btn-sm btn-outline-primary mt-3" @click="addProviderEndpoint(source)">{{ t('settings.add_catalog_endpoint') }}</button>
                </section>
            </div>
        </div>

        <div class="col-12 mt-5" data-testid="external-cover-sources">
            <h4 class="border-bottom pb-2 mb-3"><i class="bi bi-image me-1"></i>{{ t('settings.cover_sources') }}</h4>
            <p class="text-muted small">{{ t('settings.cover_sources_help') }}</p>
            <div class="table-responsive">
                <data-table
                    :columns="[
                        { key: 'source', label: t('settings.external_source') },
                        { key: 'enabled', label: t('settings.external_source_enabled') },
                        { key: 'timeout', label: t('settings.external_source_timeout'), width: '12rem' },
                        { key: 'test', label: t('settings.external_source_test'), width: '8rem' }
                    ]"
                    :rows="coverSources"
                    row-key="key"
                    table-class="table-sm align-middle"
                    bare
                >
                    <template #row="{ row: source }">
                        <td class="fw-semibold">{{ t(source.labelKey) }}</td>
                        <td>
                            <div class="form-check form-switch mb-0">
                                <input :id="'cover-' + source.key + '-enabled'" v-model="settings[source.enabledKey]" type="checkbox" class="form-check-input" />
                                <label class="form-check-label" :for="'cover-' + source.key + '-enabled'">{{ settings[source.enabledKey] ? t('common.yes') : t('common.no') }}</label>
                            </div>
                        </td>
                        <td>
                            <div class="input-group input-group-sm">
                                <input :id="'cover-' + source.key + '-timeout'" v-model.number="settings[source.timeoutKey]" type="number" min="1" max="60" class="form-control" />
                                <span class="input-group-text">{{ t('settings.seconds') }}</span>
                            </div>
                        </td>
                        <td>
                            <button type="button" class="btn btn-sm btn-outline-primary" :disabled="testing === 'cover:' + source.key" @click="testCoverSource(source)">
                                <span v-if="testing === 'cover:' + source.key" class="spinner-border spinner-border-sm"></span>
                                <span v-else>{{ t('settings.test') }}</span>
                            </button>
                            <div v-if="testStatus['cover:' + source.key]" class="small text-muted mt-1">{{ t('settings.external_source_status_' + testStatus['cover:' + source.key].status) }}</div>
                        </td>
                    </template>
                </data-table>
            </div>
            <div class="mt-3">
                <label for="cover_image_url_pattern" class="form-label">{{ t('settings.cover_custom_url_pattern') }}</label>
                <input
                    id="cover_image_url_pattern"
                    v-model="settings.cover_image_url_pattern"
                    type="text"
                    :maxlength="fieldMaxLength('cover_image_url_pattern') || undefined"
                    class="form-control"
                    placeholder="https://example.org/covers/{isbn[-1]}/{isbn}.jpg"
                />
                <small class="form-text text-muted">{{ t('settings.cover_custom_url_pattern_help') }}</small>
            </div>
            <div class="mt-3">
                <label for="cover_download_delay_seconds" class="form-label">{{ t('settings.cover_download_delay') }}</label>
                <div class="input-group">
                    <input
                        id="cover_download_delay_seconds"
                        v-model.number="settings.cover_download_delay_seconds"
                        type="number"
                        min="0"
                        max="300"
                        step="1"
                        class="form-control"
                    />
                    <span class="input-group-text">{{ t('settings.seconds') }}</span>
                </div>
                <small class="form-text text-muted">{{ t('settings.cover_download_delay_help') }}</small>
            </div>
            <div class="mt-4 border-top pt-3" data-testid="cover-archive-tools">
                <h5 class="mb-2"><i class="bi bi-file-zip me-1"></i>{{ t('settings.covers_archive_title') }}</h5>
                <p class="text-muted small">{{ t('settings.covers_archive_help') }}</p>
                <input
                    ref="coverArchiveInput"
                    class="d-none"
                    type="file"
                    accept=".zip,application/zip"
                    @change="importCoverArchive"
                />
                <div class="d-flex flex-wrap gap-2">
                    <button
                        type="button"
                        class="btn btn-sm btn-outline-primary"
                        :disabled="importingCovers || exportingCovers"
                        @click="coverArchiveInput?.click()"
                    >
                        <span v-if="importingCovers" class="spinner-border spinner-border-sm me-1"></span>
                        <i v-else class="bi bi-cloud-arrow-up me-1"></i>
                        {{ importingCovers ? t('settings.covers_importing') : t('settings.covers_import_button') }}
                    </button>
                    <button
                        type="button"
                        class="btn btn-sm btn-outline-secondary"
                        :disabled="importingCovers || exportingCovers"
                        @click="exportCoverArchive"
                    >
                        <span v-if="exportingCovers" class="spinner-border spinner-border-sm me-1"></span>
                        <i v-else class="bi bi-cloud-arrow-down me-1"></i>
                        {{ exportingCovers ? t('settings.covers_exporting') : t('settings.covers_export_button') }}
                    </button>
                </div>
            </div>
        </div>
    `
});
