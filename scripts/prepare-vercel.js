#!/usr/bin/env node
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const out = path.join(root, "public");
const apiBase = String(process.env.OVARA_API_BASE || "").trim().replace(/\/$/, "");
const apkDownloads = {
  androidTv: String(process.env.OVARA_APK_ANDROID_TV_URL || "").trim(),
  tablet: String(process.env.OVARA_APK_TABLET_URL || "").trim(),
  phone: String(process.env.OVARA_APK_PHONE_URL || "").trim(),
};

fs.mkdirSync(out, { recursive: true });

for (const name of ["index.html", "app.js", "styles.css"]) {
  fs.copyFileSync(path.join(root, name), path.join(out, name));
}

fs.writeFileSync(
  path.join(out, "config.js"),
  `window.OVARA_CONFIG = ${JSON.stringify({ apiBase, apkDownloads }, null, 2)};\n`
);

console.log(
  apiBase
    ? `Prepared Vercel bundle. Web UI will call API at ${apiBase}`
    : "Prepared Vercel bundle with empty apiBase (set OVARA_API_BASE when importing the repo on Vercel)."
);