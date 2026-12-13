// Local dev: same machine serves UI + API. On Vercel, `scripts/prepare-vercel.js` overwrites this in `public/`.
window.OVARA_CONFIG = {
  apiBase: "",
  apkDownloads: {
    androidTv: "",
    tablet: "",
    phone: "",
  },
};