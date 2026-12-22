// The Vehicles add-on's replies
import type { ISODate, Item } from "@core/types";

export interface Vehicle {
  id: number; name: string; year: number | null; make: string; model: string; vin: string; plate: string;
  mileage: number | null; mileage_on: ISODate | null; reg_expires: ISODate | null; insurance_expires: ISODate | null; inspection_expires: ISODate | null;
  keywords: string[]; notes: string; miles_now: number | null; next: { what: string; due_on: ISODate } | null; overdue: number; spent_this_year: number;
}
export interface Service { id: number; vehicle_id: number; done_on: ISODate; mileage: number | null; what: string; cost: number | null; shop: string; item_id: number | null; notes: string; receipt_path: string | null }
export interface Reminder { id: number; what: string; every_miles: number | null; every_months: number | null; last_on: ISODate | null; last_miles: number | null; due_on: ISODate | null; due_miles: number | null; miles_left: number | null; overdue: boolean }
export interface VehiclePage { vehicle: Vehicle; service: Service[]; reminders: Reminder[]; by_year: { year: number; total: number; n: number }[]; documents: Item[]; pace: number | null }
export interface Found { item_id: number; done_on: ISODate; what: string; cost: number; shop: string; path: string }
