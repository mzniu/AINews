import type { Context } from "@deepseek-ai/cordis";
import { readJson, readText, writeJson, writeText } from "../fs.js";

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

export function registerFileTools(ctx: Context): void {
  define(ctx, {
    name: "reply_to_user",
    description: "Write the user-visible reply for this turn (plain text, Chinese).",
    parameters: {
      type: "object",
      properties: {
        text: { type: "string", description: "Reply body shown in chat." },
      },
      required: ["text"],
    },
    async execute(args) {
      const text = String(args.text ?? "").trim();
      if (!text) return "reply_to_user: empty text";
      await writeText("drafts/reply.txt", text);
      return "已写入 drafts/reply.txt";
    },
  });

  define(ctx, {
    name: "read_plan",
    description: "Read the current plan.json draft.",
    parameters: { type: "object", properties: {} },
    async execute() {
      try {
        const plan = await readJson<unknown>("drafts/plan.json");
        return JSON.stringify(plan, null, 2);
      } catch {
        return "{}";
      }
    },
  });

  define(ctx, {
    name: "update_plan",
    description: "Replace drafts/plan.json with a full plan object (same schema as schema.md).",
    parameters: {
      type: "object",
      properties: {
        plan: { type: "object", description: "Full plan JSON object." },
      },
      required: ["plan"],
    },
    async execute(args) {
      const plan = args.plan;
      if (!plan || typeof plan !== "object") return "update_plan: plan must be an object";
      await writeJson("drafts/plan.json", plan);
      return "已更新 drafts/plan.json";
    },
  });

  define(ctx, {
    name: "list_material_images",
    description: "List image ids and captions from material/images/index.json.",
    parameters: { type: "object", properties: {} },
    async execute() {
      try {
        const index = await readJson<{ images?: unknown[] }>("material/images/index.json");
        return JSON.stringify(index.images ?? [], null, 2);
      } catch {
        return "[]";
      }
    },
  });

  define(ctx, {
    name: "enqueue_skills",
    description:
      "Queue production/material skills for AINews to run after this turn (same shape as drafts/actions.json).",
    parameters: {
      type: "object",
      properties: {
        actions: {
          type: "array",
          items: { type: "object" },
          description: "List of { skill, ...params }.",
        },
      },
      required: ["actions"],
    },
    async execute(args) {
      const actions = args.actions;
      if (!Array.isArray(actions)) return "enqueue_skills: actions must be an array";
      await writeJson("drafts/actions.json", { actions });
      return `已排队 ${actions.length} 个技能`;
    },
  });
}
