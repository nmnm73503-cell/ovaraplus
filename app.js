const state = {
  bootstrap: null,
  view: "live",
  country: "All countries",
  searchByView: { live: "", movies: "", series: "", radio: "" },
  authMode: "login",
  activeContent: null,
  editingContent: null,
  category: "",
  visibleItems: [],
  visibleCount: 0,
  catalogTotal: 0,
  catalogPageSlots: 0,
  catalogLoading: false,
  catalogLoadEstimateMs: 5000,
  catalogRenderGeneration: 0,
  catalogAppendGeneration: 0,
  catalogAppendInFlight: false,
  catalogPage: 0,
  shelfShift: 1,
  expandedGenre: "",
  facets: { countries: [], categories: [] },
  facetsByView: {},
  recommendations: [],
  recommendationRenderGeneration: 0,
  countryUserPicked: false,
  localCountry: "",
  expiryNotified: false,
};

const RAIL_LABELS = { btcpay: "Bitcoin", paygate: "Card", nowpayments: "Card" };

const SEARCH_PLACEHOLDERS = {
  live: "Search live TV channels…",
  radio: "Search radio stations…",
  movies: "Search movies…",
  series: "Search TV series…",
};

const MOVIE_GENRE_FILTERS = [
  "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary", "Drama", "Family",
  "Fantasy", "History", "Horror", "Music", "Mystery", "Romance", "Sci-Fi", "Thriller", "War", "Western",
];
const SERIES_GENRE_FILTERS = [
  "Action", "Adventure", "Animation", "Anime", "Children", "Comedy", "Crime", "Documentary",
  "Drama", "Family", "Fantasy", "Food", "History", "Horror", "Legal", "Medical", "Music",
  "Mystery", "Nature", "Romance", "Science-Fiction", "Sports", "Supernatural", "Thriller", "Travel",
  "War", "Western",
];

const CATALOG_PAGE_SIZE = 30;
let activePlaybackCleanup = null;
let vodSeekCleanup = null;
let favorites = new Set();

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
let logoMorphInstance = 0;

