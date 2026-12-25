// The Small business add-on's replies
import type { ISODate } from "@core/types";

export interface Invoice { id: number; number: string; client_id: number | null; client: string | null; issued: ISODate; due: ISODate | null; amount: number; paid_on: ISODate | null; item_id: number | null; notes: string; overdue?: boolean }
export interface Client { id: number; name: string; email: string; notes: string; paid: number; owed: number; invoices: number }
export interface Trip { id: number; day: ISODate; miles: number; purpose: string; route: string }
export interface Expense { id: number; path: string; name: string; title: string | null; correspondent: string | null; amount: number; d: ISODate; line: string; label: string }
export interface Line { line: string; label: string; total: number; items: Expense[] }
export interface Business {
  year: number; income: number; lines: Line[]; miles: number; mileage_deduction: number; car_receipts_not_counted: number; expenses: number; net: number;
  invoices: Invoice[]; unpaid: Invoice[]; owed: number; overdue: number; clients: Client[]; trips: Trip[]; next_number: string;
  packages: { sent: number; received: number; all: number };
  settings: { folders: string[]; tag: string; rate: number; name: string };
}
