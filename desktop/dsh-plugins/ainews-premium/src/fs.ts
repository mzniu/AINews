import { readFile, writeFile, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";

export function workspaceRoot(): string {
  return process.cwd();
}

export async function readJson<T>(relativePath: string): Promise<T> {
  const raw = await readFile(join(workspaceRoot(), relativePath), "utf8");
  return JSON.parse(raw) as T;
}

export async function writeJson(relativePath: string, value: unknown): Promise<void> {
  const full = join(workspaceRoot(), relativePath);
  await mkdir(dirname(full), { recursive: true });
  await writeFile(full, JSON.stringify(value, null, 2), "utf8");
}

export async function writeText(relativePath: string, text: string): Promise<void> {
  const full = join(workspaceRoot(), relativePath);
  await mkdir(dirname(full), { recursive: true });
  await writeFile(full, text, "utf8");
}

export async function readText(relativePath: string): Promise<string> {
  return readFile(join(workspaceRoot(), relativePath), "utf8");
}
