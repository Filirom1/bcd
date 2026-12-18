import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import SuggestionInput from '../../../../src/bcd_web_vue/js/components/ui/SuggestionInput.js';

describe('SuggestionInput', () => {
    it('matches suggestions ignoring accents, case and spaces while preserving the selected label', async () => {
        const wrapper = mount(SuggestionInput, {
            props: { modelValue: '', options: ['École Jean Macé', 'Bibliothèque'] }
        });

        await wrapper.get('input').setValue('ECOLEjeanmacé');
        expect(wrapper.findAll('[role="option"]')).toHaveLength(1);
        expect(wrapper.get('[role="option"]').text()).toBe('École Jean Macé');

        await wrapper.get('[role="option"]').trigger('click');
        expect(wrapper.emitted('update:modelValue')).toContainEqual(['École Jean Macé']);
        expect(wrapper.get('input').element.value).toBe('École Jean Macé');
    });

    it('limits long result lists and matches the same accented value regardless of case', async () => {
        const wrapper = mount(SuggestionInput, {
            props: { options: Array.from({ length: 20 }, (_, index) => `Périodique / ${index + 1}`) }
        });
        await wrapper.get('input').setValue('Pe');
        expect(wrapper.findAll('[role="option"]')).toHaveLength(8);
        await wrapper.get('input').setValue('pé');
        expect(wrapper.findAll('[role="option"]')).toHaveLength(8);
    });

    it('keeps free-text entry when no suggestion matches', async () => {
        const wrapper = mount(SuggestionInput, { props: { options: ['Français'] } });
        await wrapper.get('input').setValue('autre valeur');
        expect(wrapper.emitted('update:modelValue')).toContainEqual(['autre valeur']);
        expect(wrapper.find('[role="option"]').exists()).toBe(false);
    });

    it('loads remote suggestions for multiword values as the query is typed', async () => {
        const optionsLoader = vi.fn(async search => (
            search.toLowerCase().includes('mr tan')
                ? [{ key: 'Mr Tan', label: 'Mr Tan' }]
                : []
        ));
        const wrapper = mount(SuggestionInput, {
            props: { optionsLoader },
        });

        await wrapper.get('input').setValue('Mr Tan');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(optionsLoader).toHaveBeenLastCalledWith('Mr Tan');
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual(['Mr Tan']);
    });
});
