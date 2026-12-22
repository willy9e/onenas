// The Subscriptions add-on's replies
import type { ISODate } from "@core/types";

export interface Sub {
  key: string; name: string; found_as: string; cadence: "weekly" | "monthly" | "quarterly" | "yearly"; amount: number; per_month: number; per_year: number;
  last: ISODate; next: ISODate; times: number; since: ISODate; source: "documents" | "bank"; item_id: number | null;
  price_rise: { from: number; to: number; on: ISODate } | null; status: "" | "keep" | "cancel" | "cancelled" | "not"; note: string; trial_ends: ISODate | null; active: boolean;
}
export interface Trial { item_id: number | null; name: string; ends: ISODate; path: string }
export interface Subs { subscriptions: Sub[]; ignored: Sub[]; per_month: number; per_year: number; to_cancel: number; price_rises: Sub[]; trials: Trial[] }
