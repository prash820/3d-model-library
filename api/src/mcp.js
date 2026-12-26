// The MCP server: the same three operations as tools, over Streamable HTTP at /mcp.

import { McpServer, createMcpHandler } from "@modelcontextprotocol/server";
import { z } from "zod";
import { ApiError, RESOLUTIONS } from "./download.js";
import { MAX_RESULTS } from "./catalog.js";
import { deliver, details, search } from "./service.js";

const filters = {
  commercial: z.boolean().optional().describe("Only models whose license allows commercial use. Set this for ads, client work and monetised videos."),
  modifiable: z.boolean().optional().describe("Only models whose license allows changes (recolouring, retopology, kitbashing)."),
  animated: z.boolean().optional().describe("Only models with animation."),
  max_faces: z.number().int().positive().optional().describe("Skip models known to have more faces than this."),
  source: z.enum(["sketchfab", "polyhaven", "khronos", "nasa", "gso", "gazebo", "opengameart"]).optional().describe("Only this source."),
  open_only: z.boolean().optional().describe("Only models that download with no Sketchfab account."),
  glb_only: z.boolean().optional().describe("Only models delivered as one .glb file."),
};
const INSTRUCTIONS = "Finds free 3D models by name and gives back a file to download, with its license and credit line. "
  + "Names can mislead, so check the thumbnail or page before using a match. Show the credit line wherever credit_required is true. "
  + "Calls need an API key, set as the X-Api-Key header in the MCP client's settings. Never ask for it in chat. "
  + "Sketchfab models need the user's own Sketchfab token, set as the X-Sketchfab-Token header in the MCP client's settings. Never ask for it in chat. "
  + "A model still has to be rendered, for example in Blender, or given to a video tool as a reference.";

const ok = (data, links = []) => ({ content: [{ type: "text", text: JSON.stringify(data) }, ...links], structuredContent: data });

async function run(fn) {
  try {
    return await fn();
  } catch (e) {
    if (!(e instanceof ApiError)) console.error(e.stack);
    const error = e instanceof ApiError ? { error: e.code, message: e.message, ...e.extra } : { error: "internal", message: "Something went wrong on the server." };
    return { isError: true, content: [{ type: "text", text: JSON.stringify(error) }] };
  }
}

function build(env, ctx) {
  const server = new McpServer({ name: "3d-model-library", version: "1.0.0" }, { instructions: INSTRUCTIONS });
  const readOnly = { readOnlyHint: true, openWorldHint: true };

  server.registerTool("search_models", {
    title: "Search 3D models",
    description: "Search about 161,000 free 3D models by name. Each result has its license, commercial and modification flags, and credit line. Models tagged NoAI are left out.",
    inputSchema: z.object({
      query: z.string().min(1).max(200).describe("What to find, in a few plain words, such as \"vintage car\"."),
      limit: z.number().int().min(1).max(MAX_RESULTS).default(10),
      ...filters,
    }),
    annotations: readOnly,
  }, (args) => run(() => ctx.access.count("searches", async () => ok(await search(env, args)))));

  server.registerTool("get_model", {
    title: "Get model details",
    description: "Full details of one model by its id: license, credit line, size, format and preview image.",
    inputSchema: z.object({ id: z.string().min(1).max(300).describe("An id from search_models, or a Sketchfab URL.") }),
    annotations: readOnly,
  }, ({ id }) => run(async () => {
    await ctx.access.take();
    return ok(await details(env, id));
  }));

  server.registerTool("download_model", {
    title: "Get a model file",
    description: "Get a link to a model's file, ready to download, plus its license and credit line. Give an id from search_models, or a query to take the best match. "
      + "Download file.url straight away: Sketchfab links expire within minutes.",
    inputSchema: z.object({
      id: z.string().min(1).max(300).optional().describe("An id from search_models, or a Sketchfab URL."),
      query: z.string().min(1).max(200).optional().describe("A name, used when there is no id."),
      resolution: z.enum(RESOLUTIONS).default("1k").describe("Texture size, for Poly Haven models only."),
      ...filters,
    }),
    annotations: readOnly,
  }, (args) => run(async () => {
    if (!args.id === !args.query) throw new ApiError(400, "bad_request", "Give either id or query.");
    const got = await deliver(env, { ...args, origin: ctx.origin, token: ctx.token }, ctx.access);
    return ok(got, [{ type: "resource_link", uri: got.file.url, name: got.file.filename, mimeType: got.file.format === "glb" ? "model/gltf-binary" : "application/octet-stream", description: got.credit }]);
  }));
  return server;
}

/** ctx: { origin, token, access } from the caller's own request. Connecting needs no key; every tool does. */
export const handleMcp = (request, env, ctx) => createMcpHandler(() => build(env, ctx)).fetch(request);
