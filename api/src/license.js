// What a caller may do with a model, and the credit line to show with it.

const SITE = {
  sketchfab: "Sketchfab", polyhaven: "Poly Haven", khronos: "Khronos glTF Sample Assets", nasa: "NASA 3D Resources",
  gso: "Google Scanned Objects", gazebo: "Gazebo Fuel", opengameart: "OpenGameArt",
};
export const siteName = (source) => SITE[source] ?? source;

export function licenseInfo(rec, meta) {
  const slug = rec.license;
  const known = meta.licenses[slug] ?? { id: slug, url: null, commercial: false, modifiable: false };
  const info = {
    id: known.id,
    url: known.url,
    commercial_use: known.commercial,
    modifications: known.modifiable,
    share_alike: slug.includes("-sa"),
    credit_required: slug !== "cc0" && slug !== "free-st",
  };
  if (!known.url) info.note = `No standard license recorded. Read the terms at ${rec.url} before using this model.`;
  if (slug === "nasa") info.note = "Credit NASA as the source, and don't imply that NASA endorses the video or product.";
  if (info.share_alike) info.note = "If you change the model and share it, share it under the same license.";
  return info;
}

export function creditLine(rec, lic) {
  const by = rec.author ? ` by ${rec.author}` : "";
  return `"${rec.name}"${by}, from ${siteName(rec.source)} (${rec.url}), license: ${lic.id}`;
}

export function aiUse(rec) {
  return rec.noai
    ? { allowed: false, note: "The creator tagged this model NoAI. Sketchfab's terms bar using it as input to generative AI, which includes AI video tools." }
    : { allowed: true };
}

/** The public shape of a model, used by every endpoint and tool. */
export function describe(rec, meta) {
  const license = licenseInfo(rec, meta);
  return {
    id: rec.id,
    name: rec.name,
    source: rec.source,
    author: rec.author,
    page: rec.url,
    thumbnail: rec.thumbnail,
    license,
    credit: creditLine(rec, license),
    ai_use: aiUse(rec),
    needs_sketchfab_token: rec.source === "sketchfab",
    delivered_as: deliveredAs(rec),
    faces: rec.faces,
    bytes: rec.bytes,
    animated: rec.animated,
    category: rec.category,
    tags: rec.tags,
    likes: rec.likes,
    reviewed: rec.status === "approved",
  };
}

export function deliveredAs(rec) {
  if (rec.format === "gltf" || rec.format === "glb") return "glb";
  if (["gso", "gazebo"].includes(rec.source) || /\.zip$/i.test(rec.download)) return `zip (${rec.format})`;
  return rec.format;
}
