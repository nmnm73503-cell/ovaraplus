#!/usr/bin/env node
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const out = path.join(root, "public");
const apiBase = String(process.env.OVARA_API_BASE || "").trim().replace(/\/$/, "");
const apkDownloadUrl = String(process.env.OVARA_APK_URL || "/download/ovara-plus.apk").trim();

fs.mkdirSync(out, { recursive: true });

for (const name of ["index.html", "app.js", "styles.css"]) {
  fs.copyFileSync(path.join(root, name), path.join(out, name));
}
fs.cpSync(path.join(root, "assets"), path.join(out, "assets"), { recursive: true });

const apk = path.join(root, "android", "ovara-plus.apk");
if (fs.existsSync(apk)) {
  fs.mkdirSync(path.join(out, "download"), { recursive: true });
  fs.copyFileSync(apk, path.join(out, "download", "ovara-plus.apk"));
}

fs.writeFileSync(
  path.join(out, "config.js"),
  `window.OVARA_CONFIG = ${JSON.stringify({ apiBase, apkDownloadUrl }, null, 2)};\n`
);

console.log(
  apiBase
    ? `Prepared Vercel bundle. Web UI will call API at ${apiBase}`
    : "Prepared Vercel bundle with empty apiBase (set OVARA_API_BASE when importing the repo on Vercel)."
);