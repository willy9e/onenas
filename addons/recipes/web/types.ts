// The Recipes add-on's replies
import type { ISODate } from "@core/types";

export interface Recipe { id: number; item_id: number | null; title: string; ingredients: string[]; tags: string[]; minutes: number | null; servings: number | null; steps?: string; notes?: string; path?: string | null }
export interface RecipeList { recipes: Recipe[]; tags: { tag: string; n: number }[]; still_looking: number }
export interface MealPlan { start: ISODate; slots: string[]; days: { day: ISODate; meals: Record<string, Recipe | null> }[]; shopping: { item: string; lines: string[]; recipes: string[] }[] }
