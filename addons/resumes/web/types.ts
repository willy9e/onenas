// The Resumes add-on's replies
import type { ISODate } from "@core/types";

export interface ResumeDoc { item_id: number; title: string; name: string; path: string; ext: string | null; kind: string | null; dated: ISODate | null; current: boolean; sensitive: boolean }
export interface ResumePerson { name: string; resumes: ResumeDoc[]; covers: ResumeDoc[] }
export interface Resumes { people: ResumePerson[]; hidden: number }
export interface DiffLine { op: "same" | "added" | "removed"; text: string }
export interface Compare { a: { id: number; title: string }; b: { id: number; title: string }; lines: DiffLine[]; added: number; removed: number }
export interface Check { title: string; found: string[]; missing: string[]; score: number }
export interface JobApp {
  id: number; company: string; role: string; link: string; person: string; status: string; applied_on: ISODate | null; interview_on: ISODate | null;
  follow_up: ISODate | null; resume_id: number | null; cover_id: number | null; contact: string; notes: string; resume_name: string | null; cover_name: string | null;
}
export interface JobApps { apps: JobApp[]; counts: Record<string, number>; statuses: string[] }
