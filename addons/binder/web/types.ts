// The Emergency binder add-on's replies
import type { ISODate, ISOTime } from "@core/types";

export interface Entry { id: number; section: string; title: string; body: string; item_id: number | null; sort: number; path: string | null; file_name: string | null; file_title: string | null }
export interface Section { key: string; label: string; hint: string; entries: Entry[] }
export interface Binder {
  sections: Section[];
  family: { id: number; name: string; birthday: ISODate | null; notes: string; kind: string; species: string; vet: string; ids: { title: string; expires: ISODate | null }[] }[];
  home: { items: number; total: number; top: { name: string; price: number; room: string }[] } | null;
  suggested: { id: number; path: string; name: string; title: string | null; doc_type: string | null }[];
  updated: ISOTime | null; saved: ISODate | null;
}
