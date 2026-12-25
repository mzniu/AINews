import { readFileSync } from "node:fs";
import { mkdir, readFile, readdir, stat, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const patchDir = dirname(fileURLToPath(import.meta.url));
const workspaceRoot = () => process.cwd();

async function readJson(rel) {
  const raw = await readFile(join(workspaceRoot(), rel), "utf8");
  return JSON.parse(raw);
}

async function writeJson(rel, value) {
  const full = join(workspaceRoot(), rel);
  await mkdir(dirname(full), { recursive: true });
  await writeFile(full, JSON.stringify(value, null, 2), "utf8");
}

async function writeText(rel, text) {
  const full = join(workspaceRoot(), rel);
  await mkdir(dirname(full), { recursive: true });
  await writeFile(full, text, "utf8");
}

const textOutput = {
  schema: { type: "string" },
  render(_args, value) {
    return [{ type: "text", text: String(value ?? "") }];
  },
};

const TEXT_LIMIT = 200_000;

function toolRoots() {
  const roots = [resolve(workspaceRoot())];
  try {
    const bridge = JSON.parse(readFileSync(join(workspaceRoot(), "drafts", "bridge.json"), "utf8"));
    for (const root of bridge.roots || []) roots.push(resolve(String(root)));
  } catch {
    /* The workspace itself stays usable. */
  }
  return roots;
}

function forbidden(full, writing) {
  const parts = full.split(sep);
  const lower = parts.map((part) => part.toLowerCase());
  if (lower.includes("node_modules") || lower.includes(".git")) return true;
  const base = lower.at(-1) || "";
  if (base === ".env" || base.endsWith(".pem") || base.endsWith(".key")) return true;
  if (writing && (lower.includes("runtime") || base.endsWith(".db") || base.endsWith(".sqlite") || base.endsWith(".sqlite3"))) {
    return true;
  }
  return false;
}

function allowedFile(rel) {
  const raw = String(rel ?? "").trim();
  if (!raw) return null;
  const full = isAbsolute(raw) ? resolve(raw) : resolve(workspaceRoot(), raw);
  const inside = toolRoots().some((root) => {
    const fromRoot = relative(root, full);
    return fromRoot === "" || (fromRoot && !fromRoot.startsWith("..") && !isAbsolute(fromRoot));
  });
  return inside ? full : null;
}

function register(ctx, tool) {
  ctx.tools.register({ ...tool, output: textOutput });
}

async function loadBridge() {
  try {
    return await readJson("drafts/bridge.json");
  } catch {
    return null;
  }
}

async function invokeSkill(skill, params) {
  const bridge = await loadBridge();
  if (!bridge?.api_base || !bridge.job_id || !bridge.token) {
    return `${skill}: 未配置 drafts/bridge.json`;
  }
  const url = `${String(bridge.api_base).replace(/\/$/, "")}/api/premium-videos/${bridge.job_id}/dsh-invoke`;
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

export const name = "ainews-premium-tools";
export const inject = ["tools"];

export function apply(ctx) {
  register(ctx, {
    name: "reply_to_user",
    description: "Write the user-visible reply (plain Chinese) to drafts/reply.txt.",
    parameters: {
      type: "object",
      properties: { text: { type: "string" } },
      required: ["text"],
    },
    async execute(args) {
      const text = String(args.text ?? "").trim();
      if (!text) return "reply_to_user: empty text";
      await writeText("drafts/reply.txt", text);
      return "已写入 drafts/reply.txt";
    },
  });

  register(ctx, {
    name: "read_plan",
    description: "Read drafts/plan.json.",
    parameters: { type: "object", properties: {} },
    async execute() {
      try {
        return JSON.stringify(await readJson("drafts/plan.json"), null, 2);
      } catch {
        return "{}";
      }
    },
  });

  register(ctx, {
    name: "update_plan",
    description: "Replace drafts/plan.json with a full plan object.",
    parameters: {
      type: "object",
      properties: { plan: { type: "object" } },
      required: ["plan"],
    },
    async execute(args) {
      if (!args.plan || typeof args.plan !== "object") return "update_plan: plan must be an object";
      await writeJson("drafts/plan.json", args.plan);
      return "已更新 drafts/plan.json";
    },
  });

  register(ctx, {
    name: "list_directory",
    description: "List a directory in this workspace, the task data directory, the cut folder, or the Remotion project. Path may be relative or absolute.",
    parameters: {
      type: "object",
      properties: { path: { type: "string", description: "Directory. Omit to list the workspace." } },
    },
    async execute(args) {
      const full = allowedFile(args.path || ".");
      if (!full || forbidden(full, false)) return "list_directory: 这个路径不能列";
      try {
        const info = await stat(full);
        if (!info.isDirectory()) return `list_directory: 不是目录 ${full}`;
        const rows = await readdir(full, { withFileTypes: true });
        const lines = [];
        for (const row of rows) {
          if (row.name === "node_modules" || row.name === ".git") continue;
          if (lines.length >= 200) break;
          let size = "";
          if (row.isFile()) {
            try { size = ` ${(await stat(join(full, row.name))).size}`; } catch { size = ""; }
          }
          lines.push(`${row.isDirectory() ? "dir" : "file"} ${join(full, row.name)}${size}`);
        }
        return lines.join("\n") || "(空目录)";
      } catch {
        return "list_directory: 目录不存在";
      }
    },
  });

  register(ctx, {
    name: "read_text_file",
    description: "Read a UTF-8 text file in this workspace, the task data directory, the cut folder, or the Remotion project. Audio and video return the path and size only.",
    parameters: {
      type: "object",
      properties: {
        path: { type: "string", description: "Relative or absolute path." },
      },
      required: ["path"],
    },
    async execute(args) {
      const full = allowedFile(args.path);
      if (!full || forbidden(full, false)) return "read_text_file: 这个路径不能读";
      try {
        const info = await stat(full);
        if (!info.isFile()) return "read_text_file: 不是文件";
        const media = /\.(mp4|mov|webm|mp3|wav|png|jpe?g|webp|gif)$/i.test(full);
        if (media || info.size > TEXT_LIMIT) return `文件 ${full} 大小 ${info.size} 字节`;
        return await readFile(full, "utf8");
      } catch {
        return "read_text_file: 文件不存在";
      }
    },
  });

  register(ctx, {
    name: "write_text_file",
    description: "Write a UTF-8 text file in this workspace, the task data directory, or the Remotion project. Do not write node_modules, runtime, or secrets.",
    parameters: {
      type: "object",
      properties: {
        path: { type: "string", description: "Relative or absolute path, for example video-project/src/compositions/NarratedCut.tsx." },
        text: { type: "string", description: "Full file contents." },
      },
      required: ["path", "text"],
    },
    async execute(args) {
      const full = allowedFile(args.path);
      if (!full || forbidden(full, true)) return "write_text_file: 这个路径不能写";
      const text = String(args.text ?? "");
      if (!text.trim()) return "write_text_file: 内容是空的";
      if (full.endsWith(`${sep}src${sep}index.ts`) && !text.includes("registerRoot")) {
        return "write_text_file: 不要删掉 src/index.ts 里的注册入口";
      }
      await mkdir(dirname(full), { recursive: true });
      await writeFile(full, text, "utf8");
      return `已写入 ${full}`;
    },
  });

  register(ctx, {
    name: "list_material_images",
    description: "List images from material/images/index.json.",
    parameters: { type: "object", properties: {} },
    async execute() {
      try {
        const index = await readJson("material/images/index.json");
        const images = Array.isArray(index) ? index : (index.images ?? []);
        return JSON.stringify(images, null, 2);
      } catch {
        return "[]";
      }
    },
  });

  register(ctx, {
    name: "enqueue_skills",
    description: "Queue skills for AINews after this turn (drafts/actions.json).",
    parameters: {
      type: "object",
      properties: {
        actions: { type: "array", items: { type: "object" } },
      },
      required: ["actions"],
    },
    async execute(args) {
      if (!Array.isArray(args.actions)) return "enqueue_skills: actions must be an array";
      await writeJson("drafts/actions.json", { actions: args.actions });
      return `已排队 ${args.actions.length} 个技能`;
    },
  });

  register(ctx, {
    name: "premium_search_images",
    description: "Search the image asset library by what the picture should show. Returns image_id, description, and watermark. watermark true means a watermark was found when the image was selected.",
    parameters: {
      type: "object",
      properties: {
        query: { type: "string", description: "Visual description, for example 展位空桌 or 机械臂拧魔方." },
        limit: { type: "integer", description: "How many images to return, from 1 to 12." },
      },
      required: ["query"],
    },
    async execute(args) {
      return invokeSkill("search_images", { query: String(args.query ?? ""), limit: args.limit ?? 8 });
    },
  });

  register(ctx, {
    name: "premium_remove_watermark",
    description: "Remove the watermark from one selected image. Detection already ran when the image was selected. Pass image_id.",
    parameters: {
      type: "object",
      properties: {
        image_id: { type: "string", description: "Image id from the material pack or a search result." },
      },
      required: ["image_id"],
    },
    async execute(args) {
      return invokeSkill("remove_watermark", { image_id: String(args.image_id ?? "") });
    },
  });

  register(ctx, {
    name: "premium_select_playbook",
    description: "Choose the best playbook for this film before writing narration. Optional name selects that playbook instead of ranking. The choice only shapes spoken lines.",
    parameters: {
      type: "object",
      properties: {
        name: { type: "string", description: "Playbook name when the user named one. Omit to rank from the library." },
      },
    },
    async execute(args) {
      return invokeSkill("select_playbook", { name: String(args.name ?? "") });
    },
  });

  register(ctx, {
    name: "premium_select_effects",
    description: "Choose one effect for each narration chapter from that chapter's copy, not from the short spoken lines alone. Pass chapters with copy, title, line_ids, effect, reason, and optional headline, left, right. Pass name when the user names one effect for every chapter.",
    parameters: {
      type: "object",
      properties: {
        name: { type: "string", description: "Effect name when the user named one. Applies to every chapter." },
        chapters: {
          type: "array",
          items: { type: "object" },
          description: "Chapters. Each item has copy, title, line_ids, effect, reason, and optional headline, left, right. copy is the chapter text the effect and pictures are designed from.",
        },
      },
    },
    async execute(args) {
      return invokeSkill("select_effects", {
        name: String(args.name ?? ""),
        chapters: Array.isArray(args.chapters) ? args.chapters : [],
      });
    },
  });

  register(ctx, {
    name: "premium_insert_motion",
    description: "Render a 3 to 8 second portrait animation and play it on one spoken line. kind is number, chart, or mechanism. Numbers must already appear in the loaded article. Photos and people stay as library images.",
    parameters: {
      type: "object",
      properties: {
        line_id: { type: "string" },
        kind: { type: "string", description: "number, chart, or mechanism" },
        duration: { type: "number" },
        number: { type: "object", description: "label, value, optional suffix and decimals" },
        chart: { type: "object", description: "title, unit, series, optional highlight" },
        mechanism: { type: "object", description: "steps with text and icon" },
      },
    },
    async execute(args) {
      return invokeSkill("insert_motion", {
        line_id: String(args.line_id ?? ""),
        kind: String(args.kind ?? ""),
        duration: args.duration,
        number: args.number ?? {},
        chart: args.chart ?? {},
        mechanism: args.mechanism ?? {},
      });
    },
  });

  const copyFields = {
    wechat: { type: "object", description: "title, body, and titles. Each title has text and strategy." },
    xiaohongshu: { type: "object", description: "title, body, tags, and titles." },
    channels: { type: "object", description: "hook, segments, and cta. Each segment has visual and dialogue." },
    imagePrompts: {
      type: "array",
      items: { type: "object" },
      description: "Each item has role, ratio, use, and prompt. One ratio must be 9:16.",
    },
  };

  register(ctx, {
    name: "premium_write_wechat",
    description:
      "Save the WeChat article draft for this film before writing the spoken plan. Call once with only the WeChat fields. Numbers and amounts must already appear in the loaded article.",
    parameters: {
      type: "object",
      properties: { wechat: copyFields.wechat },
      required: ["wechat"],
    },
    async execute(args) {
      return invokeSkill("write_copy", { wechat: args.wechat ?? {} });
    },
  });

  register(ctx, {
    name: "premium_write_xiaohongshu",
    description:
      "Save the Xiaohongshu note for this film before writing the spoken plan. Call after premium_write_wechat.",
    parameters: {
      type: "object",
      properties: { xiaohongshu: copyFields.xiaohongshu },
      required: ["xiaohongshu"],
    },
    async execute(args) {
      return invokeSkill("write_copy", { xiaohongshu: args.xiaohongshu ?? {} });
    },
  });

  register(ctx, {
    name: "premium_write_channels",
    description:
      "Save the Channels spoken script. Needs hook, at least two segments with separate visual and dialogue, and cta. Call after the Xiaohongshu tool.",
    parameters: {
      type: "object",
      properties: { channels: copyFields.channels },
      required: ["channels"],
    },
    async execute(args) {
      return invokeSkill("write_copy", { channels: args.channels ?? {} });
    },
  });

  register(ctx, {
    name: "premium_write_image_prompts",
    description:
      "Save image-generation prompts for this film, including at least one 9:16 prompt. Call last among the copy tools.",
    parameters: {
      type: "object",
      properties: { image_prompts: copyFields.imagePrompts },
      required: ["image_prompts"],
    },
    async execute(args) {
      return invokeSkill("write_copy", {
        image_prompts: Array.isArray(args.image_prompts) ? args.image_prompts : [],
      });
    },
  });

  register(ctx, {
    name: "premium_write_copy",
    description:
      "Legacy all-in-one copy tool. Prefer premium_write_wechat, premium_write_xiaohongshu, premium_write_channels, premium_write_image_prompts in four separate calls.",
    parameters: {
      type: "object",
      properties: {
        wechat: copyFields.wechat,
        xiaohongshu: copyFields.xiaohongshu,
        channels: copyFields.channels,
        image_prompts: copyFields.imagePrompts,
      },
    },
    async execute(args) {
      return invokeSkill("write_copy", {
        wechat: args.wechat ?? {},
        xiaohongshu: args.xiaohongshu ?? {},
        channels: args.channels ?? {},
        image_prompts: Array.isArray(args.image_prompts) ? args.image_prompts : [],
      });
    },
  });

  register(ctx, {
    name: "premium_studio_suggest",
    description:
      "Read-only content-studio router. Returns phase, summary, suggested_actions, and next tool/skill. Does not enqueue or mutate plan. Call before copy work or when unsure what to do next. Optional user_intent restates the user's goal this turn.",
    parameters: {
      type: "object",
      properties: {
        user_intent: { type: "string", description: "Optional paraphrase of what the user wants this turn." },
      },
    },
    async execute(args) {
      return invokeSkill("studio_suggest", { user_intent: String(args.user_intent ?? "") });
    },
  });

  register(ctx, {
    name: "premium_export_podcast",
    description: "Export podcast audio bundle only (no video). Requires narrate first. Optional title.",
    parameters: {
      type: "object",
      properties: { title: { type: "string" } },
    },
    async execute(args) {
      return invokeSkill("export_podcast", { title: String(args.title ?? "") });
    },
  });

  register(ctx, {
    name: "premium_review_frames",
    description: "After a film exists, sample frames where each chapter effect is visible and describe problems in the picture. Call again after changing effects and rendering. Stop automatic re-renders when the result says the film was reviewed three times.",
    parameters: { type: "object", properties: {} },
    async execute(_args) {
      return invokeSkill("review_frames", {});
    },
  });

  register(ctx, {
    name: "premium_look_review_frame",
    description:
      "Analyze one review JPEG with the vision model from AINews settings (not read_image). Use path from premium_review_frames frames[].path. Do not use read_image on these files.",
    parameters: {
      type: "object",
      properties: {
        path: { type: "string", description: "Absolute path to frame-XX.jpg from review_frames." },
        chapter: { type: "string" },
        effect_label: { type: "string" },
        headline: { type: "string" },
        copy: { type: "string" },
      },
      required: ["path"],
    },
    async execute(args) {
      return invokeSkill("look_review_frame", { ...args });
    },
  });

  register(ctx, {
    name: "premium_create_publish_job",
    description: "Create a publish-queue task for the finished film after the user asks to publish. scheduled_at is Beijing local time YYYY-MM-DDTHH:MM:SS; omit it to publish as soon as the queue runs. Omit account_id and platform when several accounts are logged in and you need the list.",
    parameters: {
      type: "object",
      properties: {
        title: { type: "string" },
        description: { type: "string" },
        tags: { type: "array", items: { type: "string" } },
        account_id: { type: "string" },
        platform: { type: "string", description: "Platform id or Chinese name, for example douyin or 抖音." },
        scheduled_at: { type: "string", description: "Beijing local time, for example 2026-11-16T08:00:00." },
      },
    },
    async execute(args) {
      return invokeSkill("create_publish", {
        title: args.title ?? "",
        description: args.description ?? "",
        tags: args.tags ?? [],
        account_id: args.account_id ?? "",
        platform: args.platform ?? "",
        scheduled_at: args.scheduled_at ?? "",
      });
    },
  });

  for (const row of [
    { name: "premium_describe_images", skill: "describe_images" },
    { name: "premium_narrate", skill: "narrate" },
    { name: "premium_avatar", skill: "avatar" },
    { name: "premium_render", skill: "render" },
    { name: "premium_studio", skill: "studio" },
  ]) {
    register(ctx, {
      name: row.name,
      description: `Run premium skill ${row.skill} via AINews.`,
      parameters: { type: "object", properties: {} },
      async execute(args) {
        return invokeSkill(row.skill, { ...args });
      },
    });
  }

  register(ctx, {
    name: "premium_remotion_add",
    description: "Add a Remotion package (remotion_add).",
    parameters: {
      type: "object",
      properties: { package_name: { type: "string" } },
      required: ["package_name"],
    },
    async execute(args) {
      return invokeSkill("remotion_add", { package_name: String(args.package_name ?? "") });
    },
  });
}
