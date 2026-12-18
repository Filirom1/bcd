import { describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';

import BreakdownPanel from '../../../../src/bcd_web_vue/js/components/reports/BreakdownPanel.js';
import MetricDistributionPanel from '../../../../src/bcd_web_vue/js/components/reports/MetricDistributionPanel.js';
import PubYearPanel from '../../../../src/bcd_web_vue/js/components/reports/PubYearPanel.js';

const currentYear = new Date().getFullYear();

describe('BreakdownPanel', () => {
    it('scales bars, resolves labels and emits a toggle', async () => {
        const wrapper = mount(BreakdownPanel, {
            props: {
                title: 'By support',
                subtitle: 'Click to filter',
                rows: [{ value: 'Book', count: 4 }, { value: 'Magazine', count: 2 }],
                activeValue: 'Book',
                labelFn: value => `label:${value}`,
                colors: ['red', 'green'],
                labelFn: value => `label:${value}`
            }
        });

        expect(wrapper.vm.max).toBe(4);
        expect(wrapper.vm.label('Book')).toBe('label:Book');
        expect(wrapper.vm.color(1)).toBe('green');
        const firstRow = wrapper.findAll('.rounded').at(0);
        expect(firstRow.findAll('div').at(1).attributes('style')).toContain('width: 100%');
        expect(wrapper.text()).toContain('label:Book');
        expect(wrapper.findAll('.rounded').at(0).attributes('style')).toContain('outline');

        await wrapper.findAll('.rounded').at(1).trigger('click');
        expect(wrapper.emitted('toggle')).toEqual([['Magazine']]);
    });

    it('handles an empty breakdown without producing an invalid maximum', () => {
        const wrapper = mount(BreakdownPanel, { props: { title: 'Empty', rows: [] } });
        expect(wrapper.vm.max).toBe(1);
        expect(wrapper.text()).toContain('—');
    });
});

describe('PubYearPanel', () => {
    it('builds a continuous histogram, colors age bands and applies a range', async () => {
        const wrapper = mount(PubYearPanel, {
            props: {
                histogramData: [
                    { bin: currentYear - 12, count: 2 },
                    { bin: currentYear - 7, count: 1 },
                    { bin: currentYear - 2, count: 1 },
                ],
                missingCount: 1
            }
        });

        expect(wrapper.vm.histogram).toHaveLength(11);
        expect(wrapper.vm.histogram[0]).toEqual({ bin: currentYear - 12, count: 2 });
        expect(wrapper.vm.histogram[1]).toEqual({ bin: currentYear - 11, count: 0 });
        expect(wrapper.vm.dataRange).toEqual({ min: currentYear - 12, max: currentYear - 2 });
        expect(wrapper.vm.maxCount).toBe(2);
        expect(wrapper.vm.barColor(currentYear - 12)).toBe('var(--bcd-danger)');
        expect(wrapper.vm.barColor(currentYear - 7)).toBe('var(--bcd-warning)');
        expect(wrapper.vm.barColor(currentYear - 2)).toBe('var(--bcd-primary)');

        wrapper.vm.sliderMin = currentYear - 8;
        wrapper.vm.sliderMax = currentYear - 2;
        wrapper.vm.applyRange();
        expect(wrapper.emitted('update:modelMin')).toEqual([[currentYear - 8]]);
        expect(wrapper.emitted('update:modelMax')).toEqual([[currentYear - 2]]);

        expect(wrapper.vm.isInRange(currentYear - 12)).toBe(true);
        await wrapper.setProps({ modelMin: currentYear - 8, modelMax: currentYear - 2 });
        expect(wrapper.vm.isInRange(currentYear - 12)).toBe(false);
        expect(wrapper.vm.isInRange(currentYear - 7)).toBe(true);
    });

    it('bounds sparse historic publication years to bars that fit the panel', () => {
        const wrapper = mount(PubYearPanel, {
            props: {
                histogramData: [{ bin: 1579, count: 2 }, { bin: 2026, count: 3 }],
            },
        });

        expect(wrapper.vm.histogram.length).toBeLessThanOrEqual(60);
        expect(wrapper.vm.dataRange).toEqual({ min: 1579, max: 2026 });
        expect(wrapper.vm.histogram.reduce((total, bin) => total + bin.count, 0)).toBe(5);
        expect(wrapper.findAll('.pub-year-histogram-bar')).toHaveLength(wrapper.vm.histogram.length);
        expect(wrapper.find('.pub-year-histogram').attributes('class')).toContain('pub-year-histogram');
    });

    it('keeps the slider handles in place when applied filters narrow the histogram', async () => {
        const wrapper = mount(PubYearPanel, {
            props: {
                histogramData: [{ bin: 1990, count: 2 }, { bin: 2020, count: 3 }],
            },
        });
        const [minInput, maxInput] = wrapper.findAll('.dual-range-input');

        await wrapper.setProps({ modelMin: 2000, modelMax: 2010 });
        await wrapper.setProps({
            histogramData: [{ bin: 2000, count: 2 }, { bin: 2010, count: 3 }],
        });

        expect(minInput.element.min).toBe('1990');
        expect(maxInput.element.max).toBe('2020');
        expect(minInput.element.value).toBe('2000');
        expect(maxInput.element.value).toBe('2010');
        wrapper.unmount();
    });

    it('returns an empty histogram and clamps crossed handles', () => {
        const wrapper = mount(PubYearPanel, { props: { histogramData: [] } });
        expect(wrapper.vm.histogram).toEqual([]);
        expect(wrapper.vm.dataRange).toEqual({ min: currentYear - 10, max: currentYear });

        wrapper.vm.sliderMin = 2020;
        wrapper.vm.sliderMax = 2020;
        wrapper.vm.clampMin();
        expect(wrapper.vm.sliderMin).toBe(2019);
        wrapper.vm.sliderMin = 2020;
        wrapper.vm.sliderMax = 2020;
        wrapper.vm.clampMax();
        expect(wrapper.vm.sliderMax).toBe(2021);
    });
});

describe('MetricDistributionPanel', () => {
    it('keeps the range slider within its track when selected bounds exceed the histogram range', () => {
        const wrapper = mount(MetricDistributionPanel, {
            props: {
                metric: 'rotation',
                metricOptions: [{ value: 'rotation', label: 'Rotation' }],
                histogram: {
                    min_value: 1.5,
                    max_value: 2.5,
                    bins: [{ start: 1.5, end: 2.5, count: 1 }],
                },
                modelMin: 0.8,
                modelMax: 5.7,
                step: 0.1,
                metricLabel: 'Rotation',
                minimumLabel: 'Minimum',
                maximumLabel: 'Maximum',
                valueCountLabel: '1 group',
            },
        });

        expect(wrapper.vm.range).toEqual({ min: 0.8, max: 5.7 });
        expect(wrapper.vm.fillStyle).toEqual({ left: '0%', right: '0%' });
        wrapper.unmount();
    });
});