function cloneLogoMorph(className) {
  const source = $("#logo-morph-template")?.content.querySelector("svg");
  if (!source) return null;
  const svg = source.cloneNode(true);
  svg.setAttribute("class", className);
  const nodes = [svg, ...svg.querySelectorAll("*")];
  const ids = new Map();
  nodes.forEach((node) => {
    if (!node.id) return;
    const nextId = `${node.id}-${++logoMorphInstance}`;
    ids.set(node.id, nextId);
    node.id = nextId;
  });
  nodes.forEach((node) => [...node.attributes].forEach((attribute) => {
    const reference = attribute.value.replace(/url\(#([^)]+)\)/g, (match, id) => `url(#${ids.get(id) || id})`);
    node.setAttribute(attribute.name, reference);
  }));
  return svg;
}

function createLoadingIndicator(label, compact = false) {
  const indicator = document.createElement("div");
  indicator.className = `catalog-loading-indicator${compact ? " compact" : ""}`;
  indicator.setAttribute("role", "status");
  indicator.setAttribute("aria-label", `${label}: estimated progress`);
  const logo = cloneLogoMorph("loading-morph");
  if (logo) indicator.append(logo);

  const track = document.createElement("span");
  track.className = "loading-progress-track";
  track.setAttribute("aria-hidden", "true");
  const fill = document.createElement("span");
  fill.className = "loading-progress-value";
  track.append(fill);
  const progress = document.createElement("span");
  progress.className = "loading-progress-label";
  progress.setAttribute("role", "progressbar");
  progress.setAttribute("aria-label", "Estimated load progress");
  progress.setAttribute("aria-valuemin", "0");
  progress.setAttribute("aria-valuemax", "100");
  progress.setAttribute("aria-valuenow", "0");
  progress.textContent = "Estimated 0%";
  indicator.append(track, progress);

  const started = performance.now();
  const expectedMs = Math.max(1000, Math.min(30000, state.catalogLoadEstimateMs || 5000));
  const update = () => {
    if (!indicator.isConnected) return;
    const elapsed = performance.now() - started;
    const percent = Math.min(99, Math.floor(100 * (1 - Math.exp(-3 * elapsed / expectedMs))));
    fill.style.width = `${percent}%`;
    progress.setAttribute("aria-valuenow", String(percent));
    progress.setAttribute("aria-valuetext", `Estimated ${percent}% complete`);
    progress.textContent = `Estimated ${percent}%`;
    requestAnimationFrame(update);
  };
  requestAnimationFrame(update);
  return indicator;
}

const API_BASE = String(window.OVARA_CONFIG?.apiBase || "").replace(/\/$/, "");
const APK_DOWNLOAD_URL = String(window.OVARA_CONFIG?.apkDownloadUrl || "").trim();
let appStarted = false;

function agentDebugLog() {}

function displayContentGenre(item) {
  const genres = item?.content_type === "series" ? SERIES_GENRE_FILTERS : MOVIE_GENRE_FILTERS;
  const category = String(item?.category || "").trim();
  return genres.find((genre) => category.toLowerCase().split(/[,|/·]+/).some((part) => part.trim() === genre.toLowerCase())) || "";
}

function apiUrl(path) {
  if (!path.startsWith("/")) return path;
  return API_BASE ? `${API_BASE}${path}` : path;
}

function normalizePlaybackServers(servers) {
  const keys = ["url", "proxyUrl", "dashUrl", "directUrl", "streamUrl", "transcodeUrl", "playlistUrl"];
  return (servers || []).map((server, index) => {
    const copy = { ...server, name: `Server ${index + 1}` };
    keys.forEach((key) => {
      if (typeof copy[key] === "string" && copy[key].startsWith("/api/")) copy[key] = apiUrl(copy[key]);
    });
    return copy;
  });
}

function radioTagFromItem(item) {
  const cat = String(item?.category || "");
  if (cat.startsWith("Radio ·")) return cat.slice(7).trim() || "Music";
  if (cat.startsWith("Radio")) return "Music";
  return cat || "Station";
}

function updateRadioStage(item, playing = false) {
  const stage = $("#radio-stage");
  if (!stage) return;
  const title = $("#radio-stage-title");
  const meta = $("#radio-stage-meta");
  const eq = $("#radio-equalizer");
  if (!item) {
    title.textContent = "Pick a station";
    meta.textContent = "Browse internet radio from public directories";
    eq?.classList.remove("is-playing");
    return;
  }
  title.textContent = displayTitle(item.title);
  meta.textContent = `${item.country || "World"} · ${radioTagFromItem(item)}`;
  eq?.classList.toggle("is-playing", playing);
}

function updateRadioMiniPlayer() {
  const mini = $("#radio-mini-player");
  const item = isRadioItem(state.activeContent) ? state.activeContent : null;
  const video = $("#player-video");
  if (!mini) return;
  const playerModal = $("#player-modal");
  mini.classList.toggle("hidden", !item || !playerModal?.classList.contains("hidden"));
  if (!item) return;
  $("#radio-mini-title").textContent = displayTitle(item.title);
  $("#radio-mini-meta").textContent = `${item.country || "World"} · ${radioTagFromItem(item)}`;
  const toggle = $("#radio-mini-toggle");
  const isPlaying = Boolean(video && !video.paused);
  toggle.textContent = isPlaying ? "Ⅱ" : "▶";
  toggle.setAttribute("aria-label", isPlaying ? "Pause radio" : "Play radio");
  toggle.title = isPlaying ? "Pause" : "Play";
  const volume = $("#radio-mini-volume");
  if (volume && video && document.activeElement !== volume) {
    volume.value = String(video.muted ? 0 : video.volume);
  }
}

function stopRadioPlayback() {
  if (!isRadioItem(state.activeContent)) return;
  const modal = $("#player-modal");
  stopActivePlayback();
  modal?.classList.add("hidden");
  undockPlayer();
  $("#title-stage")?.classList.add("hidden");
  state.activeContent = null;
  updateRadioStage(null, false);
  updateRadioMiniPlayer();
  if ($$(".modal-backdrop:not(.hidden)").length === 0) document.body.style.overflow = "";
}

function renderRadioCard(item) {
  const poster = item.poster_url ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`) : "";
  const titleText = displayTitle(item.title);
  const tag = radioTagFromItem(item);
  const art = poster
    ? `<img src="${escapeHTML(poster)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`
    : `<span class="radio-placeholder-mark" aria-hidden="true">◎</span>`;
  return `<article class="radio-card" data-content-type="live">
    <button class="radio-card-main" type="button" data-content-open="${escapeHTML(item.id)}" aria-label="Play ${escapeHTML(titleText)}">
      <div class="radio-card-art">${art}<span class="radio-card-waves" aria-hidden="true"></span></div>
      <div class="radio-card-body">
        <span class="radio-card-tag">${escapeHTML(tag)}</span>
        <strong class="radio-card-title">${escapeHTML(titleText)}</strong>
        <span class="radio-card-country">${escapeHTML(item.country || "World")}</span>
      </div>
      <span class="radio-card-play" aria-hidden="true">▶</span>
    </button>
    <button type="button" class="card-favorite ${favorites.has(item.id) ? "active" : ""}" data-favorite-id="${escapeHTML(item.id)}" aria-label="${favorites.has(item.id) ? "Remove from" : "Add to"} My List">${favorites.has(item.id) ? "♥" : "♡"}</button>
  </article>`;
}

function mediaPathExtension(url) {
  try {
    const path = new URL(url, window.location.origin).pathname.toLowerCase();
    const match = path.match(/\.([a-z0-9]{2,5})$/);
    return match ? match[1] : "";
  } catch {
    return "";
  }
}

function isDirectMediaUrl(url) {
  if (typeof url !== "string" || !/^https?:\/\//i.test(url)) return false;
  const ext = mediaPathExtension(url);
  if (["mp4", "m4v", "mov", "webm", "mkv", "ogv", "ts", "mp3", "aac", "oga", "ogg", "opus", "wav", "flac"].includes(ext)) return true;
  if (["m3u8", "m3u", "mpd"].includes(ext)) return true;
  const lower = url.toLowerCase();
  return lower.includes("/playlist") || lower.includes("/manifest") || lower.endsWith("/manifest");
}

function serverNeedsResolution(server) {
  if (!server || typeof server !== "object") return false;
  if (server.provider && server.ref) return true;
  if (server.proxyUrl || server.directUrl || server.dashUrl || server.streamUrl) return false;
  if (server.source_url) return true;
  if (isDirectMediaUrl(server.url) || isDirectMediaUrl(server.stream_url)) return true;
  // Placeholder/empty server rows still need /api/.../play resolution.
  return !server.url && !server.stream_url;
}

function itemHasPlayableServers(item) {
  return (item?.servers || []).some(
    (server) => server?.directUrl || server?.streamUrl || server?.proxyUrl || server?.dashUrl || server?.transcodeUrl || server?.url,
  );
}

function bindEpisodeControls(seasonSelect, episodeSelect, loadButton, episodes, item) {
  if (!seasonSelect || !episodeSelect) return;
  const seasons = [...new Set(episodes.map((ep) => ep.season))].sort((a, b) => a - b);
  seasonSelect.innerHTML = seasons.map((season) => `<option value="${season}">Season ${season}</option>`).join("");
  const paintEpisodes = () => {
    const season = Number(seasonSelect.value) || 1;
    const eps = episodes.filter((ep) => ep.season === season);
    episodeSelect.innerHTML = eps.map(
      (ep) => `<option value="${ep.episode}">${ep.episode}. ${escapeHTML(ep.title)}</option>`,
    ).join("");
  };
  paintEpisodes();
  seasonSelect.onchange = paintEpisodes;
  if (loadButton) loadButton.onclick = () => {
    void reloadSeriesPlayback(item, Number(seasonSelect.value) || 1, Number(episodeSelect.value) || 1);
  };
}

function bindTitleEpisodePicker(episodes, item) {
  const seasonSelect = $("#title-season-select");
  const buttonHost = $("#title-episode-buttons");
  if (!seasonSelect || !buttonHost) return;
  const seasons = [...new Set(episodes.map((ep) => ep.season))].sort((a, b) => a - b);
  seasonSelect.innerHTML = seasons.map((season) => `<option value="${season}">Season ${season}</option>`).join("");
  const paintEpisodes = () => {
    const season = Number(seasonSelect.value) || seasons[0] || 1;
    const eps = episodes.filter((ep) => ep.season === season);
    buttonHost.innerHTML = eps.length
      ? eps.map((ep) => `<button type="button" class="episode-button" data-episode="${ep.episode}" title="${escapeHTML(ep.title)}" aria-label="Episode ${ep.episode}: ${escapeHTML(ep.title)}">${ep.episode}</button>`).join("")
      : '<p class="episode-buttons-note">No episodes listed for this season.</p>';
  };
  paintEpisodes();
  seasonSelect.onchange = paintEpisodes;
  buttonHost.onclick = (event) => {
    const button = event.target.closest("[data-episode]");
    if (!button) return;
    const season = Number(seasonSelect.value) || 1;
    const episode = Number(button.dataset.episode) || 1;
    buttonHost.querySelectorAll(".episode-button").forEach((el) => el.classList.toggle("is-active", el === button));
    void startTitlePlayback(item, season, episode);
  };
}

function markActiveEpisode(season, episode) {
  const seasonSelect = $("#title-season-select");
  if (seasonSelect && String(seasonSelect.value) !== String(season)) seasonSelect.value = String(season);
  $("#title-episode-buttons")?.querySelectorAll(".episode-button").forEach((el) => {
    el.classList.toggle("is-active", Number(el.dataset.episode) === Number(episode));
  });
}

async function loadSeriesEpisodePicker(item) {
  const row = $("#player-episode-row");
  const titleRow = $("#title-episode-row");
  const seasonSelect = $("#player-season-select");
  const episodeSelect = $("#player-episode-select");
  const loadButton = $("#player-episode-load");
  if (!row || !seasonSelect || !episodeSelect) return null;
  if (item.content_type !== "series") {
    row.classList.add("hidden");
    titleRow?.classList.add("hidden");
    return { season: 1, episode: 1 };
  }
  row.classList.remove("hidden");
  titleRow?.classList.remove("hidden");
  let episodes = [];
  try {
    const data = await request(`/api/content/${encodeURIComponent(item.id)}/episodes`);
    if (data.episodes?.length) episodes = data.episodes;
    else showToast("No episode guide is available for this series yet.");
  } catch (error) {
    showToast(`Could not load the episode guide: ${error.message}`);
  }
  bindEpisodeControls(seasonSelect, episodeSelect, loadButton, episodes, item);
  bindTitleEpisodePicker(episodes, item);
  if (!episodes.length) {
    row.classList.add("hidden");
    titleRow?.classList.add("hidden");
    return null;
  }
  return { season: episodes[0].season, episode: episodes[0].episode };
}

async function reloadSeriesPlayback(item, season, episode) {
  try {
    const resolved = await request(
      `/api/content/${encodeURIComponent(item.id)}/play?se=${season}&ep=${episode}`,
    );
    if (!resolved.servers?.length) {
      showToast("No playable server for this episode.");
      return;
    }
    item.servers = normalizePlaybackServers(resolved.servers);
    item.playSeason = season;
    item.playEpisode = episode;
    markActiveEpisode(season, episode);
    const select = $("#player-server-select");
    select.innerHTML = item.servers.map((server, index) => `<option value="${index}">${escapeHTML(server.name)}</option>`).join("");
    renderPlayer(item, 0);
  } catch (error) {
    showToast(error.message);
  }
}

function formatPlayerClock(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "--:--";
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function playerTimeline(video) {
  const duration = Number(video?.duration);
  const currentTime = Number.isFinite(video?.currentTime) ? Math.max(0, video.currentTime) : 0;
  if (video?.dataset?.timelineMode === "incremental") {
    return { start: 0, duration: 0, current: currentTime };
  }
  if (Number.isFinite(duration) && duration > 0) {
    return { start: 0, duration, current: Math.min(currentTime, duration) };
  }
  try {
    if (video?.seekable?.length) {
      const start = video.seekable.start(0);
      const end = video.seekable.end(video.seekable.length - 1);
      if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
        const span = end - start;
        return {
          start,
          duration: span,
          current: Math.max(0, Math.min(currentTime - start, span)),
        };
      }
    }
  } catch {
    return { start: 0, duration: 0, current: currentTime };
  }
  return { start: 0, duration: 0, current: currentTime };
}

function syncPlayerChrome(item) {
  const radio = isRadioItem(item);
  const isLive = item?.content_type === "live" || radio;
  const modal = $("#player-modal");
  const playerModal = modal?.querySelector(".player-modal");
  playerModal?.classList.toggle("vod-player", !isLive);
  playerModal?.classList.toggle("radio-player", radio);
  const badge = $("#player-mode-badge");
  if (badge) {
    if (radio) badge.innerHTML = "<i></i> RADIO";
    else badge.innerHTML = isLive ? "<i></i> LIVE" : item?.content_type === "series" ? "SERIES" : "MOVIE";
    badge.classList.toggle("live-badge", isLive);
    badge.classList.toggle("vod-badge", !isLive);
    badge.classList.toggle("radio-badge", radio);
  }
  $("#player-go-live")?.classList.toggle("hidden", !isLive || radio);
  $("#player-seek-row")?.classList.toggle("hidden", isLive);
  $("#player-skip-back")?.classList.toggle("hidden", isLive);
  $("#player-skip-fwd")?.classList.toggle("hidden", isLive);
  $("#player-seek-zones")?.classList.toggle("hidden", isLive);
  $("#player-fit-select")?.classList.toggle("hidden", isLive);
  $("#player-episode-row")?.classList.toggle("hidden", item?.content_type !== "series");
  const art = $("#radio-player-art");
  const video = $("#player-video");
  art?.classList.toggle("hidden", !radio);
  if (radio) {
    const img = $("#radio-player-poster");
    const poster = item?.poster_url ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`) : "";
    if (img) {
      if (poster) {
        img.src = poster;
        img.classList.remove("hidden");
      } else {
        img.removeAttribute("src");
        img.classList.add("hidden");
      }
    }
    art?.querySelector(".radio-equalizer")?.classList.add("is-playing");
    video?.classList.add("radio-audio-only");
  } else {
    art?.querySelector(".radio-equalizer")?.classList.remove("is-playing");
    video?.classList.remove("radio-audio-only");
  }
}

try {
  const savedFavorites = JSON.parse(localStorage.getItem("ovara-favorites") || "[]");
  if (Array.isArray(savedFavorites)) favorites = new Set(savedFavorites.filter((id) => typeof id === "string"));
} catch {
  favorites = new Set();
}

const HISTORY_KEY = "ovara-history";
const HISTORY_LIMIT = 60;
let watchHistory = [];

function loadWatchHistory() {
  try {
    const saved = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    watchHistory = Array.isArray(saved)
      ? saved.filter((entry) => entry && typeof entry.id === "string").slice(0, HISTORY_LIMIT)
      : [];
  } catch {
    watchHistory = [];
  }
}

function saveWatchHistory() {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(watchHistory.slice(0, HISTORY_LIMIT)));
  } catch {
    /* storage full or blocked — history is a nicety, never fatal */
  }
}

function recordWatch(item, season = 1, episode = 1, progress = 0) {
  if (!item?.id) return;
  const existing = watchHistory.find((row) => row.id === item.id);
  const entry = {
    id: item.id,
    title: item.title || "",
    poster_url: item.poster_url || "",
    content_type: item.content_type || "movie",
    season: item.content_type === "series" ? Number(season) || 1 : 0,
    episode: item.content_type === "series" ? Number(episode) || 1 : 0,
    at: Date.now(),
    progress: Math.max(Number(progress) || 0, existing?.progress || 0),
  };
  watchHistory = [entry, ...watchHistory.filter((row) => row.id !== entry.id)].slice(0, HISTORY_LIMIT);
  saveWatchHistory();
}

function updateWatchProgress(id, progress) {
  const entry = watchHistory.find((row) => row.id === id);
  if (!entry || !(Number(progress) > 0)) return;
  entry.progress = Math.max(entry.progress || 0, Number(progress));
  entry.at = Date.now();
  saveWatchHistory();
}

function historyEntryFor(id) {
  return watchHistory.find((entry) => entry.id === id) || null;
}

loadWatchHistory();

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

async function request(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    credentials: API_BASE ? "include" : "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}

function showToast(message, tone = "info") {
  const toast = $("#toast");
  toast.textContent = message;
  toast.dataset.tone = tone;
  toast.classList.add("visible");
  clearTimeout(showToast.timeout);
  showToast.timeout = setTimeout(() => toast.classList.remove("visible"), 3200);
}

function showModal(id) {
  const modal = $("#" + id);
  modal.classList.remove("hidden");
  if (id === "player-modal") updateRadioMiniPlayer();
  const docked = id === "player-modal" && modal.classList.contains("vod-docked");
  document.body.style.overflow = docked ? "" : "hidden";
  const firstInput = $("#" + id + " input");
  if (firstInput) setTimeout(() => firstInput.focus(), 30);
}

function dockPlayerForTitle() {
  const host = $("#title-stage-player");
  const modal = $("#player-modal");
  if (!host || !modal) return;
  if (modal.parentElement !== host) host.appendChild(modal);
  modal.classList.add("vod-docked");
}

function undockPlayer() {
  const modal = $("#player-modal");
  if (!modal) return;
  $("#collection")?.classList.remove("title-page-open");
  modal.classList.remove("vod-docked");
  if (modal.parentElement?.id === "title-stage-player") document.body.appendChild(modal);
}

function closeModal(backdrop) {
  if (!backdrop) return;
  if (backdrop.id === "auth-modal" && backdrop.classList.contains("auth-required")) return;
  if (backdrop.id === "player-modal") {
    if (!isRadioItem(state.activeContent)) {
      stopActivePlayback();
      // A docked player belongs to the title page, so closing it keeps the page open.
      if (backdrop.classList.contains("vod-docked")) {
        backdrop.classList.add("hidden");
        updateRadioMiniPlayer();
        return;
      }
      undockPlayer();
      $("#title-stage")?.classList.add("hidden");
      $("#collection")?.classList.remove("title-page-open");
      state.activeContent = null;
      if (window.history.state?.ovara?.titleId) {
        window.history.back();
        return;
      }
    }
  }
  backdrop.classList.add("hidden");
  if (backdrop.id === "player-modal") updateRadioMiniPlayer();
  if ($$(".modal-backdrop:not(.hidden)").length === 0) document.body.style.overflow = "";
}

async function loadBootstrap() {
  state.bootstrap = await request("/api/bootstrap");
  state.localCountry = state.bootstrap?.local_country || "";
  const supportLink = document.getElementById("support-link");
  if (supportLink && state.bootstrap?.support_email) {
    supportLink.href = `mailto:${state.bootstrap.support_email}`;
    supportLink.textContent = state.bootstrap.support_email;
  }
  try {
    state.countryUserPicked = sessionStorage.getItem("ovara-country-picked") === "1";
  } catch {
    state.countryUserPicked = false;
  }
  applyLocalCountryDefault();
  agentDebugLog("app.js:loadBootstrap", "bootstrap loaded", {
    catalog_mode: state.bootstrap?.catalog_mode,
    content_counts: state.bootstrap?.content_counts,
    local_country: state.localCountry,
    paginated: usesPaginatedCatalog(),
  }, "E");
  renderAccountState();
  renderSubscriptionStatus();
  renderNavigationCounts();
  void renderCatalog().catch((error) => showToast(error.message));
  const counts = contentCounts();
  if (!counts.movie && !counts.series) {
    // A harvest may still be filling an empty catalog; poll so the grid appears.
    void loadVodCatalogStatus();
  }
  renderPlans();
  const isAdmin = state.bootstrap.user?.role === "admin";
  $$(".admin-only").forEach((item) => item.classList.toggle("hidden", !isAdmin));
  return state.bootstrap;
}

function renderAccountState() {
  const user = state.bootstrap?.user;
  const deviceAccount = String(user?.email || "").endsWith("@ovara.device");
  $("#account-label").textContent = user
    ? (user.role === "admin" ? "Studio admin" : deviceAccount ? "My account" : user.email)
    : "Sign in";
  $("#logout-button").classList.toggle("hidden", !user);
  $("#open-auth").textContent = user ? (deviceAccount ? "Manage account" : user.email) : "Sign in";
}

function renderSubscriptionStatus() {
  const banner = $("#expiry-banner");
  const subscription = state.bootstrap?.subscription;
  const expiry = Date.parse(subscription?.expires_at || "");
  if (!banner || !state.bootstrap?.user || !Number.isFinite(expiry)) {
    banner?.classList.add("hidden");
    return;
  }
  const seconds = Math.max(0, Math.ceil((expiry - Date.now()) / 1000));
  const expired = seconds === 0 || subscription.expired;
  banner.classList.remove("hidden");
  if (expired) {
    banner.innerHTML = 'Your subscription has expired. Renew to continue watching. <button type="button" class="text-button" data-renew-subscription>View plans</button>';
    if (state.bootstrap.has_access) state.bootstrap.has_access = false;
    if (!state.expiryNotified) {
      state.expiryNotified = true;
      showToast("Your subscription has expired. Choose a plan to renew access.");
    }
    return;
  }
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remaining = days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`;
  banner.textContent = `Subscription active · ${remaining} remaining`;
  state.expiryNotified = false;
}

function titleLooksLikeFmRadio(title) {
  const t = String(title || "").trim().toLowerCase();
  if (!t) return false;
  if (/\b\d{2,3}\.\d\s*(?:fm|am)\b/.test(t)) return true;
  if (/^\d{2,4}\s*(?:fm|am)$/.test(t)) return true;
  if (/\b\d{2,3}\s*(?:fm|am)\b/.test(t)) return true;
  return false;
}

function isRadioItem(item) {
  if (!item || item.content_type !== "live") return false;
  if (String(item.id || "").startsWith("radio-")) return true;
  if (String(item.category || "").toLowerCase().includes("radio")) return true;
  if (titleLooksLikeFmRadio(item.title)) return true;
  const cat = String(item.category || "");
  return cat === "Radio" || cat.startsWith("Radio ·") || cat.startsWith("Radio/");
}

function isLiveTvItem(item) {
  return item?.content_type === "live" && !isRadioItem(item);
}

function viewSearchRaw() {
  return String(state.searchByView[state.view] || "");
}

function viewSearchText() {
  return viewSearchRaw().trim();
}

function searchTokens() {
  return viewSearchText().toLowerCase().split(/\s+/).filter(Boolean);
}

function setViewSearchText(value) {
  state.searchByView[state.view] = value;
  agentDebugLog("app.js:setViewSearchText", "search state", {
    view: state.view,
    raw: value,
    rawLen: value.length,
    hasInteriorSpace: /\s/.test(value),
    trimmed: String(value).trim(),
  }, "A");
  syncCatalogSearchUi();
}

function syncCatalogSearchUi(forceValueSync = false) {
  const input = $("#catalog-search-input");
  if (!input) return;
  const text = viewSearchRaw();
  const focused = document.activeElement === input;
  if (forceValueSync || !focused) {
    input.value = text;
  }
  // #region agent log
  if (input.value !== text) {
    agentDebugLog("app.js:syncCatalogSearchUi", "input state mismatch", {
      view: state.view,
      focused,
      forceValueSync,
      stateRaw: text,
      inputValue: input.value,
      inputLen: input.value.length,
      stateLen: text.length,
    }, "U1");
  }
  // #endregion
  input.placeholder = SEARCH_PLACEHOLDERS[state.view] || "Search…";
  $("#catalog-search-clear")?.classList.toggle("hidden", !text.trim());
}

function localFirstHint() {
  if (!state.localCountry || state.country !== "All countries") return "";
  if (state.view !== "live" && state.view !== "radio") return "";
  return ` ${state.localCountry} channels are listed first for your region. Use country filters to narrow or browse all.`;
}

function contentCounts() {
  const content = state.bootstrap?.content || [];
  const counts = state.bootstrap?.content_counts || {};
  const paginated = state.bootstrap?.catalog_mode === "paginated";
  return {
    live: counts.live ?? content.filter((item) => item.enabled !== 0 && isLiveTvItem(item)).length,
    radio: counts.radio ?? (paginated ? 0 : content.filter((item) => item.enabled !== 0 && isRadioItem(item)).length),
    movie: counts.movie ?? content.filter((item) => item.content_type === "movie" && item.enabled !== 0).length,
    series: counts.series ?? content.filter((item) => item.content_type === "series" && item.enabled !== 0).length,
  };
}

function usesPaginatedCatalog() {
  const counts = contentCounts();
  return state.bootstrap?.catalog_mode === "paginated"
    || (counts.movie + counts.series) > 500;
}

function catalogViewParam(view = state.view) {
  if (view === "movies") return "movie";
  if (view === "series") return "series";
  if (view === "radio") return "radio";
  return "live";
}

function displayCountryName(value) {
  const raw = String(value || "").trim();
  if (!raw || raw === "Unassigned") return "Unassigned";
  if (/^[A-Za-z]{2}$/.test(raw)) {
    try {
      const full = new Intl.DisplayNames(["en"], { type: "region" }).of(raw.toUpperCase());
      if (full) return full;
    } catch {
      /* ignore */
    }
  }
  return raw;
}

function countryLabelMatches(itemCountry, selected) {
  if (selected === "All countries") return true;
  const itemLabel = displayCountryName(itemCountry || "Unassigned");
  if (selected === "Unassigned") return !String(itemCountry || "").trim()
    || String(itemCountry).trim().toLowerCase() === "unassigned";
  return itemLabel === selected || String(itemCountry || "") === selected;
}

function movieGenreMatches(item, genre) {
  if (!genre) return true;
  const tags = Array.isArray(item.genres) ? item.genres : [];
  return tags.some((tag) => String(tag).toLowerCase() === genre.toLowerCase())
    || String(item.category || "").toLowerCase().split(/[,|/·]+/).some((tag) => tag.trim() === genre.toLowerCase());
}

function applyLocalCountryDefault() {
  if (state.countryUserPicked) return;
  if (state.view !== "live" && state.view !== "radio") return;
  if (state.country && state.country !== "All countries") return;
  state.country = "All countries";
}

function catalogQueryParams(offset, limit) {
  const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  params.set("view", catalogViewParam());
  const q = viewSearchText();
  if (q) params.set("q", q);
  // Search ignores the browse filters so a genre or country never hides a match.
  if (!q && state.country && state.country !== "All countries" && (state.view === "live" || state.view === "radio")) {
    params.set("country", state.country);
  } else if (!q && (state.view === "live" || state.view === "radio") && state.localCountry) {
    params.set("prefer_country", state.localCountry);
  }
  if (!q && state.category && (state.view === "movies" || state.view === "series")) {
    params.set("category", state.category);
  }
  if (!q && (state.view === "movies" || state.view === "series")) {
    params.set("sort", "verified");
  }
  return params;
}

async function fetchCatalogPage(offset = 0, limit = CATALOG_PAGE_SIZE) {
  return request(`/api/catalog?${catalogQueryParams(offset, limit)}`);
}

async function loadMoreCatalogFromServer(renderId) {
  if (state.catalogLoading) return false;
  const renderView = state.view;
  state.catalogLoading = true;
  try {
    const data = await request(`/api/catalog?${catalogQueryParams(state.visibleItems.length, CATALOG_PAGE_SIZE)}`);
    if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return false;
    state.visibleItems.push(...(data.items || []));
    state.catalogTotal = data.total ?? state.catalogTotal;
    return true;
  } finally {
    if (renderId === state.catalogRenderGeneration) state.catalogLoading = false;
  }
}

function renderNavigationCounts() {
  const counts = contentCounts();
  $("#live-count").textContent = counts.live;
  $("#radio-count").textContent = counts.radio;
  $("#movie-count").textContent = counts.movie;
  $("#series-count").textContent = counts.series;
}

async function loadFacets(view = state.view) {
  if (!["live", "movies", "series", "radio"].includes(view)) return { countries: [], categories: [] };
  try {
    const data = await request(`/api/catalog/facets?view=${catalogViewParam(view)}`);
    return {
      countries: data.countries || [],
      categories: data.categories || [],
    };
  } catch {
    return { countries: [], categories: [] };
  }
}

async function renderFilters(renderId = state.catalogRenderGeneration, renderView = state.view) {
  const useCountries = renderView === "live" || renderView === "radio";
  if (usesPaginatedCatalog() && useCountries) {
    if (!state.facetsByView) state.facetsByView = {};
    if (state.facetsByView[renderView]) {
      state.facets = state.facetsByView[renderView];
    } else {
      state.facets = await loadFacets(renderView);
      if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
      state.facetsByView[renderView] = state.facets;
    }
  }
  if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
  let countries = [];
  if (useCountries) {
    if (usesPaginatedCatalog()) {
      countries = state.facets.countries;
    } else {
      const liveItems = (state.bootstrap?.content || []).filter((item) =>
        state.view === "radio" ? isRadioItem(item) : isLiveTvItem(item));
      countries = [...new Set(liveItems.map((item) => displayCountryName(item.country || "Unassigned")))]
        .sort((a, b) => a.localeCompare(b));
    }
  }
  const filters = ["All countries", ...countries];
  if (!filters.includes(state.country)) state.country = "All countries";
  // Movies/series browse is rows-only: the genre bar is gone, genre rows carry the filters.
  $("#country-browser").classList.toggle("hidden", !useCountries);
  $("#country-browser > span").textContent = "COUNTRY";
  if (useCountries && countries.length) {
    const shortCodes = countries.filter((c) => /^[A-Za-z]{2}$/.test(String(c)));
    agentDebugLog("app.js:renderFilters", "country facets", {
      view: state.view,
      sample: countries.slice(0, 8),
      shortCodeCount: shortCodes.length,
      shortCodeSample: shortCodes.slice(0, 6),
    }, "D");
  }
  $("#filters").innerHTML = useCountries
    ? filters.map((filter) => {
      const active = state.country === filter;
      return `<button class="filter-button ${active ? "active" : ""}" data-country="${escapeHTML(filter)}">${escapeHTML(displayCountryName(filter))}</button>`;
    }).join("")
    : "";
  $$("[data-country]").forEach((button) => button.addEventListener("click", () => {
    state.countryUserPicked = true;
    state.country = button.dataset.country;
    try { sessionStorage.setItem("ovara-country-picked", "1"); } catch { /* ignore */ }
    void renderCatalog();
  }));
}

function applyCatalogHeaderUi(searching) {
  const [eyebrow, title, description, countLabel] = catalogTitles(searching);
  $("#catalog-eyebrow").textContent = eyebrow;
  $("#catalog-title").textContent = title;
  $("#catalog-description").textContent = description + localFirstHint();
  $("#catalog-count-label").textContent = countLabel;
  const showFilters = ["live", "radio"].includes(state.view);
  $("#country-browser").classList.toggle("hidden", !showFilters);
  $("#genre-back")?.classList.toggle("hidden", !state.expandedGenre);
  $("#collection")?.classList.toggle("radio-view", state.view === "radio");
  $("#radio-stage")?.classList.toggle("hidden", state.view !== "radio");
  return countLabel;
}

function usesPagedBrowse() {
  // Infinite scroll everywhere: page-skip buttons removed, sentinel loads 30 at a time.
  return false;
}

function catalogTitles(searching) {
  const map = {
    live: ["LIVE TELEVISION", "Live TV", "Television channels only — radio has its own tab.", "channels"],
    radio: ["LIVE AUDIO", "Radio", "Internet radio from public directories — tap a station to listen.", "stations"],
    movies: ["MOVIES", "Movies", "Explore IMDb-identified movies by genre and browse the full library.", "movies"],
    series: ["SERIES", "Series", "Explore IMDb-identified series by genre and browse the full library.", "series"],
  };
  if (searching) {
    const labels = {
      live: "live TV channels",
      radio: "radio stations",
      movies: "movies",
      series: "TV series",
    };
    return ["SEARCH", `Search ${labels[state.view] || "catalog"}`, "Matches in this section only.", "results"];
  }
  return map[state.view] || map.live;
}

async function loadRecommendations(force = false) {
  const block = $("#recommendations-section");
  const rowsHost = $("#browse-rows");
  const hero = $("#browse-hero");
  if (!block || !rowsHost) return;
  const requestId = ++state.recommendationRenderGeneration;
  const shelf = state.view === "series" ? "series" : state.view === "movies" ? "movies" : "";
  if (!shelf || viewSearchText() || state.expandedGenre) {
    block.classList.add("hidden");
    return;
  }
  const shift = Math.max(1, Math.min(500, state.shelfShift || 1));
  const cacheKey = `${shelf}:${shift}:${state.category}`;
  block.classList.remove("hidden");
  hero?.classList.add("hidden");
  if (hero) hero.innerHTML = "";
  if (!force && state.recommendationShelf === cacheKey) return;
  state.recommendationShelf = "";
  rowsHost.replaceChildren(createLoadingIndicator("Loading titles and genres"));
  try {
    const params = new URLSearchParams({ limit: "18", page: String(shift) });
    if (state.category) params.set("genre", state.category);
    const data = await request(`/api/recommendations/${shelf}?${params}`);
    if (requestId !== state.recommendationRenderGeneration
      || state.view !== shelf
      || viewSearchText()
      || state.expandedGenre
      || `${shelf}:${shift}:${state.category}` !== cacheKey) return;
    state.recommendationShelf = cacheKey;
    paintBrowseShelves(data.rows || [], data.note || "");
  } catch (error) {
    if (requestId === state.recommendationRenderGeneration) {
      rowsHost.innerHTML = `<p class="recommendations-empty">${escapeHTML(error.message)}</p>`;
    }
  }
}

function paintBrowseShelves(rows, note = "") {
  const rowsHost = $("#browse-rows");
  const hero = $("#browse-hero");
  hero?.classList.add("hidden");
  if (hero) hero.innerHTML = "";
  const usable = (rows || []).filter((row) => row.items?.length || row.note);
  if (!usable.length) {
    rowsHost.innerHTML = '<p class="recommendations-empty">Nothing in this range yet. Use the library pages below.</p>';
    return;
  }
  rowsHost.innerHTML = `${note ? `<p class="browse-source-note">${escapeHTML(note)}</p>` : ""}${usable.map((row) => `
    <section class="browse-row" id="shelf-${escapeHTML(row.id)}" data-row-id="${escapeHTML(row.id)}">
      <div class="browse-row-head">
        <div><h2>${escapeHTML(row.title)}</h2><p class="browse-row-note">${escapeHTML([row.year, row.sort].filter(Boolean).join(" · "))}</p></div>
        ${row.items?.length ? `<button type="button" class="row-more" data-row-more="${escapeHTML(row.id)}" aria-label="More ${escapeHTML(row.title)}">›</button>` : ""}
      </div>
      ${row.items?.length ? `<div class="browse-rail-wrap">
        <button type="button" class="rail-arrow rail-arrow-left" data-rail-scroll="-1" aria-label="Scroll ${escapeHTML(row.title)} left">‹</button>
        <div class="browse-rail">${row.items.map(renderRecommendationCard).join("")}</div>
        <button type="button" class="rail-arrow rail-arrow-right" data-rail-scroll="1" aria-label="Scroll ${escapeHTML(row.title)} right">›</button>
      </div>` : `<p class="browse-row-note">${escapeHTML(row.note)}</p>`}
    </section>`).join("")}`;
}

function renderRecommendationCard(item) {
  const poster = item.poster_url
    ? `<img src="${escapeHTML(apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`))}" alt="" loading="lazy" referrerpolicy="no-referrer">`
    : "";
  const rawYear = String(item.year || item.category || "");
  const year = /^\d{4}$/.test(rawYear) && !String(item.title || "").includes(rawYear)
    ? ` (${escapeHTML(rawYear)})` : "";
  const tags = Array.isArray(item.tags) ? item.tags.filter((tag) => tag?.category === "genre" && tag.value) : [];
  const imdbRating = Number(item.imdb_rating);
  const tmdbRating = Number(item.vote_average);
  const score = Number.isFinite(imdbRating) && imdbRating > 0
    ? `<span class="rating-chip imdb-chip">IMDb ${imdbRating.toFixed(1)}</span>`
    : Number.isFinite(tmdbRating) && tmdbRating > 0
      ? `<span class="rating-chip">TMDb ${tmdbRating.toFixed(1)}</span>`
      : "";
  return `<button type="button" class="recommendation-card" data-content-id="${escapeHTML(item.id || item.content_id || "")}" data-recommend-title="${escapeHTML(item.title || "")}">
    <div class="recommendation-poster">${poster}</div>
    <strong>${escapeHTML(displayTitle(item.title))}${year}</strong>
    ${tags.length ? `<span class="recommendation-genres">${tags.slice(0, 3).map((tag) => escapeHTML(tag.value)).join(" · ")}</span>` : ""}
    ${score}
    <span>Open</span>
  </button>`;
}

function myListMarquee(label, entries, options = {}) {
  const { greyed = false, searchbar = false, empty = "" } = options;
  const cards = entries.map((entry) => {
    const poster = entry.poster_url
      ? `<img src="${escapeHTML(apiUrl(`/api/artwork/${encodeURIComponent(entry.id)}`))}" alt="" loading="lazy" referrerpolicy="no-referrer">`
      : "";
    const episode = entry.content_type === "series" && entry.season
      ? `<span class="marquee-episode">S${entry.season} · E${entry.episode}</span>` : "";
    return `<button type="button" class="marquee-card" data-content-open="${escapeHTML(entry.id)}" title="${escapeHTML(displayTitle(entry.title))}">
      <span class="marquee-poster">${poster}</span>
      <strong>${escapeHTML(displayTitle(entry.title))}</strong>${episode}
    </button>`;
  }).join("");
  const track = cards
    ? `<div class="marquee-track">${cards}${cards}</div>`
    : `<p class="marquee-empty">${escapeHTML(empty)}</p>`;
  return `<section class="marquee-row${greyed ? " marquee-greyed" : ""}" data-marquee="${escapeHTML(label)}">
    <div class="marquee-head">
      <h2>${escapeHTML(label)}</h2>
      ${searchbar ? `<label class="search-wrap marquee-search"><span aria-hidden="true">⌕</span><input type="text" id="mylist-search-input" placeholder="Search movies or series…" aria-label="Search movies or series"></label>` : ""}
    </div>
    <div class="marquee-window">${track}</div>
  </section>`;
}

function renderMyListRows() {
  const host = $("#mylist-rows");
  if (!host) return;
  const byId = new Map((state.bootstrap?.content || []).map((item) => [item.id, item]));
  const resolve = (entry) => {
    const item = byId.get(entry.id);
    return item ? { ...entry, title: item.title, poster_url: item.poster_url, content_type: item.content_type } : entry;
  };
  const continueEntries = watchHistory
    .filter((entry) => entry.content_type === "movie" || entry.content_type === "series")
    .slice(0, 24)
    .map(resolve);
  const savedEntries = [...favorites]
    .map((id) => byId.get(id))
    .filter((item) => item && (item.content_type === "movie" || item.content_type === "series"))
    .slice(0, 24);
  const watchedIds = new Set(
    watchHistory.filter((entry) => (entry.progress || 0) >= 0.8).map((entry) => entry.id));
  const previousEntries = watchHistory
    .filter((entry) => !favorites.has(entry.id) && (entry.progress || 0) >= 0.8)
    .slice(0, 24)
    .map(resolve);
  host.innerHTML = [
    myListMarquee("Continue watching", continueEntries, {
      searchbar: true, empty: "Play a movie or series and it lands here.",
    }),
    myListMarquee("Added to my list", savedEntries, { empty: "Tap the heart on any title to save it." }),
    myListMarquee("Previously watched", previousEntries.filter((entry) => watchedIds.has(entry.id)), {
      greyed: true, empty: "Nothing watched yet.",
    }),
  ].join("");
  host.classList.remove("hidden");
}

async function renderCatalog() {
  const renderId = ++state.catalogRenderGeneration;
  const renderView = state.view;
  state.catalogAppendGeneration += 1;
  state.catalogAppendInFlight = false;
  state.catalogLoading = false;
  state.visibleItems = [];
  state.visibleCount = 0;
  state.catalogTotal = 0;
  state.catalogPageSlots = 0;
  $("#catalog-count").textContent = "";
  $("#catalog-grid").replaceChildren();
  $("#catalog-grid").classList.add("hidden");
  $("#catalog-grid").classList.remove("catalog-loading");
  $("#catalog-pagination").replaceChildren();
  $("#catalog-sentinel").classList.add("hidden");
  $("#empty-catalog").classList.add("hidden");
  syncCatalogSearchUi();
  const searching = Boolean(viewSearchText());
  const rowsOnly = ["movies", "series"].includes(renderView) && !searching && !state.expandedGenre;
  if (!rowsOnly) {
    state.recommendationRenderGeneration += 1;
    $("#recommendations-section")?.classList.add("hidden");
  }
  if (state.view !== "my-list") $("#mylist-rows")?.classList.add("hidden");
  if (usesPaginatedCatalog() && state.view !== "my-list" && state.view !== "plan" && state.view !== "admin") {
    applyCatalogHeaderUi(searching);
    // Movies/series browse is rows-only until the user searches or opens a
    // genre's More grid; then the 5-column infinite-scroll grid takes over.
    $("#catalog-grid").classList.toggle("hidden", rowsOnly);
    if (rowsOnly) {
      state.catalogLoading = false;
      $("#catalog-count").textContent = "";
      $("#empty-catalog").classList.add("hidden");
      void loadRecommendations();
      void renderFilters(renderId, renderView).catch((error) => {
        if (renderId === state.catalogRenderGeneration && state.view === renderView) {
          showToast(`Could not load catalog filters: ${error.message}`);
        }
      });
      return;
    }
    $("#catalog-grid").classList.add("catalog-loading");
    $("#catalog-grid").replaceChildren(createLoadingIndicator("Updating catalog"));
    $("#empty-catalog").classList.add("hidden");
    state.catalogLoading = true;
    agentDebugLog("app.js:renderCatalog", "grid loading reset", {
      view: renderView,
      searching,
      hadItems: state.visibleItems.length,
      renderId,
    }, "U2");
    const catalogRequestStartedAt = performance.now();
    try {
      void renderFilters(renderId, renderView).catch((error) => {
        if (renderId === state.catalogRenderGeneration && state.view === renderView) {
          showToast(`Could not load catalog filters: ${error.message}`);
        }
      });
      const data = await fetchCatalogPage(usesPagedBrowse() ? state.catalogPage * CATALOG_PAGE_SIZE : 0, CATALOG_PAGE_SIZE);
      state.catalogLoadEstimateMs = Math.max(800, Math.min(30000, performance.now() - catalogRequestStartedAt));
      if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
      state.visibleItems = data.items || [];
      state.catalogTotal = data.total ?? state.visibleItems.length;
      state.catalogPageSlots = data.pagination_slots ?? state.catalogTotal;
      const radioInLive = renderView === "live"
        ? state.visibleItems.filter((item) => isRadioItem(item)).map((item) => item.title)
        : [];
      agentDebugLog("app.js:renderCatalog", "catalog fetch", {
        view: renderView,
        query: viewSearchRaw(),
        queryTrimmed: viewSearchText(),
        total: state.catalogTotal,
        returned: state.visibleItems.length,
        params: String(catalogQueryParams(0, CATALOG_PAGE_SIZE)),
        radioInLiveSample: radioInLive.slice(0, 5),
        firstTitles: state.visibleItems.slice(0, 3).map((i) => i.title),
      }, "B");
    } catch (error) {
      if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
      agentDebugLog("app.js:renderCatalog", "catalog fetch error", { view: renderView, error: error.message }, "B");
      showToast(error.message);
      state.visibleItems = [];
      state.catalogTotal = 0;
      state.catalogPageSlots = 0;
    } finally {
      if (renderId === state.catalogRenderGeneration) {
        $("#catalog-grid").classList.remove("catalog-loading");
        state.catalogLoading = false;
      }
    }
    if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
    $("#catalog-count").textContent = state.catalogTotal;
    state.visibleCount = 0;
    $("#catalog-grid").replaceChildren();
    if (!state.visibleItems.length) {
      if (usesPagedBrowse() && state.catalogPageSlots > 0) renderPagedCatalogControls(state.catalogPageSlots);
      else $("#catalog-pagination").replaceChildren();
      $("#catalog-sentinel").classList.add("hidden");
      $("#empty-catalog").classList.remove("hidden");
      const emptyRadio = renderView === "radio"
        ? "<strong>No radio stations yet</strong>Use Studio → Sync Radio, or clear search/country filters."
        : renderView === "series"
          ? "<strong>No series found</strong>Try another search or filter, or add a series with a playback source."
          : renderView === "movies"
            ? "<strong>No movies found</strong>Try another search or filter, or add a movie with a playback source."
            : "<strong>No matching titles</strong>Try another search or filter.";
      $("#empty-catalog").innerHTML = usesPagedBrowse() && !searching && state.catalogPageSlots > 0
        ? "<strong>No newer titles on this page</strong>Older verified titles begin on page 51 or later."
        : emptyRadio;
      $("#catalog-grid").classList.add("hidden");
      return;
    }
    $("#empty-catalog").classList.add("hidden");
    $("#catalog-grid").classList.remove("hidden");
    void appendCatalogPage();
    agentDebugLog("app.js:renderCatalog", "grid painted", {
      view: renderView,
      renderId,
      visibleItems: state.visibleItems.length,
      gridHidden: $("#catalog-grid").classList.contains("hidden"),
      childCount: $("#catalog-grid").childElementCount,
    }, "M4");
    return;
  }

  const allItems = (state.bootstrap?.content || []).filter((item) => item.enabled !== 0);
  if (state.view === "my-list") {
    const [eyebrow, title, description, countLabel] = ["YOUR LIBRARY", "My List", "Titles you have saved for later.", "saved titles"];
    $("#catalog-eyebrow").textContent = eyebrow;
    $("#catalog-title").textContent = title;
    $("#catalog-description").textContent = description;
    $("#country-browser").classList.add("hidden");
    $("#recommendations-section")?.classList.add("hidden");
    renderMyListRows();
    $("#catalog-grid").replaceChildren();
    let items = allItems.filter((item) => favorites.has(item.id));
    if (usesPaginatedCatalog() && favorites.size) {
      try {
        items = [];
        const ids = [...favorites];
        for (let offset = 0; offset < ids.length; offset += 10) {
          const batch = await Promise.all(ids.slice(offset, offset + 10).map((id) =>
            request(`/api/content/${encodeURIComponent(id)}`)));
          items.push(...batch);
        }
      } catch (error) {
        showToast(`Could not load your list: ${error.message}`);
        return;
      }
      if (renderId !== state.catalogRenderGeneration || state.view !== "my-list") return;
    }
    $("#catalog-count").textContent = items.length;
    $("#catalog-count-label").textContent = countLabel;
    state.visibleItems = items;
    state.visibleCount = 0;
    $("#catalog-grid").classList.toggle("hidden", !items.length);
    const empty = $("#empty-catalog");
    if (!items.length) {
      empty.classList.remove("hidden");
      empty.innerHTML = "<strong>Your list is empty</strong>Save a channel, movie, or series with the heart button.";
      $("#catalog-pagination").replaceChildren();
      return;
    }
    empty.classList.add("hidden");
    $("#catalog-grid").replaceChildren();
    appendCatalogPage();
    return;
  }
  const [eyebrow, title, description, countLabel] = catalogTitles(searching);
  $("#catalog-eyebrow").textContent = eyebrow;
  $("#catalog-title").textContent = title;
  $("#catalog-description").textContent = description + localFirstHint();
  await renderFilters(renderId, renderView);
  if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
  await loadRecommendations();
  if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
  let items = allItems.filter((item) => {
    let sectionMatches = false;
    if (state.view === "live") sectionMatches = isLiveTvItem(item);
    else if (state.view === "radio") sectionMatches = isRadioItem(item);
    else if (state.view === "movies") sectionMatches = item.content_type === "movie";
    else if (state.view === "series") sectionMatches = item.content_type === "series";
    const countryMatches = state.country === "All countries"
      || !["live", "radio"].includes(state.view)
      || searching
      || countryLabelMatches(item.country, state.country);
    const categoryMatches = !state.category
      || !["movies", "series"].includes(state.view)
      || searching
      || (state.view === "movies" && MOVIE_GENRE_FILTERS.includes(state.category)
        ? movieGenreMatches(item, state.category)
        : state.view === "series" && SERIES_GENRE_FILTERS.includes(state.category)
          ? movieGenreMatches(item, state.category)
          : (item.category || "Unclassified") === state.category);
    const hay = String(item.title || "").toLowerCase();
    const queryLower = viewSearchText().toLowerCase();
    const required = searchTokens().filter((token) => token.length >= 3 && !/^\d+$/.test(token));
    const tokens = required.length ? required : searchTokens().filter((token) => token.length >= 2);
    const searchMatches = !searching
      || hay.includes(queryLower)
      || (tokens.length > 0 && tokens.every((token) => hay.includes(token)));
    return sectionMatches && countryMatches && categoryMatches && searchMatches;
  });
  if ((state.view === "live" || state.view === "radio") && state.localCountry && state.country === "All countries") {
    const local = state.localCountry;
    items = [...items].sort((a, b) => {
      const aLocal = displayCountryName(a.country || "") === local ? 0 : 1;
      const bLocal = displayCountryName(b.country || "") === local ? 0 : 1;
      return aLocal - bLocal || String(a.title).localeCompare(String(b.title));
    });
  }
  $("#catalog-count").textContent = items.length;
  $("#catalog-count-label").textContent = countLabel;
  const showFilters = ["live", "radio"].includes(state.view);
  $("#country-browser").classList.toggle("hidden", !showFilters);
  $("#catalog-grid").classList.toggle("hidden", items.length === 0);
  const empty = $("#empty-catalog");
  if (!items.length) {
    $("#catalog-grid").replaceChildren();
    $("#catalog-pagination").replaceChildren();
    $("#catalog-sentinel").classList.add("hidden");
    empty.classList.remove("hidden");
    const emptyTitle = searching
      ? "No matching titles"
      : state.view === "movies"
        ? "No movies in the catalog yet"
        : state.view === "series"
          ? "No series in the catalog yet"
          : state.view === "radio"
            ? "No radio stations found"
            : "No channels in this country yet";
    const emptyText = searching
      ? "Try a different title or filter."
      : state.view === "radio"
        ? "Import stations with Studio → Sync Radio (Radio Browser API)."
        : state.view === "live"
          ? "Choose another country or sync live TV in Studio."
          : "Run Studio → Sync live catalog to harvest trending movies and series.";
    empty.innerHTML = `<strong>${escapeHTML(emptyTitle)}</strong>${escapeHTML(emptyText)}`;
    return;
  }
  empty.classList.add("hidden");
  state.visibleItems = items;
  state.visibleCount = 0;
  $("#catalog-grid").replaceChildren();
  appendCatalogPage();
}

function renderPagedCatalogControls(total) {
  const pages = Math.max(1, Math.ceil(total / CATALOG_PAGE_SIZE));
  const pageIndex = Math.min(state.catalogPage, pages - 1);
  const button = (index, label) => {
    const disabled = index === pageIndex || index < 0 || index >= pages;
    return `<button type="button" class="small-button" data-catalog-page="${index}" ${disabled ? "disabled" : ""}>${label}</button>`;
  };
  $("#catalog-pagination").innerHTML = `${button(0, "First")}${button(pageIndex - 1, "Previous")}<span>Page ${pageIndex + 1} of ${pages}</span>${button(pageIndex + 1, "Next")}${button(pages - 1, "Last")}`;
  $("#catalog-sentinel").classList.add("hidden");
}

async function appendCatalogPage() {
  const renderId = state.catalogRenderGeneration;
  const renderView = state.view;
  if (state.catalogLoading || state.catalogAppendInFlight) return;
  const appendId = ++state.catalogAppendGeneration;
  state.catalogAppendInFlight = true;
  try {
    const paged = usesPagedBrowse();
    if (!paged
      && usesPaginatedCatalog()
      && ["live", "movies", "series", "radio"].includes(renderView)
      && state.visibleItems.length > 0
      && state.visibleCount >= state.visibleItems.length
      && state.visibleItems.length < state.catalogTotal) {
      const count = document.createElement("span");
      count.textContent = `Showing ${state.visibleCount} of ${state.catalogTotal}`;
      $("#catalog-pagination").replaceChildren(count, createLoadingIndicator("Loading more titles", true));
      const loaded = await loadMoreCatalogFromServer(renderId);
      if (!loaded) return;
    }
    if (renderId !== state.catalogRenderGeneration || state.view !== renderView) return;
    const grid = $("#catalog-grid");
    const page = state.visibleItems.slice(state.visibleCount, state.visibleCount + CATALOG_PAGE_SIZE);
    if (!page.length) {
      agentDebugLog("app.js:appendCatalogPage", "no page slice", {
        view: renderView,
        visibleCount: state.visibleCount,
        visibleItems: state.visibleItems.length,
        catalogTotal: state.catalogTotal,
      }, "M4");
      return;
    }
    grid.insertAdjacentHTML("beforeend", page.map((item) => {
    const titleText = displayTitle(item.title);
    if (!titleText) return "";
    if (state.view === "radio" || isRadioItem(item)) return renderRadioCard(item);
    const poster = item.poster_url
      ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`)
      : "";
    const typeLabel = isRadioItem(item) ? "RADIO" : ({ live: "LIVE", movie: "MOVIE", series: "SERIES" }[item.content_type] || "TITLE");
    const displayGenre = displayContentGenre(item);
    const isVod = item.content_type === "movie" || item.content_type === "series";
    const year = Number(item.release_year || item.year);
    const metaLeft = isVod
      ? (year > 1800 ? String(year) : "Year unavailable")
      : displayCountryName(item.country || "Unassigned");
    const imdbRating = Number(item.imdb_rating);
    const tmdbRating = Number(item.tmdb_rating);
    const metaRight = Number.isFinite(imdbRating) && imdbRating > 0
      ? `IMDb ${imdbRating.toFixed(1)}`
      : Number.isFinite(tmdbRating) && tmdbRating > 0
        ? `TMDb ${tmdbRating.toFixed(1)}`
        : displayGenre && isVod
          ? displayGenre
          : (state.bootstrap.has_access ? "Play" : "Sign in");
    const genreTags = Array.isArray(item.genres) ? item.genres : [];
    return `<article class="content-card" data-content-type="${escapeHTML(item.content_type)}">
      <button class="content-card-main" type="button" data-content-open="${escapeHTML(item.id)}" aria-label="Play ${escapeHTML(titleText)}">
        <div class="poster">${poster ? `<img src="${poster}" alt="${escapeHTML(titleText)}" loading="lazy" decoding="async" fetchpriority="low" referrerpolicy="no-referrer">` : ""}<span class="poster-type">${typeLabel}</span><strong class="poster-title">${escapeHTML(titleText)}</strong></div>
        ${genreTags.length ? `<div class="card-genres">${genreTags.slice(0, 2).map((tag) => `<span>${escapeHTML(tag)}</span>`).join("")}</div>` : ""}
        <div class="card-meta"><span>${escapeHTML(metaLeft)}</span><span>${escapeHTML(metaRight)}</span></div>
      </button>
      <button type="button" class="card-favorite ${favorites.has(item.id) ? "active" : ""}" data-favorite-id="${escapeHTML(item.id)}" aria-label="${favorites.has(item.id) ? "Remove from" : "Add to"} My List">${favorites.has(item.id) ? "♥" : "♡"}</button>
    </article>`;
    }).join(""));
    state.visibleCount += page.length;
    const totalListed = usesPaginatedCatalog() ? state.catalogTotal : state.visibleItems.length;
    if (paged) {
      renderPagedCatalogControls(state.catalogPageSlots);
    } else {
      const hasMore = state.visibleCount < state.visibleItems.length
        || (usesPaginatedCatalog() && state.visibleItems.length < state.catalogTotal);
      $("#catalog-pagination").innerHTML = `<span>Showing ${state.visibleCount} of ${totalListed}</span>`;
      $("#catalog-sentinel").classList.toggle("hidden", !hasMore);
    }
    $$("#catalog-grid img").slice(-page.length).forEach((image) => image.addEventListener("error", () => image.remove(), { once: true }));
  } catch (error) {
    if (renderId === state.catalogRenderGeneration && state.view === renderView) {
      showToast(`Could not load more titles: ${error.message}`);
      $("#catalog-pagination").textContent = "Could not load more titles.";
      $("#catalog-sentinel").classList.add("hidden");
    }
  } finally {
    if (appendId === state.catalogAppendGeneration) state.catalogAppendInFlight = false;
  }
}

function displayTitle(value) {
  let title = String(value || "");
  let malformedEscapes = false;
  const damagedEscapeRun = /(?:%[0-9a-f]{1,2}){2,}/gi;
  if (/%[0-9a-f]{2}/i.test(title)) {
    try {
      title = decodeURIComponent(title);
    } catch {
      malformedEscapes = damagedEscapeRun.test(title);
      title = title.replace(damagedEscapeRun, " ");
    }
  } else if (damagedEscapeRun.test(title)) {
    malformedEscapes = true;
    title = title.replace(damagedEscapeRun, " ");
  }
  title = title
    .replace(/^\s*(?:\[[^\]]*(?:live|hd)[^\]]*\]\s*)?(?:live\s*hd|hd\s*live)\s*[:|–—-]?\s*/i, "")
    .replace(/\s*[\[(]?\b(?:4k|uhd|fhd|hd|sd|720p|1080p|2160p)\b[\])]?\s*$/i, "")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^\((.*)\)$/, "$1");
  if (malformedEscapes) {
    title = title.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").trim();
    if (!/\p{L}/u.test(title)) return "";
  }
  return title || "Channel name unavailable";
}

async function fillTitleStage(item) {
  const stage = $("#title-stage");
  if (!stage) return;
  stage.classList.remove("hidden");
  $("#collection")?.classList.add("title-page-open");
  pushHistoryState({ titleId: item.id });
  $("#title-stage-kind").textContent = item.content_type === "series" ? "SERIES" : "MOVIE";
  $("#title-stage-name").textContent = displayTitle(item.title);
  const plotEl = $("#title-stage-plot");
  const imdbEl = $("#title-stage-imdb");
  const genreEl = $("#title-stage-genres");
  const genreTags = Array.isArray(item.genres) ? item.genres : [];
  genreEl.innerHTML = genreTags.map((tag) => `<span>${escapeHTML(tag)}</span>`).join("");
  genreEl.classList.toggle("hidden", genreTags.length === 0);
  plotEl.textContent = item.description || "";
  const cachedImdb = Number(item.imdb_rating);
  const cachedTmdb = Number(item.tmdb_rating);
  if (Number.isFinite(cachedImdb) && cachedImdb > 0) {
    imdbEl.textContent = `IMDb ${cachedImdb.toFixed(1)}`;
    imdbEl.classList.remove("hidden");
  } else if (Number.isFinite(cachedTmdb) && cachedTmdb > 0) {
    imdbEl.textContent = `TMDb ${cachedTmdb.toFixed(1)}`;
    imdbEl.classList.remove("hidden");
  } else {
    imdbEl.classList.add("hidden");
    imdbEl.textContent = "";
  }
  $("#title-episode-row")?.classList.toggle("hidden", item.content_type !== "series");
  const playButton = $("#title-stage-play");
  if (playButton) {
    playButton.textContent = item.content_type === "series" ? "▶ Play first episode" : "▶ Play";
    playButton.disabled = false;
  }
  const poster = $("#title-stage-poster");
  const posterUrl = item.poster_url
    ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`)
    : "";
  if (posterUrl) {
    poster.src = posterUrl;
    poster.classList.remove("hidden");
  } else {
    poster.removeAttribute("src");
    poster.classList.add("hidden");
  }
  try {
    const about = await request(`/api/content/${encodeURIComponent(item.id)}/about`);
    if (state.activeContent?.id !== item.id) return;
    if (about.imdb) {
      imdbEl.textContent = `IMDb ${about.imdb}`;
      imdbEl.classList.remove("hidden");
    }
    if (about.plot) plotEl.textContent = about.plot;
  } catch {
    /* keep the catalog description when a rating is unavailable */
  }
  stage.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadTitleRelated(item) {
  const host = $("#title-related");
  if (!host) return;
  host.innerHTML = '<p class="recommendations-loading">Loading more titles…</p>';
  try {
    const kind = item.content_type === "series" ? "series" : "movies";
    const data = await request(`/api/recommendations/${kind}?limit=18`);
    if (state.activeContent?.id !== item.id) return;
    const row = (data.rows || []).find((entry) => entry.items?.length);
    const items = (row?.items || []).filter((entry) => (entry.id || entry.content_id) !== item.id);
    host.innerHTML = items.length
      ? `<div class="browse-row"><div class="browse-row-head"><h2>More ${kind}</h2></div><div class="browse-rail">${items.map(renderRecommendationCard).join("")}</div></div>`
      : '<p class="browse-row-note">No more titles are available here yet.</p>';
  } catch (error) {
    if (state.activeContent?.id === item.id) {
      host.innerHTML = `<p class="recommendations-empty">${escapeHTML(error.message)}</p>`;
    }
  }
}

async function openContent(id) {
  let item = state.visibleItems.find((entry) => entry.id === id)
    || state.bootstrap.content.find((entry) => entry.id === id);
  if (!item) {
    try {
      item = await request(`/api/content/${encodeURIComponent(id)}`);
    } catch {
      return;
    }
  }
  if (!state.bootstrap.user) {
    showToast("Sign in to explore this title.");
    showModal("auth-modal");
    return;
  }
  if (!state.bootstrap.has_access) {
    showToast("Choose a plan to access available streams.");
    navigate("plan");
    return;
  }
  const isLive = item.content_type === "live" || isRadioItem(item);
  const isVod = item.content_type === "movie" || item.content_type === "series";
  if (state.activeContent?.id && state.activeContent.id !== item.id) {
    stopActivePlayback();
    $("#player-modal")?.classList.add("hidden");
  }
  if (isVod) {
    dockPlayerForTitle();
    void fillTitleStage(item);
  } else {
    undockPlayer();
    $("#title-stage")?.classList.add("hidden");
  }
  let playSeason = item.playSeason || 1;
  let playEpisode = item.playEpisode || 1;
  state.activeContent = item;
  if (isVod) void loadTitleRelated(item);
  syncPlayerChrome(item);
  $("#player-title").textContent = displayTitle(item.title);
  const sectionLabel = isRadioItem(item) ? "RADIO" : item.content_type === "live" ? "LIVE TV" : item.content_type.toUpperCase();
  $("#player-category").textContent = `${sectionLabel}${item.country ? ` · ${item.country.toUpperCase()}` : ""}${item.category && item.content_type !== "live" ? ` · ${item.category}` : ""}`;
  if (item.content_type === "series") {
    const picked = await loadSeriesEpisodePicker(item);
    if (!picked) return;
    playSeason = picked.season;
    playEpisode = picked.episode;
    item.playSeason = playSeason;
    item.playEpisode = playEpisode;
    markActiveEpisode(playSeason, playEpisode);
  }
  if (isVod) {
    // The title page is the destination; playback starts from its play button.
    $("#player-modal")?.classList.add("hidden");
    $("#title-stage-play").onclick = () => void startTitlePlayback(item, playSeason, playEpisode);
    return;
  }
  await startTitlePlayback(item, playSeason, playEpisode);
}

async function startTitlePlayback(item, season = 1, episode = 1) {
  const isLive = item.content_type === "live" || isRadioItem(item);
  const playSeason = season || 1;
  const playEpisode = episode || 1;
  if (item.content_type === "series") {
    item.playSeason = playSeason;
    item.playEpisode = playEpisode;
    markActiveEpisode(playSeason, playEpisode);
  }
  const needsResolution = item.content_type === "series" || !itemHasPlayableServers(item)
    || item.servers.some(serverNeedsResolution);
  if (needsResolution) {
    if (!isLive && !item.servers.length && item.content_type !== "series") {
      showToast("No authorized stream is attached to this title yet.");
      return;
    }
    try {
      const playQuery = item.content_type === "series" ? `?se=${playSeason}&ep=${playEpisode}` : "";
      const resolved = await request(`/api/content/${encodeURIComponent(item.id)}/play${playQuery}`);
      if (!resolved.servers?.length) {
        const msg = isLive || isRadioItem(item)
          ? "No direct stream URL is available for this station. Try another server or re-sync radio sources."
          : "No playable server is currently available for this title.";
        showToast(msg);
        return;
      }
      item.servers = normalizePlaybackServers(resolved.servers);
    } catch (error) {
      const message = (isLive || isRadioItem(item)) && /moviebox/i.test(error.message)
        ? "This station could not be played from its stream URL. Try another server or re-sync radio sources."
        : error.message;
      showToast(message);
      return;
    }
  }
  if (isRadioItem(item)) updateRadioStage(item, true);
  recordWatch(item, playSeason, playEpisode);
  const select = $("#player-server-select");
  select.innerHTML = item.servers.map((server, index) => `<option value="${index}">${escapeHTML(server.name)}</option>`).join("");
  select.onchange = () => renderPlayer(item, Number(select.value));
  renderPlayer(item, 0);
  showModal("player-modal");
}

function showPlaybackUnavailable(item, screen) {
  const message = item.compatibilityPlaybackFailed
    ? '<div class="player-placeholder"><strong>Compatibility playback failed</strong>The stream could not be fetched and converted into a browser-playable format. Try another server.</div>'
    : item.videoCodecUnsupported
    ? '<div class="player-placeholder"><strong>Video format not supported</strong>The stream could not be converted to a format this browser can play. Try another server or device.</div>'
    : '<div class="player-placeholder"><strong>This stream is temporarily unavailable</strong>All available servers returned a playback or access error. Try again later.</div>';
  screen.querySelectorAll(".player-placeholder").forEach((placeholder) => placeholder.remove());
  $("#player-loading").replaceChildren();
  $("#player-loading").classList.add("hidden");
  screen.querySelector("video")?.remove();
  screen.insertAdjacentHTML("beforeend", message);
}

function showAudioFallbackChoice(item, index, screen, server) {
  const choice = document.createElement("div");
  choice.className = "player-placeholder audio-fallback-choice";
  const heading = document.createElement("strong");
  heading.textContent = "Audio-compatible playback failed";
  const detail = document.createElement("p");
  detail.textContent = "Try another server to keep sound, or explicitly continue with muted video-only playback.";
  const actions = document.createElement("div");
  actions.className = "playback-choice-actions";
  const nextServer = document.createElement("button");
  nextServer.type = "button";
  nextServer.className = "small-button";
  nextServer.textContent = "Try another server";
  nextServer.addEventListener("click", () => {
    choice.remove();
    if (index + 1 < item.servers.length) {
      renderPlayer(item, index + 1);
      $("#player-server-select").value = String(index + 1);
    } else {
      showPlaybackUnavailable(item, screen);
    }
  });
  const silent = document.createElement("button");
  silent.type = "button";
  silent.className = "small-button";
  silent.textContent = "Continue muted";
  silent.addEventListener("click", () => {
    choice.remove();
    item.compatibilityPlaybackFailed = false;
    const silentVideo = createPlayerVideo(screen, item, server, "VIDEO ONLY");
    playTranscoded(item, index, screen, silentVideo, server, true);
  });
  actions.append(nextServer, silent);
  choice.append(heading, detail, actions);
  screen.append(choice);
}

function stopActivePlayback() {
  if (activePlaybackCleanup) activePlaybackCleanup();
  activePlaybackCleanup = null;
  if (vodSeekCleanup) vodSeekCleanup();
  vodSeekCleanup = null;
  activeHls = null;
  resetQualitySelect();
  const video = $("#player-video");
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
}

let activePlayerVideo = null;
let bufferHintTimer = null;

function flashSeek(delta) {
  const el = $(delta < 0 ? "#seek-flash-back" : "#seek-flash-fwd");
  if (!el) return;
  el.classList.add("is-on");
  clearTimeout(flashSeek.timer);
  flashSeek.timer = setTimeout(() => {
    $("#seek-flash-back")?.classList.remove("is-on");
    $("#seek-flash-fwd")?.classList.remove("is-on");
  }, 450);
}

function seekVideoBy(video, delta) {
  if (!video || video.dataset.audioUnavailable === "embed") return;
  if (video.dataset.timelineMode === "incremental") {
    showToast("Seeking is unavailable for this streaming source.");
    return;
  }
  const timeline = playerTimeline(video);
  const now = Number.isFinite(video.currentTime) ? video.currentTime : 0;
  let target = now + delta;
  if (video.seekable && video.seekable.length) {
    const start = video.seekable.start(0);
    const end = video.seekable.end(video.seekable.length - 1);
    if (Number.isFinite(start)) target = Math.max(target, start);
    if (Number.isFinite(end)) target = Math.min(target, Math.max(start || 0, end - 0.25));
  } else {
    target = Math.max(0, target);
    if (Number.isFinite(video.duration) && video.duration > 0) target = Math.min(target, video.duration);
  }
  try {
    video.currentTime = target;
  } catch {
    return;
  }
  flashSeek(delta);
  const seek = $("#player-seek");
  const timeLabel = $("#player-time");
  if (seek && timeline.duration > 0) {
    seek.value = String(Math.round(((target - timeline.start) / timeline.duration) * 1000));
  }
  if (timeLabel) {
    const position = timeline.duration > 0
      ? Math.max(0, Math.min(target - timeline.start, timeline.duration))
      : target;
    timeLabel.textContent = `${formatPlayerClock(position)} / ${formatPlayerClock(timeline.duration)}`;
  }
}

function bindDoubleTapSeek() {
  const bind = (id, delta) => {
    const zone = $(id);
    if (!zone || zone.dataset.bound === "1") return;
    zone.dataset.bound = "1";
    let last = 0;
    zone.addEventListener("pointerup", (event) => {
      event.preventDefault();
      const now = Date.now();
      if (now - last < 350) {
        last = 0;
        seekVideoBy(activePlayerVideo || $("#player-video"), delta);
      } else {
        last = now;
      }
    });
  };
  bind("#player-dbl-back", -10);
  bind("#player-dbl-fwd", 10);
}

function setBufferingHint(video, show) {
  const loading = $("#player-loading");
  if (!loading) return;
  clearTimeout(bufferHintTimer);
  if (!show) {
    loading.classList.add("hidden");
    loading.classList.remove("is-buffering");
    return;
  }
  bufferHintTimer = setTimeout(() => {
    if (!video || video.readyState >= 3 && !video.paused) return;
    loading.textContent = "Buffering…";
    loading.classList.add("is-buffering");
    loading.classList.remove("hidden");
  }, 700);
}

function seekToLiveEdge(video) {
  if (activePlaybackCleanup?.seekToLiveEdge) {
    activePlaybackCleanup.seekToLiveEdge();
    return;
  }
  if (video.buffered.length) {
    const edge = video.buffered.end(video.buffered.length - 1);
    if (Number.isFinite(edge)) video.currentTime = Math.max(0, edge - 1.5);
  } else if (video.seekable.length) {
    const edge = video.seekable.end(video.seekable.length - 1);
    if (Number.isFinite(edge)) video.currentTime = Math.max(0, edge - 1.5);
  }
}

function setPlayerFormat(label) {
  $("#player-format").textContent = label;
}

let activeHls = null;
let activeQuality = { kind: null, apply: null };

const QUALITY_LADDER = [1080, 720, 480, 360];

function resetQualitySelect() {
  const select = $("#player-quality-select");
  activeQuality = { kind: null, apply: null };
  if (!select) return;
  select.innerHTML = '<option value="-1">Auto</option>';
  select.value = "-1";
  select.title = "";
  select.classList.add("hidden");
}

function showQualitySelect(options, onPick) {
  const select = $("#player-quality-select");
  if (!select) return;
  select.innerHTML = '<option value="-1">Auto</option>'
    + options.map((option) => `<option value="${option.value}">${option.label}</option>`).join("");
  select.value = "-1";
  select.classList.remove("hidden");
  select.onchange = () => onPick(Number(select.value));
}

let mseAacSupport = null;
function mseSupportsAac() {
  // Some Chromium builds (notably the VS Code Electron shell) ship without
  // AAC-in-MSE. hls.js then fails every buffer append, so detect it up front
  // and go straight to the transcode ladder instead of stalling first.
  if (mseAacSupport !== null) return mseAacSupport;
  if (!window.MediaSource?.isTypeSupported) return (mseAacSupport = true);
  mseAacSupport = window.MediaSource.isTypeSupported('audio/mp4;codecs="mp4a.40.2"');
  return mseAacSupport;
}

function bindQualitySelect(hls) {
  // Live masters often omit RESOLUTION and only advertise BANDWIDTH, so fall
  // back to bitrate labels instead of dropping every level and transcoding.
  const levels = (hls?.levels || []).filter(
    (level) => Number(level?.height) > 0 || Number(level?.bitrate) > 0,
  );
  if (levels.length < 2) {
    resetQualitySelect();
    return false;
  }
  const options = levels
    .map((level) => ({
      value: hls.levels.indexOf(level),
      bitrate: Number(level?.bitrate) || 0,
      label: Number(level?.height) > 0
        ? `${level.height}p`
        : `${Math.round((Number(level?.bitrate) || 0) / 1000)}k`,
    }))
    .sort((a, b) => b.bitrate - a.bitrate);
  activeQuality = {
    kind: "hls",
    apply: (value) => {
      // nextLevel keeps the current buffer and switches on the next fragment.
      hls.nextLevel = value < 0 ? -1 : value;
    },
  };
  showQualitySelect(options, (value) => activeQuality.apply?.(value));
  hls.on(window.Hls.Events.LEVEL_SWITCHED, (_event, data) => {
    const select = $("#player-quality-select");
    if (!select || Number(select.value) >= 0) return;
    const level = hls.levels?.[data?.level];
    if (level?.height) select.title = `Auto (${level.height}p)`;
    else if (level?.bitrate) select.title = `Auto (${Math.round(level.bitrate / 1000)}k)`;
  });
  return true;
}

function bindTranscodeQuality(server, item, index, screen, video) {
  const heights = (server.qualityHeights || []).filter((height) => QUALITY_LADDER.includes(height));
  if (heights.length < 2) {
    resetQualitySelect();
    return;
  }
  activeQuality = {
    kind: "transcode",
    apply: (value) => {
      const height = value < 0 ? 0 : value;
      const resumeAt = video.currentTime;
      const wasPlaying = !video.paused;
      stopActivePlayback();
      video.remove();
      const next = createPlayerVideo(screen, item, server, "CONVERTING");
      playTranscoded(item, index, screen, next, server, false, height, resumeAt, wasPlaying);
    },
  };
  showQualitySelect(
    heights.map((height) => ({ value: height, label: `${height}p` })),
    (value) => activeQuality.apply?.(value),
  );
}

function syncPlayerAudioControl(video) {
  const videoOnly = video.dataset.audioUnavailable === "true";
  const muteButton = $("#player-mute");
  const soundButton = $("#player-sound-start");
  muteButton.textContent = video.muted ? "🔇" : "🔊";
  muteButton.setAttribute("aria-label", videoOnly ? "Audio is unavailable" : video.muted ? "Turn sound on" : "Mute");
  muteButton.setAttribute("aria-pressed", String(!video.muted));
  muteButton.disabled = videoOnly;
  muteButton.title = videoOnly ? "Audio is unavailable in video-only compatibility mode" : "Mute or unmute";
  const isLiveNow = state.activeContent?.content_type === "live" || isRadioItem(state.activeContent);
  soundButton.classList.toggle("hidden", videoOnly || !video.muted || isLiveNow);
  soundButton.disabled = videoOnly;
}

function playVideo(video) {
  const playback = video.play();
  if (!playback?.catch) return;
  playback.catch((error) => {
    if (error.name === "NotAllowedError") {
      const isLiveNow = state.activeContent?.content_type === "live" || isRadioItem(state.activeContent);
      if (isLiveNow) {
        video.muted = true;
        video.play().then(() => {
          video.muted = false;
          video.volume = 1;
          syncPlayerAudioControl(video);
        }).catch(() => {});
        return;
      }
      const loading = $("#player-loading");
      if ($(".sound-start-button", loading)) return;
      const prompt = document.createElement("button");
      prompt.type = "button";
      prompt.className = "sound-start-button";
      prompt.textContent = "Start playback";
      prompt.addEventListener("click", () => {
        prompt.remove();
        video.muted = false;
        video.volume = 1;
        syncPlayerAudioControl(video);
        playVideo(video);
      }, { once: true });
      loading.replaceChildren(prompt);
      loading.classList.remove("hidden");
    } else if (error.name !== "AbortError") {
      console.warn("Video playback could not start.", error);
    }
  });
}

function bindVodSeek(video) {
  const seek = $("#player-seek");
  const timeLabel = $("#player-time");
  if (!seek || !timeLabel) return () => {};
  let scrubbing = false;
  const paint = () => {
    const timeline = playerTimeline(video);
    seek.disabled = timeline.duration <= 0;
    if (!scrubbing && timeline.duration > 0) {
      seek.value = String(Math.round((timeline.current / timeline.duration) * 1000));
    }
    timeLabel.textContent = `${formatPlayerClock(timeline.current)} / ${timeline.duration > 0 ? formatPlayerClock(timeline.duration) : "--:--"}`;
  };
  const onSeekInput = () => {
    scrubbing = true;
    const timeline = playerTimeline(video);
    if (timeline.duration > 0) {
      const next = (Number(seek.value) / 1000) * timeline.duration;
      timeLabel.textContent = `${formatPlayerClock(next)} / ${formatPlayerClock(timeline.duration)}`;
    }
  };
  const onSeekChange = () => {
    const timeline = playerTimeline(video);
    if (timeline.duration > 0) {
      video.currentTime = timeline.start + (Number(seek.value) / 1000) * timeline.duration;
    }
    scrubbing = false;
    paint();
  };
  seek.value = "0";
  paint();
  seek.addEventListener("input", onSeekInput);
  seek.addEventListener("change", onSeekChange);
  video.addEventListener("timeupdate", paint);
  video.addEventListener("loadedmetadata", paint);
  video.addEventListener("durationchange", paint);
  video.addEventListener("progress", paint);
  video.addEventListener("seeked", paint);
  return () => {
    seek.removeEventListener("input", onSeekInput);
    seek.removeEventListener("change", onSeekChange);
    video.removeEventListener("timeupdate", paint);
    video.removeEventListener("loadedmetadata", paint);
    video.removeEventListener("durationchange", paint);
    video.removeEventListener("progress", paint);
    video.removeEventListener("seeked", paint);
  };
}

function createPlayerVideo(screen, item, server, format) {
  const isLive = item.content_type === "live" || isRadioItem(item);
  const video = document.createElement("video");
  video.id = "player-video";
  video.autoplay = true;
  video.playsInline = true;
  const videoOnly = format === "VIDEO ONLY";
  video.muted = false;
  video.volume = 1;
  video.dataset.audioUnavailable = String(videoOnly);
  video.preload = "auto";
  video.setAttribute("aria-label", `${item.title} ${isLive ? "live stream" : "playback"}`);
  const captions = Array.isArray(server.subtitles) ? server.subtitles
    : Array.isArray(server.captions) ? server.captions : [];
  const captionSelect = $("#player-captions");
  if (captionSelect) {
    captionSelect.replaceChildren();
    captionSelect.classList.add("hidden");
    const off = document.createElement("option");
    off.value = "";
    off.textContent = "Captions off";
    captionSelect.append(off);
    const tracks = [];
    captions.forEach((caption, index) => {
      const source = typeof caption === "string" ? caption : caption?.url || caption?.src;
      if (typeof source !== "string" || !source.trim()) return;
      const formatName = String(caption?.format || "").toLowerCase();
      if (formatName !== "vtt" && !/\.vtt(?:$|[?#])/i.test(source)) return;
      let trackUrl;
      try {
        trackUrl = new URL(source, window.location.href);
      } catch {
        return;
      }
      if (!["http:", "https:"].includes(trackUrl.protocol)) return;
      const label = String(caption?.label || caption?.language || `Track ${index + 1}`).trim();
      const language = String(caption?.srclang || caption?.language || "und").trim();
      const track = document.createElement("track");
      track.kind = "captions";
      track.src = trackUrl.href;
      track.srclang = language;
      track.label = label;
      video.append(track);
      const option = document.createElement("option");
      option.value = String(tracks.length);
      option.textContent = label;
      captionSelect.append(option);
      tracks.push(track);
    });
    if (tracks.length) {
      captionSelect.classList.remove("hidden");
      captionSelect.value = "";
      captionSelect.onchange = () => {
        tracks.forEach((track, index) => {
          track.track.mode = captionSelect.value === String(index) ? "showing" : "disabled";
        });
      };
    } else {
      captionSelect.onchange = null;
    }
  }
  screen.insertBefore(video, $(".live-player-top", screen));
  $("#player-live-title").textContent = displayTitle(item.title);
  $("#player-loading").classList.remove("hidden");
  $("#player-loading").textContent = isRadioItem(item)
    ? "Connecting to radio station…"
    : isLive ? "Connecting to live stream…" : "Loading video…";
  setPlayerFormat(format);
  syncPlayerChrome(item);

  const playButton = $("#player-play");
  const muteButton = $("#player-mute");
  playButton.textContent = "Ⅱ";
  playButton.setAttribute("aria-label", isLive ? "Pause stream" : "Pause");
  syncPlayerAudioControl(video);
  const soundButton = $("#player-sound-start");
  soundButton.onclick = () => {
    video.muted = false;
    video.volume = 1;
    syncPlayerAudioControl(video);
    playVideo(video);
  };
  playButton.onclick = () => {
    if (video.paused) playVideo(video);
    else video.pause();
  };
  muteButton.onclick = () => {
    video.muted = !video.muted;
    if (!video.muted) video.volume = 1;
    syncPlayerAudioControl(video);
    if (!video.muted) playVideo(video);
  };
  video.addEventListener("play", () => {
    playButton.textContent = "Ⅱ";
    playButton.setAttribute("aria-label", isLive ? "Pause stream" : "Pause");
    if (isRadioItem(item)) {
      updateRadioStage(item, true);
      updateRadioMiniPlayer();
    }
  });
  video.addEventListener("pause", () => {
    playButton.textContent = "▶";
    playButton.setAttribute("aria-label", isLive ? "Resume stream" : "Play");
    if (isRadioItem(item)) {
      updateRadioStage(item, false);
      updateRadioMiniPlayer();
    }
  });
  video.addEventListener("volumechange", () => {
    if (isRadioItem(item)) updateRadioMiniPlayer();
  });
  $("#player-go-live").onclick = () => seekToLiveEdge(video);
  activePlayerVideo = video;
  bindDoubleTapSeek();
  const skipBack = $("#player-skip-back");
  const skipFwd = $("#player-skip-fwd");
  if (skipBack) skipBack.onclick = (event) => {
    event.preventDefault();
    event.stopPropagation();
    seekVideoBy(video, -10);
  };
  if (skipFwd) skipFwd.onclick = (event) => {
    event.preventDefault();
    event.stopPropagation();
    seekVideoBy(video, 10);
  };
  const fitSelect = $("#player-fit-select");
  if (fitSelect) {
    fitSelect.onchange = () => {
      video.style.objectFit = fitSelect.value || "contain";
    };
    video.style.objectFit = fitSelect.value || "contain";
  }
  $("#player-fullscreen").onclick = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else screen.requestFullscreen?.().catch(() => {});
  };
  if (vodSeekCleanup) vodSeekCleanup();
  vodSeekCleanup = isLive ? null : bindVodSeek(video);
  const hideLoading = () => setBufferingHint(video, false);
  video.addEventListener("playing", hideLoading);
  video.addEventListener("canplay", () => {
    hideLoading();
    if (video.paused) playVideo(video);
  });
  video.addEventListener("timeupdate", () => {
    if (video.readyState >= 3) hideLoading();
    if (!isLive && video.duration > 0 && item?.id) {
      updateWatchProgress(item.id, video.currentTime / video.duration);
    }
  });
  video.addEventListener("waiting", () => {
    if (video.videoWidth && video.videoHeight) setBufferingHint(video, true);
  });
  return video;
}

function playTranscoded(item, index, screen, video, server, videoOnly = false, height = 0, resumeAt = 0, autoplay = true) {
  if (!server.transcodeUrl) {
    item.compatibilityPlaybackFailed = true;
    playNextServer(item, index, screen);
    return;
  }
  if (item.content_type !== "live" && !isRadioItem(item)) {
    video.dataset.timelineMode = "incremental";
    video.dispatchEvent(new Event("durationchange"));
  }
  const withQuery = (key, value) =>
    `${server.transcodeUrl}${server.transcodeUrl.includes("?") ? "&" : "?"}${key}=${value}`
    + (height ? `&h=${height}` : "");
  const tracks = videoOnly
    ? [{ kind: "video", mediaType: 'video/webm; codecs="vp8"', url: withQuery("video_only", "1") }]
    : [
        { kind: "video", mediaType: 'video/webm; codecs="vp8"', url: withQuery("track", "video") },
        { kind: "audio", mediaType: 'audio/webm; codecs="vorbis"', url: withQuery("track", "audio") },
      ];
  const supportsTracks = tracks.every((track) => window.MediaSource?.isTypeSupported(track.mediaType));
  const controller = new AbortController();
  const mediaSource = supportsTracks ? new MediaSource() : null;
  const objectUrl = mediaSource ? URL.createObjectURL(mediaSource) : null;
  const readers = [];
  let failed = false;
  let playbackReady = false;
  let fallbackTimer;
  const cancelReaders = () => readers.forEach((reader) => reader.cancel().catch(() => {}));
  const showError = () => {
    if (failed) return;
    failed = true;
    clearTimeout(fallbackTimer);
    controller.abort();
    cancelReaders();
    URL.revokeObjectURL(objectUrl || "");
    $("#player-loading").replaceChildren();
    $("#player-loading").classList.add("hidden");
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.remove();
    if (videoOnly) {
      item.compatibilityPlaybackFailed = true;
      playNextServer(item, index, screen);
    } else {
      item.compatibilityPlaybackFailed = true;
      showAudioFallbackChoice(item, index, screen, server);
    }
  };
  const ready = () => {
    if (failed || playbackReady || !video.videoWidth || !video.videoHeight) return;
    playbackReady = true;
    clearTimeout(fallbackTimer);
    item.videoCodecUnsupported = false;
    item.compatibilityPlaybackFailed = false;
    $("#player-loading").classList.add("hidden");
    if (resumeAt > 0) {
      try {
        video.currentTime = resumeAt;
      } catch {
        /* seek before the buffer exists is harmless */
      }
    }
    if (!autoplay) video.pause();
  };
  video.addEventListener("error", showError, { once: true });
  video.addEventListener("playing", ready);
  fallbackTimer = setTimeout(showError, 60000);
  activePlaybackCleanup = () => {
    failed = true;
    clearTimeout(fallbackTimer);
    controller.abort();
    cancelReaders();
    URL.revokeObjectURL(objectUrl || "");
  };

  if (!mediaSource) {
    video.src = videoOnly ? tracks[0].url : server.transcodeUrl;
    playVideo(video);
    return;
  }
  video.src = objectUrl;
  mediaSource.addEventListener("sourceopen", async () => {
    try {
      const activeTracks = tracks.map((track) => ({
        ...track,
        sourceBuffer: mediaSource.addSourceBuffer(track.mediaType),
      }));
      const consumeTrack = async ({ kind, sourceBuffer, url }) => {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok || !response.body) throw new Error(`${kind} transcoder returned HTTP ${response.status}.`);
        const reader = response.body.getReader();
        readers.push(reader);
        while (!failed) {
          const { done, value } = await reader.read();
          if (done) {
            if (!playbackReady) throw new Error(`${kind} transcoder ended before playback began.`);
            return;
          }
          await new Promise((resolve, reject) => {
            sourceBuffer.addEventListener("updateend", resolve, { once: true });
            sourceBuffer.addEventListener("error", reject, { once: true });
            try {
              sourceBuffer.appendBuffer(value);
            } catch (error) {
              reject(error);
            }
          });
          const liveCatchup = item.content_type === "live" || isRadioItem(item);
          if (liveCatchup && kind === "video" && video.buffered.length) {
            const end = video.buffered.end(video.buffered.length - 1);
            if (Number.isFinite(end) && end - video.currentTime > 12) video.currentTime = Math.max(0, end - 2);
          }
          if (sourceBuffer.buffered.length) {
            const oldest = sourceBuffer.buffered.start(0);
            const cutoff = video.currentTime - 20;
            if (oldest < cutoff && !sourceBuffer.updating) {
              await new Promise((resolve, reject) => {
                sourceBuffer.addEventListener("updateend", resolve, { once: true });
                sourceBuffer.addEventListener("error", reject, { once: true });
                sourceBuffer.remove(oldest, cutoff);
              });
            }
          }
          playVideo(video);
        }
      };
      await Promise.all(activeTracks.map(consumeTrack));
      if (!playbackReady) throw new Error("Transcoders ended before video playback began.");
      if (mediaSource.readyState === "open") mediaSource.endOfStream();
    } catch (error) {
      if (error.name !== "AbortError") {
        console.error("Live compatibility playback failed.", error);
        showError();
      }
    }
  }, { once: true });
}

function playNextServer(item, index, screen) {
  const nextIndex = index + 1;
  if (nextIndex < item.servers.length) {
    renderPlayer(item, nextIndex);
    $("#player-server-select").value = String(nextIndex);
  } else {
    showPlaybackUnavailable(item, screen);
  }
}

function renderPlayer(item, index) {
  stopActivePlayback();
  const server = item.servers[index];
  const screen = $("#player-screen");
  for (const child of [...screen.children]) {
    if (child.id !== "player-loading" && !child.classList.contains("live-player-top") && !child.classList.contains("live-player-controls")) {
      child.querySelector?.("video")?.pause();
      if (child.tagName === "VIDEO") {
        child.pause();
        child.removeAttribute("src");
        child.load();
      }
      child.remove();
    }
  }
  if (!server) return;
  syncPlayerChrome(item);
  const format = server.dashUrl ? "DASH" : server.proxyUrl ? "HLS" : server.directUrl ? "AUTO" : "EMBED";
  if (!server.directUrl && !server.dashUrl && !server.proxyUrl) {
    $("#player-loading").classList.add("hidden");
    $("#player-loading").replaceChildren();
    try {
      const sourceUrl = new URL(server.url);
      if (!["http:", "https:"].includes(sourceUrl.protocol)) return;
      // Strict ad blocker for embed hosts: strip ad/tracker query params,
      // sandbox the frame (no popups, no top navigation, no forms) and keep
      // only the permissions the player actually needs.
      for (const key of [...sourceUrl.searchParams.keys()]) {
        if (/^(utm_|ref|referrer|click|aff|ad|campaign|gclid|fbclid)/i.test(key)) sourceUrl.searchParams.delete(key);
      }
      const frame = document.createElement("iframe");
      // Route the embed through our server-side ad-killer proxy: the HTML is
      // fetched, stripped of ad layers and served same-origin. If the proxy
      // can't reach the host it returns a meta-refresh stub that lands the
      // frame on the real embed URL, so playback never breaks.
      frame.src = "/api/embedframe?url=" + encodeURIComponent(sourceUrl.href);
      frame.title = `${item.title} - ${server.name}`;
      frame.allow = "autoplay; fullscreen; picture-in-picture; encrypted-media";
      frame.allowFullscreen = true;
      frame.referrerPolicy = "no-referrer";
      // Block popups at the browser level: no window.open, no target=_blank,
      // no modals from inside the embed frame. AliExpress/VPN ad funnels
      // typically open via window.open or anchor click — both die here.
      frame.credentialless = true;
      // No sandbox attribute: embed hosts (vidsrc.sh et al.) redirect sandboxed
      // frames to a 403 sandbox.php page. Ad blocking happens server-side via
      // /api/embedframe, which rewrites the embed HTML before it loads.
      frame.loading = "eager";
      screen.append(frame);
      setPlayerFormat("EMBED");
      $("#player-modal .player-modal").classList.add("embed-mode");
      $("#player-captions").classList.add("hidden");
      $("#player-fit-select").classList.add("hidden");
    } catch {
      showPlaybackUnavailable(item, screen);
    }
    return;
  }
  $("#player-modal .player-modal").classList.remove("embed-mode");
  let video = createPlayerVideo(screen, item, server, format);
  if (server.directUrl) {
    const audioOnly = isRadioItem(item) || server.audioOnly === true;
    const source = server.streamUrl || server.directUrl;
    const directTimer = setTimeout(() => {
      if (!video.videoWidth || !video.videoHeight) {
        video.pause();
        video.removeAttribute("src");
        video.load();
        playTranscoded(item, index, screen, createPlayerVideo(screen, item, server, "CONVERTING"), server);
      }
    }, 10000);
    activePlaybackCleanup = () => clearTimeout(directTimer);
    const directReady = () => {
      clearTimeout(directTimer);
      $("#player-loading").classList.add("hidden");
    };
    video.addEventListener("loadedmetadata", () => {
      if (video.videoWidth && video.videoHeight) directReady();
    });
    // Audio-only stations never report a video size, so "playing" is the signal.
    video.addEventListener("playing", directReady, { once: true });
    video.addEventListener("error", () => {
      clearTimeout(directTimer);
      stopActivePlayback();
      video.remove();
      playTranscoded(item, index, screen, createPlayerVideo(screen, item, server, "CONVERTING"), server);
    }, { once: true });
    if (audioOnly) video.dataset.audioOnly = "true";
    video.src = source;
    playVideo(video);
    return;
  }
  if (server.dashUrl) {
    playTranscoded(item, index, screen, video, server);
    bindTranscodeQuality(server, item, index, screen, video);
    return;
  }
  if (server.proxyUrl) {
    let transcodeStarted = false;
    const tryTranscode = () => {
      if (transcodeStarted) return;
      transcodeStarted = true;
      stopActivePlayback();
      video.pause();
      video.removeAttribute("src");
      video.load();
      video.remove();
      video = createPlayerVideo(screen, item, server, "CONVERTING");
      playTranscoded(item, index, screen, video, server);
      bindTranscodeQuality(server, item, index, screen, video);
    };
    const startHls = () => {
      if (window.Hls && window.Hls.isSupported()) {
        const isLive = item.content_type === "live" || isRadioItem(item);
        if (!mseSupportsAac()) {
          // No AAC-in-MSE here, so every HLS append would fail. Skip straight
          // to the transcode ladder rather than burning the stall timer.
          tryTranscode();
          return;
        }
        const hls = new window.Hls({
          enableWorker: true,
          lowLatencyMode: false,
          liveSyncDurationCount: isLive ? 3 : undefined,
          liveMaxLatencyDurationCount: isLive ? 10 : undefined,
          maxLiveSyncPlaybackRate: isLive ? 1.05 : 1,
          maxBufferLength: isLive ? 24 : 90,
          maxMaxBufferLength: isLive ? 48 : 180,
          backBufferLength: isLive ? 10 : 60,
          capLevelToPlayerSize: true,
        });
        let networkRecoveryAttempted = false;
        let mediaRecoveryAttempted = false;
        const stallTimer = setTimeout(() => {
          // Only fall back once HLS has clearly failed to start — slow live
          // manifests can take longer than a short timeout on LAN/remote streams.
          if (!video.videoWidth || !video.videoHeight) {
            if (video.readyState >= 2 || (video.buffered && video.buffered.length)) return;
            tryTranscode();
          }
        }, 25000);
        activePlaybackCleanup = () => {
          clearTimeout(stallTimer);
          hls.destroy();
          if (activeHls === hls) activeHls = null;
        };
        activePlaybackCleanup.seekToLiveEdge = () => {
          if (hls.liveSyncPosition !== null && Number.isFinite(hls.liveSyncPosition)) video.currentTime = hls.liveSyncPosition;
          else seekToLiveEdge(video);
        };
        activeHls = hls;
        hls.loadSource(server.proxyUrl);
        hls.attachMedia(video);
        hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
          // A single-rendition manifest has nothing to switch between, so offer
          // the transcode ladder instead of hiding quality control entirely.
          if (!bindQualitySelect(hls)) bindTranscodeQuality(server, item, index, screen, video);
          playVideo(video);
        });
        video.addEventListener("playing", () => {
          clearTimeout(stallTimer);
          item.videoCodecUnsupported = false;
        }, { once: true });
        video.addEventListener("error", tryTranscode, { once: true });
        hls.on(window.Hls.Events.ERROR, (_event, data) => {
          if (data && data.fatal) {
            if (data.details === "manifestIncompatibleCodecsError") item.videoCodecUnsupported = true;
            // A dead manifest means the station itself is down; transcoding it
            // would just stall on the same URL, so move to the next server.
            if (data.details === "manifestLoadError" || data.details === "manifestParsingError") {
              clearTimeout(stallTimer);
              stopActivePlayback();
              playNextServer(item, index, screen);
              return;
            }
            // The browser cannot decode this rendition (common on builds without
            // AAC-in-MSE). Waiting for the stall timer just delays the fallback.
            if (data.details === "bufferAddCodecError" || data.details === "bufferAppendError") {
              clearTimeout(stallTimer);
              tryTranscode();
              return;
            }
            if (data.type === window.Hls.ErrorTypes.NETWORK_ERROR && !networkRecoveryAttempted) {
              networkRecoveryAttempted = true;
              hls.startLoad();
              return;
            }
            if (data.type === window.Hls.ErrorTypes.MEDIA_ERROR && !mediaRecoveryAttempted) {
              mediaRecoveryAttempted = true;
              hls.recoverMediaError();
              return;
            }
            tryTranscode();
          }
        });
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        const nativeTimer = setTimeout(tryTranscode, 12000);
        activePlaybackCleanup = () => clearTimeout(nativeTimer);
        video.addEventListener("playing", () => clearTimeout(nativeTimer), { once: true });
        video.addEventListener("error", tryTranscode, { once: true });
        video.src = server.proxyUrl;
        playVideo(video);
      } else tryTranscode();
    };
    if (window.Hls) startHls();
    else {
      const loadHls = setInterval(() => {
        if (window.Hls) {
          clearInterval(loadHls);
          startHls();
        }
      }, 100);
      const fallback = setTimeout(() => {
        clearInterval(loadHls);
        tryTranscode();
      }, 5000);
      activePlaybackCleanup = () => {
        clearInterval(loadHls);
        clearTimeout(fallback);
      };
    }
    return;
  }
  stopActivePlayback();
  video.remove();
  $("#player-loading").classList.add("hidden");
  showPlaybackUnavailable(item, screen);
}

function pushHistoryState(data) {
  try {
    const current = window.history.state || {};
    if (current.ovara && current.ovara.view === data.view && current.ovara.titleId === data.titleId) return;
    window.history.pushState({ ovara: data }, "");
  } catch {
    /* history unavailable (sandboxed) — back button just leaves the page */
  }
}

function closeTitleStageForHistory() {
  const modal = $("#player-modal");
  if (modal && !modal.classList.contains("hidden")) {
    stopActivePlayback();
    modal.classList.add("hidden");
  }
  undockPlayer();
  $("#title-stage")?.classList.add("hidden");
  $("#collection")?.classList.remove("title-page-open");
  state.activeContent = null;
}

function handleHistoryNavigation(event) {
  const incoming = event.state && event.state.ovara ? event.state.ovara : { view: state.view, titleId: null };
  const titleOpen = !$("#title-stage")?.classList.contains("hidden");
  if (incoming.titleId && incoming.titleId !== state.activeContent?.id) {
    void openContent(incoming.titleId);
    return;
  }
  if (!incoming.titleId && titleOpen) closeTitleStageForHistory();
  if (incoming.view && incoming.view !== state.view) navigate(incoming.view);
}

function navigate(view) {
  if (view === "admin" && state.bootstrap?.user?.role !== "admin") {
    showToast("Admin access required.");
    return;
  }
  const previousView = state.view;
  if ($("#collection")?.classList.contains("title-page-open")) {
    closeModal($("#player-modal"));
    undockPlayer();
    $("#title-stage")?.classList.add("hidden");
  }
  state.view = view;
  if (previousView !== view) {
    if (previousView === "radio" && view !== "radio") stopRadioPlayback();
    state.catalogPage = 0;
    state.category = "";
    state.expandedGenre = "";
    state.catalogLoading = false;
    state.catalogAppendGeneration += 1;
    state.catalogAppendInFlight = false;
    state.recommendationRenderGeneration += 1;
    $("#recommendations-section")?.classList.add("hidden");
    if (["movies", "series"].includes(previousView) || ["movies", "series"].includes(view)) {
      state.shelfShift = 1;
    }
    // Drop the previous view's cards before the new fetch resolves so nothing bleeds through.
    state.catalogRenderGeneration += 1;
    state.visibleItems = [];
    state.visibleCount = 0;
    $("#catalog-grid")?.replaceChildren();
    $("#catalog-grid")?.classList.add("hidden");
    $("#catalog-grid")?.classList.remove("catalog-loading");
    $("#catalog-pagination")?.replaceChildren();
    $("#catalog-sentinel")?.classList.add("hidden");
    $("#empty-catalog")?.classList.add("hidden");
  }
  const panel = ["live", "movies", "series", "radio", "my-list"].includes(view) ? "home" : view;
  const catalogView = ["live", "movies", "series", "radio"].includes(view);
  $$(".view").forEach((section) => section.classList.toggle("active", section.id === `view-${panel}`));
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  $(".catalog-toolbar")?.classList.toggle("hidden", !catalogView);
  $("#collection")?.classList.toggle("radio-view", view === "radio");
  $("#radio-stage")?.classList.toggle("hidden", view !== "radio");
  $("#radio-stage")?.setAttribute("aria-hidden", view !== "radio" ? "true" : "false");
  if (view !== "radio") updateRadioStage(null, false);
  if (view === "radio") {
    state.category = "";
    state.searchByView.radio = state.searchByView.radio || "";
    $("#catalog-grid")?.classList.add("radio-grid");
    applyLocalCountryDefault();
  } else {
    $("#catalog-grid")?.classList.remove("radio-grid");
  }
  if (view === "live") {
    applyLocalCountryDefault();
  }
  const viewChanged = previousView !== view;
  if (viewChanged) pushHistoryState({ view });
  syncCatalogSearchUi(viewChanged);
  agentDebugLog("app.js:navigate", "view change", {
    from: previousView,
    to: view,
    searchFrom: state.searchByView[previousView] || "",
    searchTo: viewSearchRaw(),
    inputValue: $("#catalog-search-input")?.value || "",
  }, "U1");
  void renderCatalog();
  if (view === "plan") {
    loadAccount();
    void loadPriceBook();
  }
  if (view === "admin") {
    loadAdminLinks();
    loadFgcodeStatus();
    loadAudit();
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderPlans(account = null) {
  const planLabels = { weekly: "/ week", monthly: "/ month", semiannual: "/ 6 months", yearly: "/ year" };
  const planData = Object.entries(state.bootstrap?.plans || {}).map(([key, local]) => ({
    key,
    label: local.label,
    price: `${Number(local.amount).toLocaleString()} ${local.currency}`,
    period: planLabels[key] || "",
    seats: local.seats || 4,
    note: `Planned limit: ${local.seats || 4} simultaneous viewers (not yet enforced). Confirm the final amount at checkout.`,
  }));
  const subscription = account?.subscription || state.bootstrap?.subscription;
  const active = Boolean(subscription?.active)
    || (subscription?.status === "active" && new Date(subscription.expires_at) > new Date());
  $("#current-plan").className = active ? "current-plan active-plan" : "current-plan";
  $("#current-plan").textContent = active
    ? `Active ${planData.find((plan) => plan.key === subscription.plan_key)?.label || ""} plan · renews or ends ${formatDate(subscription.expires_at)}`
    : subscription?.expires_at
      ? "Your subscription has expired. Choose a plan to renew access."
      : state.bootstrap.user ? "No active plan. Choose a plan to start secure checkout." : "Sign in to choose a plan.";
  const rails = (state.bootstrap?.payment_rails || []).filter((rail) => RAIL_LABELS[rail]);
  const railButtons = (plan, index) => {
    const style = index === 1 ? "button-primary" : "button-quiet";
    const label = active ? "Renew" : "Choose plan";
    if (!rails.length) {
      return `<button class="button ${style}" data-subscribe="${plan.key}" data-rail="nowpayments">${label}<b>→</b></button>`;
    }
    return rails.map((rail) => `
      <button class="button ${style}" data-subscribe="${plan.key}" data-rail="${rail}">${label} · ${RAIL_LABELS[rail]}<b>→</b></button>`).join("");
  };
  $("#plans-grid").innerHTML = planData.map((plan, index) => `
    <article class="plan-card ${index === 1 ? "featured" : ""}">
      <div class="plan-label">${escapeHTML(plan.label)}</div><div class="plan-price">${escapeHTML(plan.price)}<small> ${escapeHTML(plan.period)}</small></div>
      <p class="plan-note">${escapeHTML(plan.note)}</p>
      ${railButtons(plan, index)}
    </article>`).join("");
  $$("[data-subscribe]").forEach((button) => button.addEventListener("click", () => subscribe(button.dataset.subscribe, button.dataset.rail)));
  const deviceHost = $("#device-share");
  if (deviceHost) {
    deviceHost.innerHTML = state.bootstrap?.user?.role === "admin" ? "" : `
      <h2>Devices</h2>
      <p>Sign in with your email and password on your other devices. Device-code sign-in is coming soon.</p>
      ${account?.referral_code ? `<h2>Refer a friend</h2>
      <p>Share your code. After their first confirmed payment, you both receive extra subscription time: 7 days for weekly, 14 for monthly, 21 for six months, or 30 for yearly.</p>
      <p><strong>${escapeHTML(account.referral_code)}</strong> <button type="button" class="small-button" id="copy-referral-code">Copy code</button></p>` : ""}`;
    $("#copy-referral-code")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(account.referral_code);
        showToast("Referral code copied.");
      } catch {
        showToast("Could not copy the code. Select and copy it manually.");
      }
    });
  }
  $("#invoice-area").innerHTML = "";
  if (account?.payments?.length) {
    $("#invoice-area").innerHTML = `<h3>Payment status</h3>${account.payments.map((payment) => `
      <div class="invoice-row"><span>${escapeHTML(planData.find((plan) => plan.key === payment.plan_key)?.label || payment.plan_key)} · ${formatDate(payment.created_at)}</span><span>Base price: ${Number(payment.amount).toLocaleString()} ${escapeHTML(payment.currency)} · ${escapeHTML(payment.status)}</span></div>`).join("")}`;
  }
}

async function loadPriceBook() {
  paintPriceBook();
}

function paintPriceBook() {
  const host = $("#price-book");
  if (!host) return;
  const plans = state.bootstrap?.plans || {};
  const rowsHtml = Object.entries(plans).map(([key, plan]) => `
    <tr><td>${escapeHTML(plan.label)}</td><td>${Number(plan.amount).toLocaleString()} ${escapeHTML(plan.currency)}</td><td>${plan.seats} devices</td></tr>`).join("");
  host.innerHTML = `<h2>Subscription prices</h2>
    <p>Card totals are charged in USD and settle to our Bitcoin wallet; the Bitcoin rail is priced in TZS. Actual fees vary by payment method, so check the final amount on the checkout page before paying. Charges are in TZS; the planned four-viewer limit is not yet enforced and renewal is manual.</p>
    <div class="price-book-scroll"><table><thead><tr><th>Plan</th><th>Estimated total</th><th>Devices</th></tr></thead>
    <tbody>${rowsHtml}</tbody></table></div>`;
}

async function loadAccount() {
  if (!state.bootstrap.user) {
    renderPlans();
    $("#invoice-area").innerHTML = "";
    return;
  }
  try {
    renderPlans(await request("/api/account"));
  } catch (error) {
    showToast(error.message);
  }
}

async function subscribe(plan, rail = "nowpayments") {
  if (!state.bootstrap.user) {
    showToast("Please sign in first.");
    return;
  }
  try {
    const result = await request(`/api/payments/${rail}/checkout`, {
      method: "POST",
      body: JSON.stringify({ plan }),
    });
    if (!result.checkout_url) throw new Error("The payment provider did not return a checkout link.");
    window.location.assign(result.checkout_url);
  } catch (error) {
    showToast(error.message);
  }
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" }).format(date);
}

async function loadAdminLinks() {
  if (state.bootstrap.user?.role !== "admin") return;
  const query = $("#admin-content-search").value.trim();
  let visibleItems;
  let total;
  try {
    const data = await request(`/api/admin/content?${new URLSearchParams({ q: query })}`);
    if (query !== $("#admin-content-search").value.trim()) return;
    visibleItems = data.items;
    total = data.total;
  } catch (error) {
    $("#admin-list").textContent = `Could not load catalog: ${error.message}`;
    return;
  }
  $("#admin-content-count").textContent = `${total} matches${total > visibleItems.length ? " · showing first 50" : ""}`;
  $("#admin-list").innerHTML = visibleItems.length ? visibleItems.map((item) => `
    <div class="admin-item" data-type="${escapeHTML(item.content_type)}">
      <span class="admin-item-dot" aria-hidden="true"></span>
      <div class="admin-item-title">${escapeHTML(displayTitle(item.title))}<small>${escapeHTML(item.country || "Country not provided")}</small></div>
      <div class="admin-item-status"><strong>${escapeHTML({ live: "Live channel", movie: "Movie", series: "Series" }[item.content_type] || "Title")}</strong><span class="admin-pill ${item.enabled ? "is-live" : "is-hidden"}">${item.enabled ? "Published" : "Hidden"}</span> ${item.servers.length} server${item.servers.length === 1 ? "" : "s"}</div>
      <div class="admin-server-summary">${item.servers.length ? item.servers.map((server) => `<b>${escapeHTML(server.name)}</b>`).join(" · ") : "No stream links"}</div>
      <button class="small-button" data-edit-content="${escapeHTML(item.id)}">Manage</button></div>`).join("")
    : '<div class="table-empty">No catalog entries match that filter.</div>';
  $$("[data-edit-content]").forEach((button) => button.addEventListener("click", () => openLinkEditor(button.dataset.editContent)));
}

async function loadFgcodeStatus() {
  try {
    const status = await request("/api/admin/catalog/status");
    const counts = status.content_counts || {};
    $("#admin-catalog-metrics").innerHTML = [
      ["Live TV", counts.live || 0],
      ["Radio", counts.radio || 0],
      ["Movies", counts.movie || 0],
      ["Series", counts.series || 0],
      ["Total published", status.catalog_count || 0],
    ].map(([label, count]) => `<div class="catalog-metric"><strong>${count}</strong><span>${label}</span></div>`).join("");
    const apis = status.moviebox_api_count
      ? `${status.moviebox_api_count} configured wrapper${status.moviebox_api_count === 1 ? "" : "s"}`
      : "";
    const hosts = (status.moviebox_hosts || "").split(",").filter(Boolean).slice(0, 4).join(", ");
    const moviebox = status.moviebox_configured
      ? `<strong>VOD APIs</strong> · ${apis || "configured"}${hosts ? ` · hosts ${escapeHTML(hosts)}` : ""}`
      : "<strong>VOD</strong> · configure an authorized wrapper in server <code>.env</code>";
    $("#fgcode-status").innerHTML = `${moviebox} · <strong>IPTV-org</strong> live TV only · ${escapeHTML(status.host_allowlist.join(", ")) || "publish only sources you may distribute"}`;
    void loadVodMetadataStatus();
    void loadVodCatalogStatus();
  } catch (error) {
    $("#fgcode-status").textContent = error.message;
  }
}

async function loadVodMetadataStatus() {
  const statusElement = $("#vod-metadata-status");
  if (!statusElement) return;
  try {
    const status = await request("/api/admin/catalog/metadata-status");
    const summary = status.last_summary;
    if (!status.configured) {
      statusElement.textContent = "Metadata updaters are not installed on the server.";
    } else if (status.running) {
      statusElement.textContent = "Refreshing Wikidata movies and TVmaze series…";
      setTimeout(loadVodMetadataStatus, 4000);
    } else if (status.last_error) {
      statusElement.textContent = `Metadata error: ${status.last_error}`;
    } else if (summary) {
      statusElement.textContent = `Last refresh: ${summary.identified} IMDb-identified titles`;
    } else {
      statusElement.textContent = `${status.verified} IMDb-identified titles`;
    }
  } catch (error) {
    statusElement.textContent = error.message;
  }
}

async function importManifest(event) {
  event.preventDefault();
  const message = $("#import-message");
  message.textContent = "";
  const file = $("#manifest-file")?.files?.[0];
  const url = ($("#manifest-url")?.value || "").trim();
  const jsonText = ($("#manifest-json")?.value || "").trim();
  const catalog = ($("#import-catalog")?.value || "auto").trim();
  let body = { catalog };
  if (url) {
    const urls = url.split(/[\n,]+/).map((item) => item.trim()).filter(Boolean);
    body.url = urls[0];
    if (urls.length > 1) body.urls = urls.slice(1);
  } else if (file) {
    try {
      if (file.size > 10 * 1024 * 1024) {
        message.textContent = "Choose a JSON file no larger than 10 MB.";
        return;
      }
      body.entries = JSON.parse(await file.text());
    } catch {
      message.textContent = "The selected file must contain valid JSON.";
      return;
    }
  } else if (jsonText) {
    try {
      body.entries = JSON.parse(jsonText);
    } catch {
      message.textContent = "Paste valid JSON.";
      return;
    }
  } else {
    message.textContent = "Enter a catalog URL (JSON file/paste are optional).";
    return;
  }
  const submit = $("#import-form button[type=submit]");
  submit.disabled = true;
  try {
    const result = await request("/api/admin/catalog/import", {
      method: "POST",
      body: JSON.stringify(body),
    });
    await loadBootstrap();
    await loadAdminLinks();
    await loadAudit();
    closeModal($("#import-modal"));
    $("#import-form").reset();
    const sorted = `movies ${result.movies || 0}, series ${result.series || 0}`;
    showToast(`Imported ${result.imported}; updated ${result.updated}; skipped ${result.skipped} (${sorted}).`);
  } catch (error) {
    message.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
}

function setActionLabel(button, text) {
  const label = button.querySelector("b");
  if (label) label.textContent = text;
  else button.textContent = text;
}

async function syncMoviebox() {
  const button = $("#moviebox-sync");
  if (!button) return;
  button.disabled = true;
  button.classList.add("is-busy");
  setActionLabel(button, "Syncing…");
  try {
    const result = await request("/api/admin/catalog/moviebox-sync", { method: "POST", body: "{}" });
    await loadBootstrap();
    await loadAdminLinks();
    await loadFgcodeStatus();
    await loadAudit();
    showToast(`MovieBox sync added ${result.imported} titles, merged ${result.merged}; ${result.total} movies/series in catalog.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
    setActionLabel(button, "Sync MovieBox");
  }
}

async function syncVodCatalog() {
  const button = $("#vod-catalog-sync");
  if (!button) return;
  button.disabled = true;
  button.classList.add("is-busy");
  setActionLabel(button, "Syncing…");
  try {
    await request("/api/admin/catalog/vod-catalog-sync", { method: "POST", body: "{}" });
    showToast("Live catalog sync started. Trending and new-release rows refresh as it runs.");
    void loadVodCatalogStatus();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
    setActionLabel(button, "Sync live catalog");
  }
}

let vodCatalogWasRunning = false;

async function loadVodCatalogStatus() {
  const statusElement = $("#vod-catalog-status");
  if (!statusElement) return;
  try {
    const status = await request("/api/admin/catalog/vod-catalog-status");
    const summary = status.last_summary;
    if (status.running) {
      vodCatalogWasRunning = true;
      statusElement.textContent = "Harvesting the live catalog…";
      setTimeout(loadVodCatalogStatus, 4000);
    } else if (vodCatalogWasRunning) {
      // The catalog grew while the page was open, so the cached bootstrap is stale.
      vodCatalogWasRunning = false;
      await loadBootstrap();
      if (summary) {
        statusElement.textContent = `Last live sync: ${summary.imported} added, ${summary.merged} merged, ${summary.total} movies/series. Auto-refresh every ${status.refresh_minutes} min.`;
      }
    } else if (status.last_error) {
      statusElement.textContent = `Live catalog error: ${status.last_error}`;
    } else if (summary) {
      statusElement.textContent = `Last live sync: ${summary.imported} added, ${summary.merged} merged, ${summary.total} movies/series. Auto-refresh every ${status.refresh_minutes} min.`;
    } else {
      statusElement.textContent = `Live catalog ready · auto-refresh every ${status.refresh_minutes} min · servers ${status.embed_hosts.join(", ")}`;
    }
  } catch (error) {
    statusElement.textContent = error.message;
  }
}

async function syncVodMetadata() {
  const button = $("#vod-metadata-sync");
  if (!button) return;
  button.disabled = true;
  button.classList.add("is-busy");
  setActionLabel(button, "Starting…");
  try {
    await request("/api/admin/catalog/metadata-sync", { method: "POST", body: "{}" });
    showToast("Wikidata and TVmaze metadata refresh started.");
    void loadVodMetadataStatus();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
    setActionLabel(button, "Classify titles");
  }
}

async function syncRadio() {
  const button = $("#radio-sync");
  if (!button) return;
  button.disabled = true;
  button.classList.add("is-busy");
  setActionLabel(button, "Syncing…");
  try {
    await request("/api/admin/catalog/radio-sync", { method: "POST", body: "{}" });
    showToast("Radio sync started — counts update when import finishes (check server logs).");
    setTimeout(async () => {
      await loadBootstrap();
      await loadAdminLinks();
      await loadFgcodeStatus();
    }, 8000);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
    setActionLabel(button, "Sync Radio");
  }
}

async function syncFgcode() {
  const button = $("#fgcode-sync");
  button.disabled = true;
  button.classList.add("is-busy");
  setActionLabel(button, "Syncing…");
  try {
    const result = await request("/api/admin/catalog/sync", { method: "POST", body: "{}" });
    await loadBootstrap();
    await loadAdminLinks();
    await loadFgcodeStatus();
    await loadAudit();
    showToast(`Playlist sync added ${result.imported} channels, skipped ${result.duplicates} duplicates; ${result.total} live channels total.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
    setActionLabel(button, "Sync live TV");
  }
}

async function loadSubscribers() {
  try {
    const { subscribers } = await request("/api/admin/subscribers");
    if (!subscribers.length) {
      $("#subscriber-table").innerHTML = '<div class="table-empty">No subscriber accounts yet.</div>';
      return;
    }
    $("#subscriber-table").innerHTML = `<table><thead><tr><th>Subscriber</th><th>Plan</th><th>Started</th><th>Remaining</th><th>Status</th></tr></thead><tbody>${subscribers.map((subscriber) => {
      const expiry = subscriber.expires_at ? new Date(subscriber.expires_at) : null;
      const days = expiry ? Math.max(0, Math.ceil((expiry - new Date()) / 86400000)) : 0;
      const plan = subscriber.plan_key ? ({ weekly: "Weekly", monthly: "Monthly", semiannual: "Six months", yearly: "Yearly" }[subscriber.plan_key] || subscriber.plan_key) : "—";
      const status = expiry && expiry > new Date() ? "Active" : subscriber.plan_key ? "Expired" : "Unsubscribed";
      return `<tr><td>${escapeHTML(subscriber.email)}</td><td>${escapeHTML(plan)}</td><td>${formatDate(subscriber.started_at)}</td><td>${subscriber.plan_key ? `${days} days` : "—"}</td><td>${status}</td></tr>`;
    }).join("")}</tbody></table>`;
  } catch (error) {
    $("#subscriber-table").innerHTML = `<div class="table-empty">${escapeHTML(error.message)}</div>`;
  }
}

async function loadAudit() {
  try {
    const { events } = await request("/api/admin/audit");
    $("#audit-list").innerHTML = events.length ? events.map((event) => `
      <div class="audit-row"><span><strong>${escapeHTML(event.action)}</strong> · ${escapeHTML(event.title)} · ${escapeHTML(event.detail)}</span><span>${formatDate(event.created_at)}</span></div>`).join("") : '<div class="audit-empty">No admin changes yet.</div>';
  } catch (error) {
    $("#audit-list").innerHTML = `<div class="audit-empty">${escapeHTML(error.message)}</div>`;
  }
}

async function openLinkEditor(id) {
  let item;
  try {
    item = id
      ? await request(`/api/content/${encodeURIComponent(id)}`)
      : { title: "", content_type: "live", country: "", poster_url: "", enabled: 1, description: "", servers: [] };
  } catch (error) {
    showToast(error.message);
    return;
  }
  if (!item) return;
  state.editingContent = item;
  $("#link-title").textContent = id ? `Manage · ${displayTitle(item.title)}` : "Add catalog entry";
  $("#link-message").textContent = "";
  $("#content-title").value = displayTitle(item.title);
  $("#content-type").value = item.content_type || "live";
  $("#content-country").value = item.country || "";
  $("#content-category").value = item.category || "";
  $("#poster-url").value = item.poster_url || "";
  $("#content-enabled").checked = item.enabled !== 0;
  $("#link-rows").replaceChildren();
  (item.servers.length ? item.servers : [{ name: "", url: "" }]).forEach(addLinkRow);
  showModal("link-modal");
}

function addLinkRow(server = { name: "", url: "" }) {
  if ($$(".link-row", $("#link-rows")).length >= 10) return;
  const row = document.createElement("div");
  row.className = "link-row";
  const name = document.createElement("input");
  name.name = "server-name";
  name.placeholder = "Server name";
  name.maxLength = 60;
  name.value = server.name || "";
  name.setAttribute("aria-label", "Server name");
  const url = document.createElement("input");
  url.name = "server-url";
  url.type = "url";
  url.placeholder = "https://approved-host/...";
  url.value = server.url || server.source_url || "";
  url.setAttribute("aria-label", "HTTPS embed URL");
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "remove-server";
  remove.textContent = "×";
  remove.setAttribute("aria-label", "Remove server");
  remove.addEventListener("click", () => row.remove());
  row.append(name, url, remove);
  $("#link-rows").append(row);
}

async function saveLinks(event) {
  event.preventDefault();
  const message = $("#link-message");
  message.textContent = "";
  const servers = $$(".link-row", $("#link-rows")).map((row) => ({
    name: $("[name=server-name]", row).value.trim(),
    url: $("[name=server-url]", row).value.trim(),
  })).filter((server) => server.name || server.url);
  const payload = {
    title: $("#content-title").value.trim(),
    content_type: $("#content-type").value,
    country: $("#content-country").value.trim(),
    category: $("#content-category").value.trim(),
    poster_url: $("#poster-url").value.trim(),
    description: state.editingContent.description || "",
    enabled: $("#content-enabled").checked,
    servers,
  };
  try {
    await request(state.editingContent.id
      ? `/api/admin/content/${encodeURIComponent(state.editingContent.id)}`
      : "/api/admin/content", {
      method: state.editingContent.id ? "PUT" : "POST", body: JSON.stringify(payload),
    });
    await loadBootstrap();
    await loadAdminLinks();
    await loadAudit();
    closeModal($("#link-modal"));
    showToast("Catalog entry saved.");
  } catch (error) {
    message.textContent = error.message;
  }
}

function setAuthMode(mode) {
  state.authMode = mode;
  $$("[data-auth-mode]").forEach((button) => button.classList.toggle("active", button.dataset.authMode === mode));
  const identity = $("#auth-form [name=identity]");
  const username = $("#username-field");
  const password = $("#auth-form [name=password]");
  const isRegister = mode === "register";
  $("#identity-label").firstChild.textContent = isRegister ? "Email address" : "Email address or admin";
  identity.type = isRegister ? "email" : "text";
  identity.placeholder = isRegister ? "you@example.com" : "you@example.com or admin";
  identity.autocomplete = isRegister ? "email" : "username";
  username.classList.add("hidden");
  $("#username-field input").required = false;
  $("#remember-field").classList.toggle("hidden", isRegister);
  $("#referral-code-field").classList.toggle("hidden", !isRegister);
  password.autocomplete = isRegister ? "new-password" : "current-password";
  $("#auth-submit").innerHTML = `${isRegister ? "Create account" : "Sign in"} <b>→</b>`;
  $("#auth-message").textContent = "";
}

async function submitAuth(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const identity = form.elements.identity.value.trim();
  const password = form.elements.password.value;
  const message = $("#auth-message");
  message.textContent = "";
  const isRegister = state.authMode === "register";
  const body = isRegister
    ? { email: identity, password, referral_code: form.elements.referral_code.value.trim() }
    : { identity, password, remember: form.elements.remember.checked };
  try {
    const result = await request(isRegister ? "/api/auth/register" : "/api/auth/login", {
      method: "POST", body: JSON.stringify(body),
    });
    if (isRegister) {
      verificationEmail = identity;
      form.elements.password.value = "";
      showPasswordReset("verify");
      $("#verify-email-message").textContent = result.message;
      return;
    }
    await loadBootstrap();
    if (!state.bootstrap.user) throw new Error("Your session could not be established. Please check your browser's cookie settings.");
    $("#auth-modal").classList.remove("auth-required");
    $("#app-shell").inert = false;
    closeModal($("#auth-modal"));
    form.reset();
    setAuthMode("login");
    showToast("You’re signed in.");
    if (state.bootstrap.user.role === "admin") navigate("admin");
    else navigate("plan");
  } catch (error) {
    message.textContent = error.message;
  }
}

async function logout() {
  try {
    await request("/api/auth/logout", { method: "POST", body: "{}" });
    await loadBootstrap();
    navigate("live");
    requireSignIn();
    showToast("You’re signed out.");
  } catch (error) {
    showToast(error.message);
  }
}

let passwordResetToken = "";
let verificationEmail = "";

function showPasswordReset(mode) {
  $("#auth-form").classList.toggle("hidden", mode !== "login");
  $("#forgot-password").classList.toggle("hidden", mode !== "login");
  $("#reset-request-form").classList.toggle("hidden", mode !== "request");
  $("#reset-complete-form").classList.toggle("hidden", mode !== "complete");
  $("#verify-email-form").classList.toggle("hidden", mode !== "verify");
  $(".auth-tabs").classList.toggle("hidden", mode !== "login");
}

async function verifyEmail(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const message = $("#verify-email-message");
  message.textContent = "";
  try {
    await request("/api/auth/register/verify", {
      method: "POST",
      body: JSON.stringify({ email: verificationEmail, code: form.elements.code.value.trim() }),
    });
    await loadBootstrap();
    if (!state.bootstrap.user) throw new Error("Your email was verified, but your session could not be established. Please sign in.");
    verificationEmail = "";
    form.reset();
    $("#auth-modal").classList.remove("auth-required");
    $("#app-shell").inert = false;
    closeModal($("#auth-modal"));
    showPasswordReset("login");
    setAuthMode("login");
    navigate("plan");
    showToast("Email verified. Choose a plan to get started.");
  } catch (error) {
    message.textContent = error.message;
  }
}

function requireSignIn() {
  $("#app-shell").inert = true;
  $("#auth-modal").classList.add("auth-required");
  if (!$("#intro")?.classList.contains("hidden")) {
    $("#auth-modal .modal-mark .mini-mark").classList.add("intro-destination");
  }
  showModal("auth-modal");
}

async function requestPasswordReset(event) {
  event.preventDefault();
  const message = $("#reset-request-message");
  message.textContent = "";
  try {
    const result = await request("/api/auth/password-reset/request", {
      method: "POST", body: JSON.stringify({ email: event.currentTarget.elements.email.value.trim() }),
    });
    message.textContent = result.message;
  } catch (error) {
    message.textContent = error.message;
  }
}

async function finishPasswordReset(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const message = $("#reset-complete-message");
  message.textContent = "";
  try {
    await request("/api/auth/password-reset/complete", {
      method: "POST", body: JSON.stringify({ token: passwordResetToken, password: form.elements.password.value }),
    });
    passwordResetToken = "";
    form.reset();
    showPasswordReset("login");
    $("#auth-message").textContent = "Password updated. Sign in with your new password.";
  } catch (error) {
    message.textContent = error.message;
  }
}

function wireEvents() {
  $("#mylist-rows")?.addEventListener("click", (event) => {
    const openButton = event.target.closest("[data-content-open]");
    if (openButton?.dataset.contentOpen) void openContent(openButton.dataset.contentOpen);
  });
  $("#mylist-rows")?.addEventListener("input", (event) => {
    if (event.target.id !== "mylist-search-input") return;
    const query = event.target.value.trim().toLowerCase();
    $$(".marquee-row[data-marquee='Continue watching'] .marquee-card").forEach((card) => {
      const title = String(card.title || "").toLowerCase();
      card.classList.toggle("hidden", Boolean(query) && !title.includes(query));
    });
  });
  $("#catalog-grid").addEventListener("click", (event) => {
    const openButton = event.target.closest("[data-content-open]");
    if (openButton) {
      openContent(openButton.dataset.contentOpen);
      return;
    }
    const favoriteButton = event.target.closest("[data-favorite-id]");
    if (favoriteButton) {
      const id = favoriteButton.dataset.favoriteId;
      if (favorites.has(id)) favorites.delete(id);
      else favorites.add(id);
      localStorage.setItem("ovara-favorites", JSON.stringify([...favorites]));
      void renderCatalog();
      if (state.view === "my-list") renderMyListRows();
    }
  });
  $("#expiry-banner")?.addEventListener("click", (event) => {
    if (event.target.closest("[data-renew-subscription]")) navigate("plan");
  });
  $("#catalog-pagination").addEventListener("click", (event) => {
    const pageButton = event.target.closest("[data-catalog-page]");
    if (!pageButton || pageButton.disabled) return;
    state.catalogPage = Math.max(0, Number(pageButton.dataset.catalogPage) || 0);
    void renderCatalog();
    $("#catalog-grid")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  const sentinel = $("#catalog-sentinel");
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void appendCatalogPage();
    }, { rootMargin: "400px" });
    observer.observe(sentinel);
  } else {
    window.addEventListener("scroll", () => {
      if (sentinel.classList.contains("hidden")) return;
      if (sentinel.getBoundingClientRect().top <= window.innerHeight + 400) {
        void appendCatalogPage();
      }
    }, { passive: true });
  }
  $$("[data-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.view)));
  $("#radio-mini-toggle")?.addEventListener("click", () => {
    const video = $("#player-video");
    if (!video || !isRadioItem(state.activeContent)) return;
    if (video.paused) playVideo(video);
    else video.pause();
  });
  $("#radio-mini-volume")?.addEventListener("input", (event) => {
    const video = $("#player-video");
    if (!video || !isRadioItem(state.activeContent)) return;
    const volume = Number(event.currentTarget.value);
    video.volume = Math.max(0, Math.min(1, volume));
    video.muted = volume === 0;
  });
  $("#radio-mini-close")?.addEventListener("click", stopRadioPlayback);
  $("#open-auth").addEventListener("click", () => state.bootstrap.user ? navigate("plan") : showModal("auth-modal"));
  $("#account-chip").addEventListener("click", () => state.bootstrap.user ? navigate("plan") : showModal("auth-modal"));
  $("#logout-button").addEventListener("click", logout);
  $("#auth-form").addEventListener("submit", submitAuth);
  $("#forgot-password").addEventListener("click", () => showPasswordReset("request"));
  $("#reset-request-form").addEventListener("submit", requestPasswordReset);
  $("#reset-complete-form").addEventListener("submit", finishPasswordReset);
  $("#verify-email-form").addEventListener("submit", verifyEmail);
  $("#verify-email-back").addEventListener("click", () => {
    verificationEmail = "";
    showPasswordReset("login");
    setAuthMode("login");
  });
  $$(".wordmark, .mobile-brand").forEach((link) => link.addEventListener("click", (event) => {
    event.preventDefault();
    navigate("live");
  }));
  $$("[data-reset-back]").forEach((button) => button.addEventListener("click", () => showPasswordReset("login")));
  $("#link-form").addEventListener("submit", saveLinks);
  $("#import-form").addEventListener("submit", importManifest);
  $("#import-manifest").addEventListener("click", () => showModal("import-modal"));
  $("#add-server").addEventListener("click", () => addLinkRow());
  $("#moviebox-sync")?.addEventListener("click", syncMoviebox);
  $("#vod-catalog-sync")?.addEventListener("click", syncVodCatalog);
  $("#vod-metadata-sync")?.addEventListener("click", syncVodMetadata);
  $("#radio-sync")?.addEventListener("click", syncRadio);
  $("#fgcode-sync").addEventListener("click", syncFgcode);
  $("#new-content").addEventListener("click", () => openLinkEditor());
  $("#admin-content-search").addEventListener("input", loadAdminLinks);
  $$("[data-auth-mode]").forEach((button) => button.addEventListener("click", () => setAuthMode(button.dataset.authMode)));
  $$("[data-close]").forEach((button) => button.addEventListener("click", () => closeModal(button.closest(".modal-backdrop"))));
  $$(".modal-backdrop").forEach((backdrop) => backdrop.addEventListener("click", (event) => {
    if (event.target === backdrop) closeModal(backdrop);
  }));
  $$("[data-admin-tab]").forEach((button) => button.addEventListener("click", () => {
    $$("[data-admin-tab]").forEach((tab) => tab.classList.toggle("active", tab === button));
    $("#admin-links").classList.toggle("hidden", button.dataset.adminTab !== "links");
    $("#admin-subscribers").classList.toggle("hidden", button.dataset.adminTab !== "subscribers");
    if (button.dataset.adminTab === "subscribers") loadSubscribers();
  }));
  $("#catalog-search-input")?.addEventListener("input", (event) => {
    state.catalogPage = 0;
    state.expandedGenre = "";
    setViewSearchText(event.target.value);
    void renderCatalog();
  });
  $("#catalog-search-clear")?.addEventListener("click", () => {
    state.catalogPage = 0;
    state.expandedGenre = "";
    setViewSearchText("");
    void renderCatalog();
    $("#catalog-search-input")?.focus();
  });
  $("#genre-back")?.addEventListener("click", () => {
    state.catalogPage = 0;
    state.expandedGenre = "";
    state.category = "";
    void renderCatalog();
  });
  $("#title-stage-close")?.addEventListener("click", () => {
    const modal = $("#player-modal");
    if (modal && !modal.classList.contains("hidden")) {
      stopActivePlayback();
      modal.classList.add("hidden");
    }
    undockPlayer();
    $("#title-stage")?.classList.add("hidden");
    $("#collection")?.classList.remove("title-page-open");
    state.activeContent = null;
    if (window.history.state?.ovara?.titleId) window.history.back();
  });
  $("#title-related")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-content-id]");
    if (button?.dataset.contentId) void openContent(button.dataset.contentId);
  });
  $("#recommendations-section")?.addEventListener("click", (event) => {
    const arrow = event.target.closest("[data-rail-scroll]");
    if (arrow) {
      const rail = arrow.closest(".browse-rail-wrap")?.querySelector(".browse-rail");
      if (rail) {
        const step = Math.max(240, rail.clientWidth * 0.8);
        rail.scrollBy({ left: step * Number(arrow.dataset.railScroll), behavior: "smooth" });
      }
      return;
    }
    const moreRow = event.target.closest("[data-row-more]");
    if (moreRow) {
      const rowId = moreRow.dataset.rowMore || "";
      if (rowId.startsWith("genre-")) state.category = rowId.slice("genre-".length);
      state.expandedGenre = rowId;
      state.catalogPage = 0;
      state.searchByView[state.view] = "";
      syncCatalogSearchUi();
      void renderCatalog();
      return;
    }
    const button = event.target.closest("[data-recommend-title]");
    if (!button) return;
    if (button.dataset.contentId) {
      void openContent(button.dataset.contentId);
      return;
    }
    state.catalogPage = 0;
    setViewSearchText(button.dataset.recommendTitle || "");
    void renderCatalog();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") $$(".modal-backdrop:not(.hidden)").forEach(closeModal);
  });
}

async function startApp() {
  if (appStarted) return;
  appStarted = true;
  wireEvents();
  window.addEventListener("popstate", handleHistoryNavigation);
  setAuthMode("login");
  $("#app-shell").inert = true;
  try {
    await loadBootstrap();
    if (state.bootstrap.user?.email?.endsWith("@ovara.device")) {
      await request("/api/auth/logout", { method: "POST", body: "{}" });
      await loadBootstrap();
    }
    renderPlans();
    if (passwordResetToken) {
      showPasswordReset("complete");
      requireSignIn();
    } else if (!state.bootstrap.user) {
      requireSignIn();
    } else if (state.bootstrap.user.role === "admin") {
      navigate("admin");
      $("#app-shell").inert = false;
    } else {
      $("#app-shell").inert = false;
    }
  } catch (error) {
    $("#catalog-grid").innerHTML = `<div class="loading">Could not connect to the local API: ${escapeHTML(error.message)}</div>`;
    requireSignIn();
    $("#auth-message").textContent = `Unable to load your session: ${error.message}`;
  }
  setInterval(renderSubscriptionStatus, 1000);
  setInterval(() => {
    if (!["movies", "series"].includes(state.view) || viewSearchText()) return;
    if (!$("#title-stage")?.classList.contains("hidden")) return;
    state.shelfShift = Math.min(500, (state.shelfShift || 1) + 1);
    void loadRecommendations(true);
  }, 4 * 60 * 1000);
}

function showRoute(showChooser) {
  const welcome = $("#welcome-screen");
  const appShell = $("#app-shell");
  if (showChooser) {
    welcome?.classList.remove("hidden");
    appShell?.classList.add("hidden");
    appShell.inert = true;
    return;
  }
  welcome?.classList.add("hidden");
  appShell?.classList.remove("hidden");
  appShell.inert = false;
  if (!appStarted) {
    void startApp();
    return;
  }
}

const resetFragment = new URLSearchParams(window.location.hash.slice(1));
passwordResetToken = resetFragment.get("reset") || "";
const legacyPath = window.location.pathname !== "/";
if (legacyPath || window.location.search || window.location.hash) window.history.replaceState(window.history.state, "", "/");
$("#continue-to-web")?.addEventListener("click", () => {
  showRoute(false);
});
$$("[data-apk]").forEach((link) => {
  const status = $("[data-apk-status]", link);
  if (/^(?:https:\/\/|\/)/i.test(APK_DOWNLOAD_URL)) {
    link.href = APK_DOWNLOAD_URL;
    link.removeAttribute("aria-disabled");
    link.setAttribute("download", "");
    if (status) status.textContent = "Download the APK";
  } else {
    link.addEventListener("click", (event) => event.preventDefault());
  }
});
showRoute(!legacyPath && !passwordResetToken && window.matchMedia("(max-width: 760px)").matches);

function playIntro() {
  const intro = $("#intro");
  const brand = $(".intro-brand", intro);
  const logo = cloneLogoMorph("intro-morph");
  if (brand && logo) brand.replaceChildren(logo);
  const cornerTarget = $("#welcome-screen:not(.hidden) .mini-mark") ||
    (window.matchMedia("(max-width: 760px)").matches
      ? $(".mobile-brand .mini-mark")
      : $(".sidebar .wordmark .mini-mark"));
  if (!intro || !brand || !cornerTarget || window.matchMedia("(prefers-reduced-motion: reduce)").matches || !brand.animate) {
    intro?.classList.add("hidden");
    return;
  }
  cornerTarget.classList.add("intro-destination");
  const finishIntro = () => {
    $$(".intro-destination").forEach((target) => target.classList.remove("intro-destination"));
    intro.classList.add("hidden");
  };
  window.setTimeout(() => intro.classList.add("retracting"), 4200);
  window.setTimeout(() => {
    const authTarget = $("#auth-modal.auth-required:not(.hidden) .modal-mark .mini-mark");
    const target = authTarget || cornerTarget;
    intro.classList.add("docking");
    if (authTarget) cornerTarget.classList.remove("intro-destination");
    const parts = [$(".m-o", intro), $(".m-line", intro), $(".m-plus", intro)].map((part) => part.getBoundingClientRect());
    const source = {
      left: Math.min(...parts.map((rect) => rect.left)),
      top: Math.min(...parts.map((rect) => rect.top)),
      right: Math.max(...parts.map((rect) => rect.right)),
      bottom: Math.max(...parts.map((rect) => rect.bottom)),
    };
    const origin = brand.getBoundingClientRect();
    const destination = target.getBoundingClientRect();
    const scale = Math.min(destination.width * .8 / (source.right - source.left), destination.height * .85 / (source.bottom - source.top));
    const x = destination.left + destination.width * .5 - origin.left - (source.left + source.right - 2 * origin.left) * scale / 2;
    const y = destination.top + destination.height * .5 - origin.top - (source.top + source.bottom - 2 * origin.top) * scale / 2;
    const flight = brand.animate(
      [{ transform: "translate(0, 0) scale(1)" }, { transform: `translate(${x}px, ${y}px) scale(${scale})` }],
      { duration: 850, easing: "cubic-bezier(.65, 0, .2, 1)", fill: "forwards" }
    );
    flight.onfinish = finishIntro;
  }, 6400);
}

playIntro();
