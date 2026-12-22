// The Rentals add-on's types the server doesn't declare in schemas.py (units and leases)
import type { ISODate } from "@core/types";

export interface Unit {
  id: number; property_id: number; name: string; tenant: string; rent: number | string | null; deposit: number | string | null;
  lease_start: ISODate | null; lease_end: ISODate | null; lease_item_id: number | null; notes: string;
  days_left?: number | null; ending?: boolean; document?: string; path?: string;
}
export interface UnitsState { units: Unit[]; rent_roll: { year: number; units: Record<string, number[]>; other: number[]; total: number }; monthly_rent: number }
