// Pack a multi-file glTF (json + .bin + textures) into one self-contained .glb.

const GLB_MAGIC = 0x46546c67, JSON_CHUNK = 0x4e4f534a, BIN_CHUNK = 0x004e4942;
const MIME = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", ktx2: "image/ktx2" };
const pad4 = (n) => (4 - (n % 4)) % 4;

function dataUri(uri) {
  const m = /^data:([^;,]*)(;base64)?,(.*)$/s.exec(uri);
  if (!m) return null;
  const text = m[2] ? atob(m[3]) : decodeURIComponent(m[3]);
  return { type: m[1], bytes: Uint8Array.from(text, (c) => c.charCodeAt(0)) };
}

/**
 * @param gltf   parsed glTF JSON (changed in place)
 * @param load   async (uri) => Uint8Array, for files the glTF refers to
 * @param limit  largest total size to accept, in bytes
 * @returns {{ size: number, parts: Uint8Array[] }} the .glb, in pieces to avoid copying it
 */
export async function packGlb(gltf, load, limit) {
  const read = async (uri) => dataUri(uri)?.bytes ?? load(uri);
  const buffers = gltf.buffers ?? [];
  const images = (gltf.images ?? []).filter((i) => i.uri);
  const [bufferData, imageData] = await Promise.all([
    Promise.all(buffers.map((b) => (b.uri ? read(b.uri) : new Uint8Array(b.byteLength)))),
    Promise.all(images.map((i) => read(i.uri))),
  ]);

  const parts = [];
  let offset = 0;
  const append = (bytes) => {
    const at = offset;
    parts.push(bytes);
    offset += bytes.length;
    const pad = pad4(offset);
    if (pad) parts.push(new Uint8Array(pad));
    offset += pad;
    if (offset > limit) throw new TooLarge(offset);
    return at;
  };

  const starts = bufferData.map((b, i) => {
    if (b.length < buffers[i].byteLength) throw new Error("a .bin file is shorter than the glTF says");
    return append(b);
  });
  gltf.bufferViews ??= [];
  for (const view of gltf.bufferViews) {
    for (const v of [view, view.extensions?.EXT_meshopt_compression, view.extensions?.KHR_meshopt_compression]) {
      if (v?.buffer === undefined) continue;
      v.byteOffset = (v.byteOffset ?? 0) + starts[v.buffer];
      v.buffer = 0;
    }
  }
  images.forEach((img, i) => {
    const ext = img.uri.split(/[?#]/)[0].split(".").pop().toLowerCase();
    img.mimeType ??= dataUri(img.uri)?.type || MIME[ext] || "image/png";
    delete img.uri;
    img.bufferView = gltf.bufferViews.length;
    gltf.bufferViews.push({ buffer: 0, byteOffset: append(imageData[i]), byteLength: imageData[i].length });
  });
  if (!gltf.bufferViews.length) delete gltf.bufferViews;
  if (offset) gltf.buffers = [{ byteLength: offset }];

  const json = new TextEncoder().encode(JSON.stringify(gltf));
  const jsonPad = new Uint8Array(pad4(json.length)).fill(0x20);
  const jsonLen = json.length + jsonPad.length;
  const size = 12 + 8 + jsonLen + (offset ? 8 + offset : 0);
  const words = (...w) => new Uint8Array(new Uint32Array(w).buffer); // GLB and Workers are both little-endian
  return {
    size,
    parts: [words(GLB_MAGIC, 2, size, jsonLen, JSON_CHUNK), json, jsonPad, ...(offset ? [words(offset, BIN_CHUNK), ...parts] : [])],
  };
}

export class TooLarge extends Error {}
