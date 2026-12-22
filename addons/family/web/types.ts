// The Family records add-on's replies
import type { ISODate } from "@core/types";

export interface Person { id: number; name: string; birthday: ISODate | null; keywords: string[]; notes: string; kind: "person" | "pet"; species: string; chip: string; vet: string; records?: number; next_expiry?: ISODate | null }
export interface Rec { id: number; person_id: number; kind: string; title: string; on_date: ISODate | null; expires: ISODate | null; item_id: number | null; notes: string; path: string | null; file_name: string | null }
export interface PersonPage { person: Person; groups: { kind: string; label: string; records: Rec[] }[]; kinds: { kind: string; label: string }[]; age: number | null }
export interface Suggestion { item_id: number; title: string; path: string; kind: string; on_date: ISODate | null; expires: ISODate | null }
