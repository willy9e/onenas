// Made by app/web/tools/gen_api_types.py from plugins/rentals/extra_rentals/schemas.py. Don't edit by hand:
// change schemas.py and run the script. The tests check real replies against the same shapes.

import type { Item } from "@core/types";

export interface Property {
  id: number;
  name: string;
  address: string | null;
  folders: string[];
  keywords: string[];
  created_at?: string;
  n?: number;
  year_total?: number;
  next_date?: string | null;
  year?: number;
}

export interface PropertyYear {
  year: number;
  n: number;
  total: number;
  by: Record<string, number>;
}

export interface PropertyBucket {
  key: string;
  label: string;
  n: number;
  total: number;
  items: Item[];
}

/** A property's documents for a year, sorted into buckets. */
export interface PropertyDetail {
  property: Property;
  year: number | null;
  years: PropertyYear[];
  buckets: PropertyBucket[];
  upcoming: Item[];
  total: number;
  labels: Record<string, string>;
}

export interface ReportLine {
  line: string;
  label: string;
  kind: "income" | "expense";
  total: number;
  items: Item[];
}

/** A property's year by Schedule E line. */
export interface PropertyReport {
  property: Property;
  year: number;
  lines: ReportLine[];
  income: number;
  expenses: number;
  net: number;
  no_amount: Item[];
  unsorted: Item[];
  documents: number;
}

/** A transaction from a bank export. Money out is negative. */
export interface BankTxn {
  id: number;
  account: string;
  posted: string;
  amount: number;
  payee: string;
  memo: string;
  property_id: number | null;
  property: string | null;
  line: string | null;
  line_label: string | null;
  tagged_by: "auto" | "you" | null;
  receipt_id: number | null;
  receipt_by: "auto" | "you" | null;
  receipt: string | null;
  no_receipt: boolean;
  needs_receipt: boolean;
  file_id: number | null;
}

export interface BankAccount {
  account: string;
  n: number;
  first: string;
  last: string;
  property_id: number | null;
}

export interface BankLine {
  line: string;
  label: string;
  kind: "income" | "expense" | "skip";
}

export interface BankCounts {
  all: number;
  untagged: number;
  receipt: number;
}

export interface BankList {
  rows: BankTxn[];
  total: number;
  counts: BankCounts;
  accounts: BankAccount[];
  lines: BankLine[];
  files: number;
}

export interface BankUpdate {
  txn: BankTxn;
  also: number;
}

export interface ReceiptCandidate {
  id: number;
  path: string;
  name: string;
  title: string | null;
  correspondent: string | null;
  amount: number;
  doc_date: string;
  ext: string | null;
  kind: string | null;
  score: number;
}

export interface BankReportLine {
  line: string;
  label: string;
  kind: "income" | "expense";
  total: number;
  txns: BankTxn[];
}

/** A property's year by Schedule E line, from its bank transactions. */
export interface BankReport {
  property: Property;
  year: number;
  lines: BankReportLine[];
  income: number;
  expenses: number;
  net: number;
  untagged: BankTxn[];
  missing_receipts: BankTxn[];
  txns: number;
}
