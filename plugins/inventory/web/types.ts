// The Home inventory extra's types
import type { ISODate, Item } from "@core/types";

export interface InventoryItem {
  id: number; name: string; category: string; room: string; brand: string; model: string; serial: string;
  purchased: ISODate | null; price: number | string | null; warranty_until: ISODate | null; notes: string;
  files: number[]; file_rows: Item[];
}
export interface InventoryState { items: InventoryItem[]; total: number; categories: string[]; missing_receipts: number }
