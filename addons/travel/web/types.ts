// The Travel add-on's replies
import type { ISODate } from "@core/types";

export interface Trip { id: number; name: string; destination: string; starts: ISODate | null; ends: ISODate | null; abroad: boolean; travelers: string[]; notes: string; bookings?: number; passport_problems?: number; past?: boolean }
export interface Booking { id: number; trip_id: number; kind: string; title: string; on_date: ISODate | null; confirmation: string; item_id: number | null; notes: string; path: string | null; file_name: string | null }
export interface PassportCheck { traveler: string; expires: ISODate | null; source: string | null; link: string | null; state: "ok" | "short" | "expired" | "unknown"; needed_until: ISODate | null }
export interface TripPage { trip: Trip; groups: { kind: string; label: string; bookings: Booking[] }[]; kinds: { kind: string; label: string }[]; passports: PassportCheck[]; family: boolean }
export interface Found { item_id: number; title: string; path: string; kind: string; on_date: ISODate | null }
