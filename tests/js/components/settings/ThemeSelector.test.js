import { afterEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';

import ThemeSelector from '../../../../src/bcd_web_vue/js/components/settings/ThemeSelector.js';
import {
    currentTheme,
    getAutomaticTheme,
    selectedTheme,
    setTheme,
    setThemeMode,
    themeMode
} from '../../../../src/bcd_web_vue/js/composables/useTheme.js';

const mountedWrappers = [];

afterEach(() => {
    mountedWrappers.splice(0).forEach(wrapper => wrapper.unmount());
    setThemeMode('manual');
    setTheme('default');
    localStorage.removeItem('bcd_theme');
    localStorage.removeItem('bcd_theme_mode');
});

describe('ThemeSelector', () => {
    it('offers an accessible, translated theme selector', () => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        expect(wrapper.get('label[for="bcd-theme-select"]').text()).toBe('settings.theme');
        expect(wrapper.get('select').element.value).toBe('default');
        expect(wrapper.findAll('option').map(option => option.text())).toEqual([
            'settings.themes.auto',
            'settings.themes.default',
            'settings.themes.noel',
            'settings.themes.halloween',
            'settings.themes.spring',
            'settings.themes.carnival',
            'settings.themes.backToSchool',
            'settings.themes.summerHolidays'
        ]);
    });

    it('applies and persists a selected theme without requiring settings submission', async () => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        await wrapper.get('select').setValue('noel');

        expect(currentTheme.value).toBe('noel');
        expect(document.documentElement.dataset.bcdTheme).toBe('noel');
        expect(localStorage.getItem('bcd_theme')).toBe('noel');
    });

    it('can select the Halloween theme', async () => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        await wrapper.get('select').setValue('halloween');

        expect(currentTheme.value).toBe('halloween');
        expect(document.documentElement.dataset.bcdTheme).toBe('halloween');
        expect(localStorage.getItem('bcd_theme')).toBe('halloween');
    });

    it('can select the Spring theme', async () => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        await wrapper.get('select').setValue('spring');

        expect(currentTheme.value).toBe('spring');
        expect(document.documentElement.dataset.bcdTheme).toBe('spring');
        expect(localStorage.getItem('bcd_theme')).toBe('spring');
    });

    it.each(['carnival', 'back-to-school', 'summer-holidays'])('can select the %s theme', async themeId => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        await wrapper.get('select').setValue(themeId);

        expect(currentTheme.value).toBe(themeId);
        expect(document.documentElement.dataset.bcdTheme).toBe(themeId);
        expect(localStorage.getItem('bcd_theme')).toBe(themeId);
    });

    it('preserves the manual choice while automatic mode is active', async () => {
        const wrapper = mount(ThemeSelector);
        mountedWrappers.push(wrapper);

        await wrapper.get('select').setValue('halloween');
        await wrapper.get('select').setValue('auto');

        expect(themeMode.value).toBe('auto');
        expect(selectedTheme.value).toBe('halloween');
        expect(currentTheme.value).toBe(getAutomaticTheme());
        expect(document.documentElement.dataset.bcdTheme).toBe(getAutomaticTheme());
        expect(localStorage.getItem('bcd_theme')).toBe('halloween');
        expect(localStorage.getItem('bcd_theme_mode')).toBe('auto');
        expect(wrapper.get('select').element.value).toBe('auto');
        expect(wrapper.text()).toContain('settings.theme_auto_help');

        await wrapper.get('select').setValue('spring');
        expect(themeMode.value).toBe('manual');
        expect(currentTheme.value).toBe('spring');
        expect(localStorage.getItem('bcd_theme_mode')).toBe('manual');
    });

    it('restores automatic mode and the manual choice after reloading', async () => {
        setTheme('noel');
        setThemeMode('auto');
        vi.resetModules();

        const restored = await import('../../../../src/bcd_web_vue/js/composables/useTheme.js');

        expect(restored.themeMode.value).toBe('auto');
        expect(restored.selectedTheme.value).toBe('noel');
        expect(restored.currentTheme.value).toBe(restored.getAutomaticTheme());
        expect(document.documentElement.dataset.bcdTheme).toBe(restored.getAutomaticTheme());

        restored.setThemeMode('manual');
    });

    it.each([
        ['default', new Date(2026, 0, 1)],
        ['carnival', new Date(2026, 1, 1)],
        ['default', new Date(2026, 2, 1)],
        ['spring', new Date(2026, 3, 1)],
        ['spring', new Date(2026, 3, 30)],
        ['default', new Date(2026, 4, 1)],
        ['summer-holidays', new Date(2026, 5, 1)],
        ['summer-holidays', new Date(2026, 7, 31)],
        ['back-to-school', new Date(2026, 8, 1)],
        ['halloween', new Date(2026, 9, 1)],
        ['default', new Date(2026, 10, 30)],
        ['noel', new Date(2026, 11, 1)]
    ])('maps the local calendar month to %s', (expectedTheme, date) => {
        expect(getAutomaticTheme(date)).toBe(expectedTheme);
    });

    it('migrates a saved red Christmas preference to Halloween', async () => {
        localStorage.setItem('bcd_theme', 'noel-rouge');
        vi.resetModules();

        const migratedTheme = await import('../../../../src/bcd_web_vue/js/composables/useTheme.js');

        expect(migratedTheme.currentTheme.value).toBe('halloween');
        expect(document.documentElement.dataset.bcdTheme).toBe('halloween');
        expect(localStorage.getItem('bcd_theme')).toBe('halloween');
    });

    it('rejects unknown theme IDs and keeps the active theme unchanged', () => {
        setTheme('noel');

        expect(setTheme('not-a-theme')).toBe(false);
        expect(currentTheme.value).toBe('noel');
        expect(document.documentElement.dataset.bcdTheme).toBe('noel');
    });
});
