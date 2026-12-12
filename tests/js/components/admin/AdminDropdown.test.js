import { afterEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import { altHeld } from '../../../../src/bcd_web_vue/js/composables/useKeyboardShortcuts.js';

import { setTestTranslator } from '../../helpers/i18n.js';
import AdminDropdown from '../../../../src/bcd_web_vue/js/components/admin/AdminDropdown.js';

function mountDropdown(selectedCount, page = 'borrowers', translate = key => key, selectionScope = null) {
    setTestTranslator(translate);
    return mount(AdminDropdown, {
        props: {
            page,
            selectedCount,
            selectionScope
        }
    });
}

afterEach(() => { altHeld.value = false; });

describe('AdminDropdown', () => {
    it('exposes a theme-aware class hook on the admin action button', () => {
        const wrapper = mountDropdown(0);

        expect(wrapper.get('[data-testid="admin-dropdown-button"]').classes()).toContain('admin-dropdown-button');
    });

    it('disables edit and bulk edit when no records are selected', async () => {
        const wrapper = mountDropdown(0);

        const editSelected = wrapper.get('[data-testid="admin-menu-edit-selected"]');
        const bulkEdit = wrapper.get('[data-testid="admin-menu-bulk-edit"]');
        expect(editSelected.classes()).toContain('disabled');
        expect(bulkEdit.classes()).toContain('disabled');

        await editSelected.trigger('click');
        await bulkEdit.trigger('click');

        expect(wrapper.emitted('edit-selected')).toBeUndefined();
        expect(wrapper.emitted('bulk-edit')).toBeUndefined();
    });

    it('enables only edit selected for exactly one selected record', async () => {
        const wrapper = mountDropdown(1);

        const editSelected = wrapper.get('[data-testid="admin-menu-edit-selected"]');
        const bulkEdit = wrapper.get('[data-testid="admin-menu-bulk-edit"]');
        expect(editSelected.classes()).not.toContain('disabled');
        expect(bulkEdit.classes()).toContain('disabled');

        await editSelected.trigger('click');
        await bulkEdit.trigger('click');

        expect(wrapper.emitted('edit-selected')).toHaveLength(1);
        expect(wrapper.emitted('bulk-edit')).toBeUndefined();
    });

    it('enables only bulk edit when multiple records are selected', async () => {
        const wrapper = mountDropdown(2);

        const editSelected = wrapper.get('[data-testid="admin-menu-edit-selected"]');
        const bulkEdit = wrapper.get('[data-testid="admin-menu-bulk-edit"]');
        expect(editSelected.classes()).toContain('disabled');
        expect(bulkEdit.classes()).not.toContain('disabled');

        await editSelected.trigger('click');
        await bulkEdit.trigger('click');

        expect(wrapper.emitted('edit-selected')).toBeUndefined();
        expect(wrapper.emitted('bulk-edit')).toHaveLength(1);
    });

    it('enables notice enrichment for selected catalog records only', async () => {
        const emptyWrapper = mountDropdown(0, 'catalog');
        const disabledEnrichment = emptyWrapper.get('[data-testid="admin-menu-enrich-notices"]');
        expect(disabledEnrichment.classes()).toContain('disabled');
        await disabledEnrichment.trigger('click');
        expect(emptyWrapper.emitted('enrich-notices')).toBeUndefined();

        const selectedWrapper = mountDropdown(1, 'catalog');
        const enabledEnrichment = selectedWrapper.get('[data-testid="admin-menu-enrich-notices"]');
        expect(enabledEnrichment.classes()).not.toContain('disabled');
        await enabledEnrichment.trigger('click');
        expect(selectedWrapper.emitted('enrich-notices')).toHaveLength(1);

        expect(mountDropdown(1, 'inventory').find('[data-testid="admin-menu-enrich-notices"]').exists()).toBe(false);
    });

    it('shows the enrichment shortcut hint while Alt is held', () => {
        altHeld.value = true;
        const wrapper = mountDropdown(1, 'catalog');

        expect(wrapper.get('[data-testid="admin-dropdown-button"]').text()).toContain('H');
        expect(wrapper.get('[data-testid="admin-menu-enrich-notices"]').text()).toContain('H');
    });

    it('emits selection transfer actions from Catalog and Inventory', async () => {
        const emptyCatalog = mountDropdown(0, 'catalog');
        await emptyCatalog.get('[data-testid="admin-menu-transfer-to-inventory"]').trigger('click');
        expect(emptyCatalog.emitted('transfer-to-inventory')).toBeUndefined();

        const emptyInventory = mountDropdown(0, 'inventory');
        await emptyInventory.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        await emptyInventory.get('[data-testid="admin-menu-transfer-to-reports"]').trigger('click');
        expect(emptyInventory.emitted('transfer-to-catalog')).toBeUndefined();
        expect(emptyInventory.emitted('transfer-to-reports')).toBeUndefined();

        const catalog = mountDropdown(1, 'catalog');
        await catalog.get('[data-testid="admin-menu-transfer-to-inventory"]').trigger('click');
        expect(catalog.emitted('transfer-to-inventory')).toHaveLength(1);

        const inventory = mountDropdown(1, 'inventory');
        await inventory.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        await inventory.get('[data-testid="admin-menu-transfer-to-reports"]').trigger('click');
        expect(inventory.emitted('transfer-to-catalog')).toHaveLength(1);
        expect(inventory.emitted('transfer-to-reports')).toHaveLength(1);
    });

    it('shows only scoped transfer actions for Reports selections', async () => {
        const wrapper = mountDropdown(2, 'reports', key => key, 'item');

        expect(wrapper.find('[data-testid="admin-menu-import"]').exists()).toBe(false);
        expect(wrapper.find('[data-testid="admin-menu-edit-selected"]').exists()).toBe(false);
        expect(wrapper.find('hr.dropdown-divider').exists()).toBe(false);
        expect(wrapper.get('[data-testid="admin-dropdown-button"]').text()).toContain('2');
        expect(wrapper.get('[data-testid="admin-menu-transfer-to-catalog"]').text())
            .toContain('reports.usage.transferItemsToCatalog');
        expect(wrapper.get('[data-testid="admin-menu-transfer-to-inventory"]').text())
            .toContain('reports.usage.transferToInventoryItems');

        await wrapper.get('[data-testid="admin-menu-transfer-to-catalog"]').trigger('click');
        await wrapper.get('[data-testid="admin-menu-transfer-to-inventory"]').trigger('click');
        await wrapper.get('[data-testid="admin-menu-clear-selection"]').trigger('click');
        expect(wrapper.emitted('transfer-to-catalog')).toHaveLength(1);
        expect(wrapper.emitted('transfer-to-inventory')).toHaveLength(1);
        expect(wrapper.emitted('clear-selection')).toHaveLength(1);
    });

    it('enables and emits merge records for multiple catalog selections', async () => {
        const disabledWrapper = mountDropdown(1, 'catalog');
        const disabledMerge = disabledWrapper.get('[data-testid="admin-menu-merge-records"]');
        expect(disabledMerge.classes()).toContain('disabled');
        await disabledMerge.trigger('click');
        expect(disabledWrapper.emitted('merge-records')).toBeUndefined();

        const enabledWrapper = mountDropdown(2, 'catalog');
        const enabledMerge = enabledWrapper.get('[data-testid="admin-menu-merge-records"]');
        expect(enabledMerge.classes()).not.toContain('disabled');
        await enabledMerge.trigger('click');
        expect(enabledWrapper.emitted('merge-records')).toHaveLength(1);
    });

    it('emits import and all/selected export actions for the parent page to handle', async () => {
        const wrapper = mountDropdown(2, 'catalog');

        await wrapper.get('[data-testid="admin-menu-import"]').trigger('click');
        await wrapper.get('[data-testid="admin-menu-export"]').trigger('click');
        await wrapper.get('[data-testid="admin-menu-export-selected"]').trigger('click');

        expect(wrapper.emitted('import')).toHaveLength(1);
        expect(wrapper.emitted('export')).toHaveLength(1);
        expect(wrapper.emitted('export-selected')).toHaveLength(1);

        const emptyCatalog = mountDropdown(0, 'catalog');
        const selectedExport = emptyCatalog.get('[data-testid="admin-menu-export-selected"]');
        expect(selectedExport.classes()).toContain('disabled');
        await selectedExport.trigger('click');
        expect(emptyCatalog.emitted('export-selected')).toBeUndefined();
    });

    it.each([
        ['borrowers', 'admin.import_borrowers', 'admin.export_borrowers'],
        ['catalog', 'admin.import_catalog', 'admin.export_catalog_all'],
        ['inventory', 'admin.import_inventory', 'admin.export_inventory']
    ])('renders contextual labels for the %s page', (page, importKey, exportKey) => {
        const wrapper = mountDropdown(0, page, key => key);

        expect(wrapper.get('[data-testid="admin-menu-import"]').text()).toContain(importKey);
        expect(wrapper.get('[data-testid="admin-menu-export"]').text()).toContain(exportKey);
    });

    it('keeps navigation out of the contextual admin menu', () => {
        const wrapper = mountDropdown(0, 'catalog', key => key);

        expect(wrapper.find('[data-testid="admin-menu-import"]').exists()).toBe(true);
        expect(wrapper.find('[data-testid="admin-menu-export"]').exists()).toBe(true);
        expect(wrapper.findAll('a.dropdown-item')).not.toHaveLength(5);
        expect(wrapper.emitted('settings-section')).toBeUndefined();
    });

    it('renders the expected borrower menu labels in English', () => {
        const translations = {
            'admin.import_borrowers': 'Import borrowers',
            'admin.export_borrowers': 'Export borrowers',
            'admin.edit_selected': 'Edit selected',
            'admin.bulk_edit': 'Bulk edit'
        };
        const wrapper = mountDropdown(0, 'borrowers', key => translations[key] || key);

        expect(wrapper.get('[data-testid="admin-menu-import"]').text()).toContain('Import borrowers');
        expect(wrapper.get('[data-testid="admin-menu-export"]').text()).toContain('Export borrowers');
        expect(wrapper.get('[data-testid="admin-menu-edit-selected"]').text()).toContain('Edit selected');
        expect(wrapper.get('[data-testid="admin-menu-bulk-edit"]').text()).toContain('Bulk edit');
    });
});
