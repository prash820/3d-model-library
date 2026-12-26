// Machine-readable description, for tools that import an API from its OpenAPI file.

const q = (name, description, schema = { type: "boolean" }, required = false) => ({ name, in: "query", required, description, schema });
const FILTERS = [
  q("commercial", "Only licenses that allow commercial use"),
  q("modifiable", "Only licenses that allow changes"),
  q("animated", "Only animated models"),
  q("open_only", "Only models that need no Sketchfab account"),
  q("glb_only", "Only models delivered as one .glb"),
  q("max_faces", "Skip models known to have more faces", { type: "integer", minimum: 1 }),
  q("source", "Only this source", { type: "string", enum: ["sketchfab", "polyhaven", "khronos", "nasa", "gso", "gazebo", "opengameart"] }),
];
const DELIVERY = [
  q("resolution", "Texture size, Poly Haven only", { type: "string", enum: ["1k", "2k", "4k"], default: "1k" }),
  q("allow_noai", "Also deliver models tagged NoAI. Only for work where no AI tool takes the model as input"),
];
const ID = { name: "id", in: "path", required: true, schema: { type: "string" }, description: "Model id from a search result" };
const NAME = q("q", "What to find, in a few plain words", { type: "string", maxLength: 200 }, true);
const ref = (name) => ({ $ref: `#/components/schemas/${name}` });
const body = (schema, description) => ({ description, content: { "application/json": { schema } } });
const FAIL = { default: body(ref("Error"), "What went wrong, in `error` and `message`") };
const str = { type: "string" }, bool = { type: "boolean" }, int = { type: "integer" };

export const openapi = (origin) => ({
  openapi: "3.1.0",
  info: { title: "3D Model Library", version: "1.0.0", description: "Find a free 3D model by name and get its file, license and credit line." },
  servers: [{ url: origin }],
  security: [{ key: [] }, { key: [], sketchfab: [] }],
  paths: {
    "/v1/search": { get: { operationId: "searchModels", summary: "Search models by name", parameters: [NAME, q("limit", "How many results", { type: "integer", minimum: 1, maximum: 20, default: 10 }), ...FILTERS, q("include_noai", "Also list models tagged NoAI")],
      responses: { 200: body({ type: "object", properties: { query: str, count: int, results: { type: "array", items: ref("Model") } } }, "Best matches first"), ...FAIL } } },
    "/v1/models/{id}": { get: { operationId: "getModel", summary: "Details of one model", parameters: [ID], responses: { 200: body(ref("Model"), "The model"), ...FAIL } } },
    "/v1/models/{id}/download": { get: { operationId: "downloadModel", summary: "A link to the model's file, with license and credit", parameters: [ID, ...DELIVERY], responses: { 200: body(ref("Download"), "Where to get the file"), ...FAIL } } },
    "/v1/models/{id}/file": { get: { operationId: "getModelFile", summary: "The file itself, or a redirect to it", parameters: [ID, ...DELIVERY], responses: { 200: { description: "A .glb", content: { "model/gltf-binary": {} } }, 302: { description: "The file is at Location" }, ...FAIL } } },
    "/v1/download": { get: { operationId: "downloadByName", summary: "Best match for a name, as a link to its file", parameters: [NAME, ...FILTERS, ...DELIVERY], responses: { 200: body(ref("Download"), "Where to get the file"), ...FAIL } } },
    "/v1/usage": { get: { operationId: "getUsage", summary: "What your key has used this month", responses: { 200: body(ref("Usage"), "Counts and limits"), ...FAIL } } },
  },
  components: {
    securitySchemes: {
      key: { type: "apiKey", in: "header", name: "X-Api-Key", description: "The key you were given for this server." },
      sketchfab: { type: "apiKey", in: "header", name: "X-Sketchfab-Token", description: "The caller's own Sketchfab API token. Needed for Sketchfab models only. Passed to Sketchfab, never stored." },
    },
    schemas: {
      License: { type: "object", properties: { id: str, url: { type: ["string", "null"] }, commercial_use: bool, modifications: bool, share_alike: bool, credit_required: bool, note: str } },
      AiUse: { type: "object", properties: { allowed: bool, note: str } },
      Model: { type: "object", properties: { id: str, name: str, source: str, author: { type: ["string", "null"] }, page: str, thumbnail: { type: ["string", "null"] }, license: ref("License"), credit: str, ai_use: ref("AiUse"), needs_sketchfab_token: bool, delivered_as: str, faces: { type: ["integer", "null"] }, bytes: { type: ["integer", "null"] }, animated: bool, category: str, tags: { type: "array", items: str }, match: { type: "number" }, good_match: bool } },
      Download: { type: "object", properties: { id: str, name: str, source: str, page: str, file: { type: "object", properties: { url: str, filename: str, format: str, bytes: int, expires_in_seconds: int, self_contained: bool, note: str } }, license: ref("License"), credit: str, ai_use: ref("AiUse"), match: { type: "number" }, usage: ref("Usage") } },
      Usage: { type: "object", properties: { models_used: int, models_limit: int, searches_used: int, searches_limit: int, resets_at: str } },
      Error: { type: "object", properties: { error: str, message: str } },
    },
  },
});
