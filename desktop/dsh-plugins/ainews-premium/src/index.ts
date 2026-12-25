/**
 * ainews-premium DSH plugin entry.
 * Install: dsh plugin --profile ainews-premium add file:/absolute/path/to/ainews-premium
 */
import type { Context } from "@deepseek-ai/cordis";
import { registerFileTools } from "./tools/file-tools.js";
import { registerHttpTools } from "./tools/http-tools.js";

export const name = "ainews-premium";
export const inject = ["tools"] as const;

export function apply(ctx: Context): void {
  registerFileTools(ctx);
  registerHttpTools(ctx);
}
