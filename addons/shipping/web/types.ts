// The Shipping add-on's replies
import type { ISODate } from "@core/types";

export interface Address { name?: string; company?: string; street?: string; city?: string; state?: string; zip?: string; country?: string }
export interface Package { key: string; item_id: number | null; title: string; carrier: string; carrier_name: string; number: string; url: string | null; direct: boolean; label: boolean; typed?: boolean;
  service?: string; weight?: string; postage?: number; from?: Address; to?: Address; direction: "sent" | "received" | ""; date: ISODate; delivered_on: ISODate | null; note: string }
export interface Contact extends Address { sent_to: number; from_them: number; last: ISODate; mine: string }
export interface Shipping { year: number; years: number[]; packages: Package[]; has_own: boolean; sent: number; received: number; postage: number; carriers: { name: string; count: number }[]; book: Contact[] }
export interface Choice { carrier: string; carrier_name: string; number: string; url: string; direct: boolean }
