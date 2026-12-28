// Kilograms and pounds. A weight is kept in kg whatever the runner reads, and turned at the edge, as distances are
// (domain/units.ts). There is no weight unit of its own yet: Garmin set to miles reads pounds, the "statute" setting's own pair.
import type { Unit } from '../../domain/units';

export const LB_PER_KG = 2.2046226218;

export type WeightUnit = 'kg' | 'lb';
export const weightUnitFor = (unit: Unit): WeightUnit => (unit === 'mi' ? 'lb' : 'kg');

/** kg as a number in the unit. Pounds go to the nearest half, so 45 lb typed is 45 lb read back; kg to a hundredth (1.25 kg plates). */
export function fromKg(kg: number, unit: WeightUnit): number {
  return unit === 'lb' ? Math.round(kg * LB_PER_KG * 2) / 2 : Math.round(kg * 100) / 100;
}

export function toKg(value: number, unit: WeightUnit): number {
  return unit === 'lb' ? Math.round((value / LB_PER_KG) * 10000) / 10000 : value;
}

/** "22.5", "45": the figure alone. */
export const weightText = (kg: number, unit: WeightUnit): string => String(fromKg(kg, unit));

/** The steps the − and + keys can take, and the one they take until the runner says. */
export const WEIGHT_STEPS: Record<WeightUnit, readonly number[]> = { kg: [1, 1.25, 2.5, 5], lb: [2.5, 5, 10] };
export const DEFAULT_STEP: Record<WeightUnit, number> = { kg: 2.5, lb: 5 };
