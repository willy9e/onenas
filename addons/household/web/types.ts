// The Home inventory add-on's types
import type { ISODate, Item } from "@core/types";

export interface InventoryItem {
  id: number; name: string; category: string; room: string; brand: string; model: string; serial: string;
  purchased: ISODate | null; price: number | string | null; warranty_until: ISODate | null; notes: string;
  files: number[]; file_rows: Item[]; hidden_files: number;
}
export interface InventoryState { items: InventoryItem[]; total: number; categories: string[]; missing_receipts: number }
export interface UpkeepTask {
  id: number; name: string; every_months: number; last_done: ISODate | null; next_due: ISODate | null; overdue: boolean;
  inventory_id: number | null; item_name: string | null; place: string; notes: string; times: number; spent: number | null;
}
export interface UpkeepState { tasks: UpkeepTask[]; starters: { name: string; every_months: number }[]; items: { id: number; name: string }[]; places: string[]; spent_year: number }
export interface UpkeepLog { id: number; task_id: number; done_on: ISODate; who: string; cost: number | string | null; notes: string; item_id: number | null; path: string | null; file_name: string | null }
