import type { Context } from "@deepseek-ai/cordis";
import { readJson } from "../fs.js";

type BridgeMeta = {
  api_base: string;
  job_id: string;
  token: string;
};

type ToolDef = {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
  execute: (args: Record<string, unknown>) => Promise<string>;
};

function define(ctx: Context, tool: ToolDef): void {
  const tools = ctx as Context & {
    tools?: { register: (t: ToolDef) => void };
  };
  tools.tools?.register(tool);
}

async function loadBridge(): Promise<BridgeMeta | null> {
  try {
    return await readJson<BridgeMeta>("drafts/bridge.json");
  } catch {
    return null;
  }
}

async function invoke(skill: string, params: Record<string, unknown>): Promise<string> {
  const bridge = await loadBridge();
  if (!bridge?.api_base || !bridge.job_id || !bridge.token) {
    return `${skill}: 未配置 drafts/bridge.json（请在本轮导演启动前由 AINews 写入）`;
  }
  const url = `${bridge.api_base.replace(/\/$/, "")}/api/premium-videos/${bridge.job_id}/dsh-invoke`;
  const res = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Premium-Dsh-Token": bridge.token,
    },
    body: JSON.stringify({ skill, params }),
  });
  const body = await res.text();
  if (!res.ok) return `${skill} 失败 (${res.status}): ${body}`;
  return body;
}

export function registerHttpTools(ctx: Context): void {
  const skills: Array<{ name: string; skill: string; description: string }> = [
    { name: "premium_describe_images", skill: "describe_images", description: "Run vision captioning for pack images." },
    { name: "premium_narrate", skill: "narrate", description: "Generate narration audio from the current plan." },
    { name: "premium_avatar", skill: "avatar", description: "Generate digital-human clips for on-camera lines." },
    { name: "premium_render", skill: "render", description: "Render the final Remotion video." },
    { name: "premium_studio", skill: "studio", description: "Open or refresh Remotion Studio for this job project." },
  ];

  for (const row of skills) {
    define(ctx, {
      name: row.name,
      description: row.description,
      parameters: { type: "object", properties: {} },
      async execute(args) {
        return invoke(row.skill, { ...args } as Record<string, unknown>);
      },
    });
  }

  define(ctx, {
    name: "premium_remotion_add",
    description: "Add a Remotion composition package.",
    parameters: {
      type: "object",
      properties: { package_name: { type: "string" } },
      required: ["package_name"],
    },
    async execute(args) {
      return invoke("remotion_add", { package_name: String(args.package_name ?? "") });
    },
  });
}
