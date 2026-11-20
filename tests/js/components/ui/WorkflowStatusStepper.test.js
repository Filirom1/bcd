import { describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import WorkflowStatusStepper from '../../../../src/bcd_web_vue/js/components/ui/WorkflowStatusStepper.js';

describe('WorkflowStatusStepper', () => {
    it('uses the flat cataloging stepper style for workflow stages', () => {
        const wrapper = mount(WorkflowStatusStepper, {
            props: {
                groupLabel: 'Notice enrichment steps',
                steps: [
                    { id: 'fields', label: 'Fields', icon: 'bi-1-circle', status: 'complete' },
                    { id: 'searching', label: 'Searching', icon: 'bi-2-circle', status: 'searching' },
                    { id: 'review', label: 'Compare', icon: 'bi-3-circle', status: 'pending' }
                ]
            }
        });

        expect(wrapper.classes()).toEqual(expect.arrayContaining([
            'cataloging-stepper', 'btn-group', 'btn-group-sm', 'd-flex', 'w-100'
        ]));
        expect(wrapper.classes()).not.toContain('mb-3');
        expect(wrapper.attributes('aria-label')).toBe('Notice enrichment steps');
        expect(wrapper.findAll('.btn-group.flex-fill')).toHaveLength(0);
        const buttons = wrapper.findAll('button[disabled]');
        expect(buttons).toHaveLength(3);
        expect(buttons[0].classes()).toEqual(expect.arrayContaining(['btn', 'flex-fill', 'btn-outline-secondary']));
        expect(buttons[0].find('.bi-1-circle').exists()).toBe(true);
        expect(buttons[0].text()).toContain('Fields');
        expect(buttons[1].classes()).toContain('btn-primary');
        expect(buttons[1].find('.spinner-border').exists()).toBe(true);
        expect(buttons[1].text()).toContain('Searching');
        expect(buttons[2].classes()).toContain('btn-outline-secondary');
        expect(buttons[2].find('.bi-3-circle').exists()).toBe(true);
        expect(buttons[2].text()).toContain('Compare');
    });

    it('emits navigation actions for enabled workflow stages', async () => {
        const wrapper = mount(WorkflowStatusStepper, {
            props: {
                groupLabel: 'Cataloging',
                steps: [{
                    id: 'search-progress', label: 'Searching', icon: 'bi-2-circle',
                    status: 'pending', disabled: false
                }]
            }
        });

        await wrapper.get('button').trigger('click');

        expect(wrapper.emitted('step-action')).toEqual([['search-progress']]);
    });

    it('renders compact source chips with state icons and accessible status details', () => {
        const wrapper = mount(WorkflowStatusStepper, {
            props: {
                groupLabel: 'External search',
                compact: true,
                steps: [
                    { id: 'bnf', label: 'BnF', status: 'found', detail: 'Found' },
                    { id: 'google', label: 'Google Books', status: 'searching', detail: 'Searching…' }
                ]
            }
        });
        const chips = wrapper.findAll('[data-testid="workflow-step"]');

        expect(wrapper.classes()).toContain('flex-wrap');
        expect(chips[0].classes()).toContain('border-success');
        expect(chips[0].find('.bi-check-circle-fill').exists()).toBe(true);
        expect(chips[0].attributes('aria-label')).toBe('BnF: Found');
        expect(chips[1].classes()).toContain('border-primary');
        expect(chips[1].find('.spinner-border').exists()).toBe(true);
        expect(chips[1].text()).not.toContain('Searching…');
    });

    it('keeps compact provider actions accessible when a source is searching', async () => {
        const wrapper = mount(WorkflowStatusStepper, {
            props: {
                groupLabel: 'External search',
                compact: true,
                steps: [{
                    id: 'bnf', label: 'BnF', status: 'searching', detail: 'Searching…',
                    actionLabel: 'Skip BnF'
                }]
            }
        });

        await wrapper.get('button:not([disabled])').trigger('click');

        expect(wrapper.emitted('step-action')).toEqual([['bnf']]);
    });
});
