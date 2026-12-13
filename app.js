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
  catalogLoading: false,
  catalogRenderGeneration: 0,
  catalogPage: 0,
  shelfShift: 1,
  facets: { countries: [], categories: [] },
  recommendations: [],
  countryUserPicked: false,
  localCountry: "",
  expiryNotified: false,
};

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

const API_BASE = String(window.OVARA_CONFIG?.apiBase || "").replace(/\/$/, "");
const APK_DOWNLOADS = window.OVARA_CONFIG?.apkDownloads || {};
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
  const keys = ["url", "proxyUrl", "dashUrl", "directUrl", "transcodeUrl", "playlistUrl"];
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
  if (server.proxyUrl || server.directUrl || server.dashUrl) return false;
  if (server.source_url) return true;
  if (isDirectMediaUrl(server.url) || isDirectMediaUrl(server.stream_url)) return true;
  // Placeholder/empty server rows still need /api/.../play resolution.
  return !server.url && !server.stream_url;
}

function itemHasPlayableServers(item) {
  return (item?.servers || []).some(
    (server) => server?.directUrl || server?.proxyUrl || server?.dashUrl || server?.transcodeUrl || server?.url,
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

async function loadSeriesEpisodePicker(item) {
  const row = $("#player-episode-row");
  const titleRow = $("#title-episode-row");
  const seasonSelect = $("#player-season-select");
  const episodeSelect = $("#player-episode-select");
  const loadButton = $("#player-episode-load");
  if (!row || !seasonSelect || !episodeSelect) return { season: 1, episode: 1 };
  if (item.content_type !== "series") {
    row.classList.add("hidden");
    titleRow?.classList.add("hidden");
    return { season: 1, episode: 1 };
  }
  row.classList.remove("hidden");
  titleRow?.classList.remove("hidden");
  let episodes = [{ season: 1, episode: 1, title: item.title }];
  try {
    const data = await request(`/api/content/${encodeURIComponent(item.id)}/episodes`);
    if (data.episodes?.length) episodes = data.episodes;
    else showToast("No episode guide is available for this series yet.");
  } catch (error) {
    showToast(`Could not load the episode guide: ${error.message}`);
  }
  bindEpisodeControls(seasonSelect, episodeSelect, loadButton, episodes, item);
  bindEpisodeControls($("#title-season-select"), $("#title-episode-select"), $("#title-episode-play"), episodes, item);
  return { season: episodes[0].season || 1, episode: episodes[0].episode || 1 };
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

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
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
  modal.classList.remove("vod-docked");
  if (modal.parentElement?.id === "title-stage-player") document.body.appendChild(modal);
}

function closeModal(backdrop) {
  if (!backdrop) return;
  if (backdrop.id === "player-modal") {
    if (!isRadioItem(state.activeContent)) {
      stopActivePlayback();
      undockPlayer();
      $("#title-stage")?.classList.add("hidden");
    }
  }
  backdrop.classList.add("hidden");
  if (backdrop.id === "player-modal") updateRadioMiniPlayer();
  if ($$(".modal-backdrop:not(.hidden)").length === 0) document.body.style.overflow = "";
}

async function loadBootstrap() {
  state.bootstrap = await request("/api/bootstrap");
  state.localCountry = state.bootstrap?.local_country || "";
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
  await renderCatalog();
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
  $("#open-auth").textContent = user ? (deviceAccount ? "Manage account" : user.email) : "Studio sign-in";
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

function deviceFingerprint() {
  const key = "ovara-device-fingerprint";
  let fingerprint = localStorage.getItem(key);
  if (!fingerprint) {
    const cryptoApi = window.crypto;
    fingerprint = cryptoApi?.randomUUID?.()
      || (cryptoApi?.getRandomValues
        ? Array.from(cryptoApi.getRandomValues(new Uint8Array(24)), (byte) => byte.toString(16).padStart(2, "0")).join("")
        : `${Date.now()}-${Math.random()}-${Math.random()}`);
    localStorage.setItem(key, fingerprint);
  }
  return fingerprint;
}

async function ensureDeviceAccount() {
  if (state.bootstrap?.user) return;
  await request("/api/device/claim", {
    method: "POST",
    body: JSON.stringify({
      fingerprint: deviceFingerprint(),
      label: navigator.userAgentData?.platform || navigator.platform || "This device",
    }),
  });
  await loadBootstrap();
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

function catalogViewParam() {
  if (state.view === "movies") return "movie";
  if (state.view === "series") return "series";
  if (state.view === "radio") return "radio";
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
  if (selected === "Unassigned") return !itemCountry;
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
  if (state.country && state.country !== "All countries" && (state.view === "live" || state.view === "radio")) {
    params.set("country", state.country);
  } else if ((state.view === "live" || state.view === "radio") && state.localCountry) {
    params.set("prefer_country", state.localCountry);
  }
  if (state.category && (state.view === "movies" || state.view === "series")) {
    params.set("category", state.category);
  }
  return params;
}

async function fetchCatalogPage(offset = 0, limit = CATALOG_PAGE_SIZE) {
  return request(`/api/catalog?${catalogQueryParams(offset, limit)}`);
}

async function loadMoreCatalogFromServer() {
  if (state.catalogLoading) return;
  state.catalogLoading = true;
  try {
    const data = await fetchCatalogPage(state.visibleItems.length, CATALOG_PAGE_SIZE);
    state.visibleItems.push(...(data.items || []));
    state.catalogTotal = data.total ?? state.catalogTotal;
  } finally {
    state.catalogLoading = false;
  }
}

function renderNavigationCounts() {
  const counts = contentCounts();
  $("#live-count").textContent = counts.live;
  $("#radio-count").textContent = counts.radio;
  $("#movie-count").textContent = counts.movie;
  $("#series-count").textContent = counts.series;
}

async function loadFacets() {
  if (!["live", "movies", "series", "radio"].includes(state.view)) return;
  try {
    const data = await request(`/api/catalog/facets?view=${catalogViewParam()}`);
    state.facets = {
      countries: data.countries || [],
      categories: data.categories || [],
    };
  } catch {
    state.facets = { countries: [], categories: [] };
  }
}

async function renderFilters() {
  const useCategories = state.view === "movies" || state.view === "series";
  const useCountries = state.view === "live" || state.view === "radio";
  if (usesPaginatedCatalog() && (useCategories || useCountries)) {
    await loadFacets();
  }
  let countries = [];
  let categories = [];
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
  if (useCategories) {
    if (usesPaginatedCatalog()) {
      categories = state.view === "movies" ? MOVIE_GENRE_FILTERS : SERIES_GENRE_FILTERS;
    } else {
      categories = state.view === "movies" ? MOVIE_GENRE_FILTERS : SERIES_GENRE_FILTERS;
    }
  }
  const filters = ["All countries", ...countries];
  const categoryFilters = [
    { label: "Latest", value: "" },
    ...categories.map((category) => ({ label: category || "Unclassified", value: category || "Unclassified" })),
  ];
  if (!filters.includes(state.country)) state.country = "All countries";
  if (!categoryFilters.some((filter) => filter.value === state.category)) state.category = "";
  const showFilters = useCategories || useCountries;
  $("#country-browser").classList.toggle("hidden", !showFilters);
  $("#country-browser > span").textContent = useCategories ? "CATEGORY" : "COUNTRY";
  if (useCountries && countries.length) {
    const shortCodes = countries.filter((c) => /^[A-Za-z]{2}$/.test(String(c)));
    agentDebugLog("app.js:renderFilters", "country facets", {
      view: state.view,
      sample: countries.slice(0, 8),
      shortCodeCount: shortCodes.length,
      shortCodeSample: shortCodes.slice(0, 6),
    }, "D");
  }
  $("#filters").innerHTML = (useCategories ? categoryFilters : filters).map((filter) => {
    const active = useCategories ? state.category === filter.value : state.country === filter;
    const data = useCategories ? `data-category="${escapeHTML(filter.value)}"` : `data-country="${escapeHTML(filter)}"`;
    const label = useCategories ? filter.label : displayCountryName(filter);
    return `<button class="filter-button ${active ? "active" : ""}" ${data}>${escapeHTML(label)}</button>`;
  }).join("");
  $$("[data-country]").forEach((button) => button.addEventListener("click", () => {
    state.countryUserPicked = true;
    state.country = button.dataset.country;
    try { sessionStorage.setItem("ovara-country-picked", "1"); } catch { /* ignore */ }
    renderFilters();
    void renderCatalog();
  }));
  $$("[data-category]").forEach((button) => button.addEventListener("click", () => {
    state.category = button.dataset.category;
    state.catalogPage = 0;
    state.shelfShift = 1;
    void renderFilters();
    void renderCatalog();
  }));
}

function applyCatalogHeaderUi(searching) {
  const [eyebrow, title, description, countLabel] = catalogTitles(searching);
  $("#catalog-eyebrow").textContent = eyebrow;
  $("#catalog-title").textContent = title;
  $("#catalog-description").textContent = description + localFirstHint();
  $("#catalog-count-label").textContent = countLabel;
  const showFilters = ["live", "radio", "movies", "series"].includes(state.view);
  $("#country-browser").classList.toggle("hidden", !showFilters);
  $("#collection")?.classList.toggle("radio-view", state.view === "radio");
  $("#radio-stage")?.classList.toggle("hidden", state.view !== "radio");
  return countLabel;
}

function usesPagedBrowse() {
  return usesPaginatedCatalog() && (state.view === "movies" || state.view === "series");
}

function catalogTitles(searching) {
  const map = {
    live: ["LIVE TELEVISION", "Live TV", "Television channels only — radio has its own tab.", "channels"],
    radio: ["LIVE AUDIO", "Radio", "Internet radio from public directories — tap a station to listen.", "stations"],
    movies: ["MOVIES", "Movies", "New and Trending picks first, followed by Ovara+ additions in newest-added order.", "movies"],
    series: ["SERIES", "Series", "New and Trending shows first, followed by Ovara+ additions in newest-added order.", "series"],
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
  const shelf = state.view === "series" ? "series" : state.view === "movies" ? "movies" : "";
  if (!shelf || viewSearchText()) {
    block.classList.add("hidden");
    return;
  }
  const shift = Math.max(1, Math.min(500, state.shelfShift || 1));
  const cacheKey = `${shelf}:${shift}:${state.category}`;
  block.classList.remove("hidden");
  hero?.classList.add("hidden");
  if (hero) hero.innerHTML = "";
  if (!force && state.recommendationShelf === cacheKey) return;
  rowsHost.innerHTML = '<p class="recommendations-loading">Loading New, Trending, and Recently Added…</p>';
  try {
    const params = new URLSearchParams({ limit: "18", page: String(shift) });
    if (state.category) params.set("genre", state.category);
    const data = await request(`/api/recommendations/${shelf}?${params}`);
    state.recommendationShelf = cacheKey;
    paintBrowseShelves(data.rows || [], data.note || "");
  } catch (error) {
    rowsHost.innerHTML = `<p class="recommendations-empty">${escapeHTML(error.message)}</p>`;
  }
}

function paintBrowseShelves(rows, note = "") {
  const rowsHost = $("#browse-rows");
  const hero = $("#browse-hero");
  hero?.classList.add("hidden");
  if (hero) hero.innerHTML = "";
  const usable = (rows || []).filter((row) => row.items?.length);
  if (!usable.length) {
    rowsHost.innerHTML = '<p class="recommendations-empty">Nothing in this range yet. Use the library pages below.</p>';
    return;
  }
  rowsHost.innerHTML = `${note ? `<p class="browse-source-note">${escapeHTML(note)}</p>` : ""}${usable.map((row) => `
    <section class="browse-row" id="shelf-${escapeHTML(row.id)}">
      <div class="browse-row-head">
        <div><h2>${escapeHTML(row.title)}</h2><p class="browse-row-note">${escapeHTML([row.year, state.category, row.sort].filter(Boolean).join(" · "))}</p></div>
        <div class="browse-row-actions">
          <button type="button" class="small-button" data-shelf-more="1">More in this order</button>
          <button type="button" class="small-button" data-shelf-jump="grid">Full library</button>
        </div>
      </div>
      <div class="browse-rail">${row.items.map(renderRecommendationCard).join("")}</div>
    </section>`).join("")}`;
}

function renderRecommendationCard(item) {
  const poster = item.poster_url
    ? `<img src="${escapeHTML(item.poster_url)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
    : "";
  const year = /^\d{4}$/.test(String(item.year || item.category || "")) ? ` (${escapeHTML(item.year || item.category)})` : "";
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
    ${score}
    <span>Open</span>
  </button>`;
}

async function renderCatalog() {
  syncCatalogSearchUi();
  const searching = Boolean(viewSearchText());
  if (usesPaginatedCatalog() && state.view !== "my-list" && state.view !== "plan" && state.view !== "admin") {
    const renderId = ++state.catalogRenderGeneration;
    applyCatalogHeaderUi(searching);
    $("#catalog-grid").replaceChildren();
    $("#catalog-grid").classList.remove("hidden");
    $("#catalog-pagination").innerHTML = "<span>Loading new releases…</span>";
    await renderFilters();
    agentDebugLog("app.js:renderCatalog", "grid loading reset", {
      view: state.view,
      searching,
      hadItems: state.visibleItems.length,
      renderId,
    }, "U2");
    $("#catalog-pagination").innerHTML = "<span>Updating catalog…</span>";
    $("#catalog-grid").classList.add("catalog-loading");
    state.catalogLoading = true;
    try {
      const pageOffset = usesPagedBrowse() ? state.catalogPage * CATALOG_PAGE_SIZE : 0;
      const data = await fetchCatalogPage(pageOffset, CATALOG_PAGE_SIZE);
      if (renderId !== state.catalogRenderGeneration) {
        agentDebugLog("app.js:renderCatalog", "stale catalog response ignored", {
          renderId,
          current: state.catalogRenderGeneration,
          view: state.view,
          q: viewSearchText(),
        }, "U5");
        return;
      }
      state.visibleItems = data.items || [];
      state.catalogTotal = data.total ?? state.visibleItems.length;
      const radioInLive = state.view === "live"
        ? state.visibleItems.filter((item) => isRadioItem(item)).map((item) => item.title)
        : [];
      agentDebugLog("app.js:renderCatalog", "catalog fetch", {
        view: state.view,
        query: viewSearchRaw(),
        queryTrimmed: viewSearchText(),
        total: state.catalogTotal,
        returned: state.visibleItems.length,
        params: String(catalogQueryParams(0, CATALOG_PAGE_SIZE)),
        radioInLiveSample: radioInLive.slice(0, 5),
        firstTitles: state.visibleItems.slice(0, 3).map((i) => i.title),
      }, "B");
    } catch (error) {
      if (renderId !== state.catalogRenderGeneration) return;
      agentDebugLog("app.js:renderCatalog", "catalog fetch error", { view: state.view, error: error.message }, "B");
      showToast(error.message);
      state.visibleItems = [];
      state.catalogTotal = 0;
    } finally {
      $("#catalog-grid").classList.remove("catalog-loading");
      if (renderId === state.catalogRenderGeneration) {
        state.catalogLoading = false;
      }
    }
    if (renderId !== state.catalogRenderGeneration) return;
    $("#catalog-count").textContent = state.catalogTotal;
    state.visibleCount = 0;
    $("#catalog-grid").replaceChildren();
    if (!state.visibleItems.length) {
      $("#catalog-pagination").replaceChildren();
      $("#catalog-sentinel").classList.add("hidden");
      $("#empty-catalog").classList.remove("hidden");
      const emptyRadio = state.view === "radio"
        ? "<strong>No radio stations yet</strong>Use Studio → Sync Radio, or clear search/country filters."
        : state.view === "series"
          ? "<strong>No verified popular series</strong>Set OVARA_TMDB_API_KEY and sync TMDB metadata to show globally ranked titles. Search to find older titles."
          : state.view === "movies"
            ? "<strong>No verified popular movies</strong>Set OVARA_TMDB_API_KEY and sync TMDB metadata to show globally ranked titles. Search to find older titles."
            : "<strong>No matching titles</strong>Try another search or filter.";
      $("#empty-catalog").innerHTML = emptyRadio;
      $("#catalog-grid").classList.add("hidden");
      return;
    }
    $("#empty-catalog").classList.add("hidden");
    $("#catalog-grid").classList.remove("hidden");
    appendCatalogPage();
    agentDebugLog("app.js:renderCatalog", "grid painted", {
      view: state.view,
      renderId,
      visibleItems: state.visibleItems.length,
      gridHidden: $("#catalog-grid").classList.contains("hidden"),
      childCount: $("#catalog-grid").childElementCount,
    }, "M4");
    void loadRecommendations();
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
    const items = allItems.filter((item) => favorites.has(item.id));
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
  await renderFilters();
  await loadRecommendations();
  let items = allItems.filter((item) => {
    let sectionMatches = false;
    if (state.view === "live") sectionMatches = isLiveTvItem(item);
    else if (state.view === "radio") sectionMatches = isRadioItem(item);
    else if (state.view === "movies") sectionMatches = item.content_type === "movie";
    else if (state.view === "series") sectionMatches = item.content_type === "series";
    const countryMatches = state.country === "All countries"
      || !["live", "radio"].includes(state.view)
      || countryLabelMatches(item.country, state.country);
    const categoryMatches = !state.category
      || !["movies", "series"].includes(state.view)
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
  const showFilters = ["live", "radio", "movies", "series"].includes(state.view);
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
          : "Add a TMDB API key to the server .env, then run Studio → Classify Movies & Series. Only matched titles with a playback source are shown.";
    empty.innerHTML = `<strong>${escapeHTML(emptyTitle)}</strong>${escapeHTML(emptyText)}`;
    return;
  }
  empty.classList.add("hidden");
  state.visibleItems = items;
  state.visibleCount = 0;
  $("#catalog-grid").replaceChildren();
  appendCatalogPage();
}

async function appendCatalogPage() {
  const paged = usesPagedBrowse();
  if (!paged
    && usesPaginatedCatalog()
    && !state.catalogLoading
    && state.visibleItems.length > 0
    && state.visibleCount >= state.visibleItems.length
    && state.visibleItems.length < state.catalogTotal) {
    await loadMoreCatalogFromServer();
  }
  const grid = $("#catalog-grid");
  const page = state.visibleItems.slice(state.visibleCount, state.visibleCount + CATALOG_PAGE_SIZE);
  if (!page.length) {
    agentDebugLog("app.js:appendCatalogPage", "no page slice", {
      view: state.view,
      visibleCount: state.visibleCount,
      visibleItems: state.visibleItems.length,
      catalogTotal: state.catalogTotal,
    }, "M4");
    return;
  }
  grid.insertAdjacentHTML("beforeend", page.map((item) => {
    if (state.view === "radio" || isRadioItem(item)) return renderRadioCard(item);
    const externalPoster = /^https?:\/\//i.test(item.poster_url || "");
    const poster = externalPoster
      ? item.poster_url
      : item.poster_url
        ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`)
        : "";
    const titleText = displayTitle(item.title);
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
    const pages = Math.max(1, Math.ceil(totalListed / CATALOG_PAGE_SIZE));
    const pageIndex = Math.min(state.catalogPage, pages - 1);
    const button = (index, label) => {
      const disabled = index === pageIndex || index < 0 || index >= pages;
      return `<button type="button" class="small-button" data-catalog-page="${index}" ${disabled ? "disabled" : ""}>${label}</button>`;
    };
    $("#catalog-pagination").innerHTML = `${button(0, "First")}${button(pageIndex - 1, "Previous")}<span>Page ${pageIndex + 1} of ${pages}</span>${button(pageIndex + 1, "Next")}${button(pages - 1, "Last")}`;
    $("#catalog-sentinel").classList.add("hidden");
  } else {
    const hasMore = state.visibleCount < state.visibleItems.length
      || (usesPaginatedCatalog() && state.visibleItems.length < state.catalogTotal);
    $("#catalog-pagination").innerHTML = `<span>Showing ${state.visibleCount} of ${totalListed}</span>${hasMore ? '<button type="button" class="small-button" id="catalog-load-more">Load 30 more</button>' : ""}`;
    $("#catalog-sentinel").classList.toggle("hidden", !hasMore);
  }
  $$("#catalog-grid img").slice(-page.length).forEach((image) => image.addEventListener("error", () => image.remove(), { once: true }));
}

function displayTitle(value) {
  return String(value || "")
    .replace(/^\s*(?:\[[^\]]*(?:live|hd)[^\]]*\]\s*)?(?:live\s*hd|hd\s*live)\s*[:|–—-]?\s*/i, "")
    .replace(/\s*[\[(]?\b(?:4k|uhd|fhd|hd|sd|720p|1080p|2160p)\b[\])]?\s*$/i, "")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^\((.*)\)$/, "$1");
}

async function fillTitleStage(item) {
  const stage = $("#title-stage");
  if (!stage) return;
  stage.classList.remove("hidden");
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
  const poster = $("#title-stage-poster");
  const posterUrl = /^https?:\/\//i.test(item.poster_url || "")
    ? item.poster_url
    : item.poster_url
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
  syncPlayerChrome(item);
  $("#player-title").textContent = displayTitle(item.title);
  const sectionLabel = isRadioItem(item) ? "RADIO" : item.content_type === "live" ? "LIVE TV" : item.content_type.toUpperCase();
  $("#player-category").textContent = `${sectionLabel}${item.country ? ` · ${item.country.toUpperCase()}` : ""}${item.category && item.content_type !== "live" ? ` · ${item.category}` : ""}`;
  if (item.content_type === "series") {
    const picked = await loadSeriesEpisodePicker(item);
    playSeason = picked.season;
    playEpisode = picked.episode;
    item.playSeason = playSeason;
    item.playEpisode = playEpisode;
  }
  const needsResolution = !itemHasPlayableServers(item)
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
    timeLabel.textContent = `${formatPlayerClock(timeline.current)} / ${formatPlayerClock(timeline.duration)}`;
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
  });
  video.addEventListener("waiting", () => {
    if (video.videoWidth && video.videoHeight) setBufferingHint(video, true);
  });
  return video;
}

function playTranscoded(item, index, screen, video, server, videoOnly = false) {
  if (!server.transcodeUrl) {
    item.compatibilityPlaybackFailed = true;
    playNextServer(item, index, screen);
    return;
  }
  const withQuery = (key, value) =>
    `${server.transcodeUrl}${server.transcodeUrl.includes("?") ? "&" : "?"}${key}=${value}`;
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
    const frame = document.createElement("iframe");
    frame.src = server.url;
    frame.title = `${item.title} - ${server.name}`;
    frame.allow = "autoplay; fullscreen; picture-in-picture";
    frame.allowFullscreen = true;
    frame.referrerPolicy = "no-referrer";
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-presentation");
    screen.append(frame);
    setPlayerFormat("EMBED");
    return;
  }
  let video = createPlayerVideo(screen, item, server, format);
  if (server.directUrl) {
    const directTimer = setTimeout(() => {
      if (!video.videoWidth || !video.videoHeight) {
        video.pause();
        video.removeAttribute("src");
        video.load();
        playTranscoded(item, index, screen, createPlayerVideo(screen, item, server, "CONVERTING"), server);
      }
    }, 10000);
    activePlaybackCleanup = () => clearTimeout(directTimer);
    video.addEventListener("loadedmetadata", () => {
      if (video.videoWidth && video.videoHeight) {
        clearTimeout(directTimer);
        $("#player-loading").classList.add("hidden");
      }
    });
    video.addEventListener("error", () => {
      clearTimeout(directTimer);
      stopActivePlayback();
      video.remove();
      playTranscoded(item, index, screen, createPlayerVideo(screen, item, server, "CONVERTING"), server);
    }, { once: true });
    video.src = server.directUrl;
    playVideo(video);
    return;
  }
  if (server.dashUrl) {
    playTranscoded(item, index, screen, video, server);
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
    };
    const startHls = () => {
      if (window.Hls && window.Hls.isSupported()) {
        const isLive = item.content_type === "live" || isRadioItem(item);
        const hls = new window.Hls({
          enableWorker: true,
          lowLatencyMode: isLive,
          liveSyncDurationCount: isLive ? 3 : undefined,
          liveMaxLatencyDurationCount: isLive ? 8 : undefined,
          maxLiveSyncPlaybackRate: isLive ? 1.08 : 1,
          maxBufferLength: isLive ? 24 : 90,
          maxMaxBufferLength: isLive ? 40 : 180,
          backBufferLength: isLive ? 12 : 60,
          capLevelToPlayerSize: true,
        });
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
        };
        activePlaybackCleanup.seekToLiveEdge = () => {
          if (hls.liveSyncPosition !== null && Number.isFinite(hls.liveSyncPosition)) video.currentTime = hls.liveSyncPosition;
          else seekToLiveEdge(video);
        };
        hls.loadSource(server.proxyUrl);
        hls.attachMedia(video);
        hls.on(window.Hls.Events.MANIFEST_PARSED, () => playVideo(video));
        video.addEventListener("playing", () => {
          clearTimeout(stallTimer);
          item.videoCodecUnsupported = false;
        }, { once: true });
        video.addEventListener("error", tryTranscode, { once: true });
        hls.on(window.Hls.Events.ERROR, (_event, data) => {
          if (data && data.fatal) {
            if (data.details === "manifestIncompatibleCodecsError") item.videoCodecUnsupported = true;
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

function navigate(view, updateUrl = true) {
  if (view === "admin" && state.bootstrap?.user?.role !== "admin") {
    showToast("Admin access required.");
    return;
  }
  const desiredPath = view === "admin" ? "/admin" : "/home";
  if (updateUrl && window.location.pathname !== desiredPath) {
    window.history.pushState({ ovaraRoute: desiredPath }, "", desiredPath);
  }
  const previousView = state.view;
  state.view = view;
  if (previousView !== view) {
    if (previousView === "radio" && view !== "radio") stopRadioPlayback();
    state.catalogPage = 0;
    if (["movies", "series"].includes(previousView) || ["movies", "series"].includes(view)) {
      state.shelfShift = 1;
    }
  }
  const panel = ["live", "movies", "series", "radio", "my-list"].includes(view) ? "home" : view;
  const catalogView = ["live", "movies", "series", "radio"].includes(view);
  $$(".view").forEach((section) => section.classList.toggle("active", section.id === `view-${panel}`));
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  $(".catalog-toolbar")?.classList.toggle("hidden", !catalogView);
  if (view === "movies" || view === "series") {
    state.category = state.category || "";
  }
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
  const planLabels = { weekly: "/ week", monthly: "/ month", yearly: "/ year" };
  const planData = Object.entries(state.bootstrap?.plans || {}).map(([key, local]) => ({
    key,
    label: local.label,
    price: `${Number(local.amount).toLocaleString()} ${local.currency}`,
    period: planLabels[key] || "",
    seats: local.seats || 4,
    note: `${local.seats || 4} devices included.`,
  }));
  const subscription = account?.subscription || state.bootstrap?.subscription;
  const active = Boolean(subscription?.active)
    || (subscription?.status === "active" && new Date(subscription.expires_at) > new Date());
  $("#current-plan").className = active ? "current-plan active-plan" : "current-plan";
  $("#current-plan").textContent = active
    ? `Active ${planData.find((plan) => plan.key === subscription.plan_key)?.label || ""} plan · renews or ends ${formatDate(subscription.expires_at)}`
    : subscription?.expires_at
      ? "Your subscription has expired. Choose a plan to renew access."
      : state.bootstrap.user ? "No active plan. Choose a plan to start secure checkout." : "Device account is being set up.";
  $("#plans-grid").innerHTML = planData.map((plan, index) => `
    <article class="plan-card ${index === 1 ? "featured" : ""}">
      <div class="plan-label">${escapeHTML(plan.label)}</div><div class="plan-price">${escapeHTML(plan.price)}<small> ${escapeHTML(plan.period)}</small></div>
      <p class="plan-note">${plan.note}</p>
      <button class="button ${index === 1 ? "button-primary" : "button-quiet"}" data-subscribe="${plan.key}">${active ? "Renew plan" : "Choose plan"}<b>→</b></button>
    </article>`).join("");
  $$("[data-subscribe]").forEach((button) => button.addEventListener("click", () => subscribe(button.dataset.subscribe)));
  const devices = account?.devices || state.bootstrap?.devices || [];
  const pairingCode = account?.pairing_code || state.bootstrap?.pairing_code || "";
  const deviceHost = $("#device-share");
  if (deviceHost) {
    deviceHost.innerHTML = state.bootstrap?.user?.role === "admin" ? "" : `
      <h2>Devices</h2>
      <p>${devices.length} device${devices.length === 1 ? "" : "s"} connected · up to 4 devices per subscription</p>
      ${pairingCode && active ? `<p class="device-code">Share code <strong>${escapeHTML(pairingCode)}</strong></p>` : ""}
      ${devices.length ? `<ul class="device-list">${devices.map((device) => `<li><span>${escapeHTML(device.label || "Device")}</span><small>${escapeHTML(device.ip || "IP unavailable")} · last active ${escapeHTML(formatDate(device.last_seen))}</small></li>`).join("")}</ul>` : ""}
      <form id="device-pair-form" class="device-pair-form">
        <label for="device-pair-code">Join another device</label>
        <div><input id="device-pair-code" name="code" maxlength="16" autocomplete="off" placeholder="Enter the account's device code" required><button class="small-button" type="submit">Join</button></div>
        <p class="form-message" id="device-pair-message" aria-live="polite"></p>
      </form>`;
  }
  $("#invoice-area").innerHTML = "";
  if (account?.payments?.length) {
    $("#invoice-area").innerHTML = `<h3>Payment status</h3>${account.payments.map((payment) => `
      <div class="invoice-row"><span>${escapeHTML(planData.find((plan) => plan.key === payment.plan_key)?.label || payment.plan_key)} · ${formatDate(payment.created_at)}</span><span>${Number(payment.amount).toLocaleString()} ${escapeHTML(payment.currency)} · ${escapeHTML(payment.status)}</span></div>`).join("")}`;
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
    <p>NardoPay currently charges in the currency configured on the merchant account (TZS). All plans include up to 4 devices; renewal is manual.</p>
    <div class="price-book-scroll"><table><thead><tr><th>Plan</th><th>Checkout price</th><th>Devices</th></tr></thead>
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

async function pairDevice(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const message = $("#device-pair-message");
  message.textContent = "";
  try {
    await request("/api/device/pair", {
      method: "POST",
      body: JSON.stringify({ code: form.elements.code.value.trim() }),
    });
    await loadBootstrap();
    const account = await request("/api/account");
    renderPlans(account);
    showToast("This device is now linked to the subscription.");
  } catch (error) {
    message.textContent = error.message;
  }
}

async function subscribe(plan) {
  if (!state.bootstrap.user) {
    showToast("Your device account is still being set up. Please try again.");
    return;
  }
  try {
    const result = await request("/api/payments/nardopay/checkout", {
      method: "POST",
      body: JSON.stringify({ plan }),
    });
    if (!result.checkout_url) throw new Error("NardoPay did not return a checkout link.");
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
  const query = $("#admin-content-search").value.trim().toLowerCase();
  const allItems = state.bootstrap.content;
  const items = allItems.filter((item) => `${item.title} ${item.country} ${item.content_type}`.toLowerCase().includes(query));
  const visibleItems = items.slice(0, 50);
  $("#admin-content-count").textContent = `${items.length} matches of ${allItems.length} entries${items.length > visibleItems.length ? " · showing first 50" : ""}`;
  $("#admin-list").innerHTML = visibleItems.length ? visibleItems.map((item) => `
    <div class="admin-item"><div class="admin-item-title">${escapeHTML(displayTitle(item.title))}<small>${escapeHTML(item.country || "Country not provided")}</small></div>
      <div class="admin-item-status"><strong>${escapeHTML({ live: "Live channel", movie: "Movie", series: "Series" }[item.content_type] || "Title")}</strong>${item.enabled ? "Published" : "Hidden"} · ${item.servers.length} server${item.servers.length === 1 ? "" : "s"}</div>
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
    $("#fgcode-status").innerHTML = `${moviebox} · <strong>IPTV-org</strong> live TV only · ${status.host_allowlist.join(", ") || "publish only sources you may distribute"}`;
    void loadVodMetadataStatus();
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
      statusElement.textContent = "TMDB key not configured · add OVARA_TMDB_API_KEY to the server .env";
    } else if (status.running) {
      statusElement.textContent = `Classifying titles · ${status.pending} still pending`;
      setTimeout(loadVodMetadataStatus, 4000);
    } else if (status.last_error) {
      statusElement.textContent = `Metadata error: ${status.last_error}`;
    } else if (summary) {
      statusElement.textContent = `Last batch: ${summary.matched} matched, ${summary.unmatched} unmatched, ${summary.rejected} junk skipped · ${status.pending} pending`;
    } else {
      statusElement.textContent = `${status.verified} verified titles · ${status.pending} waiting`;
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

async function syncMoviebox() {
  const button = $("#moviebox-sync");
  if (!button) return;
  button.disabled = true;
  button.textContent = "Syncing…";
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
    button.textContent = "Sync MovieBox";
  }
}

async function syncVodMetadata() {
  const button = $("#vod-metadata-sync");
  if (!button) return;
  button.disabled = true;
  button.textContent = "Starting…";
  try {
    await request("/api/admin/catalog/metadata-sync", { method: "POST", body: "{}" });
    showToast("TMDB metadata classification started for up to 500 playable titles.");
    void loadVodMetadataStatus();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Classify Movies & Series";
  }
}

async function syncRadio() {
  const button = $("#radio-sync");
  if (!button) return;
  button.disabled = true;
  button.textContent = "Syncing…";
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
    button.textContent = "Sync Radio";
  }
}

async function syncFgcode() {
  const button = $("#fgcode-sync");
  button.disabled = true;
  button.textContent = "Syncing…";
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
    button.textContent = "Sync live TV";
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
      const plan = subscriber.plan_key ? ({ weekly: "Weekly", monthly: "Monthly", yearly: "Yearly" }[subscriber.plan_key] || subscriber.plan_key) : "—";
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

function openLinkEditor(id) {
  const item = id
    ? state.bootstrap.content.find((entry) => entry.id === id)
    : { title: "", content_type: "live", country: "", poster_url: "", enabled: 1, description: "", servers: [] };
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
  $("#identity-label").firstChild.textContent = isRegister ? "Email address" : "Email or username";
  identity.type = isRegister ? "email" : "text";
  identity.placeholder = isRegister ? "you@example.com" : "you@example.com or username";
  identity.autocomplete = isRegister ? "email" : "username";
  username.classList.toggle("hidden", !isRegister);
  $("#username-field input").required = isRegister;
  $("#remember-field").classList.toggle("hidden", isRegister);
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
    ? { email: identity, username: form.elements.username.value.trim(), password }
    : { identity, password, remember: form.elements.remember.checked };
  try {
    await request(isRegister ? "/api/auth/register" : "/api/auth/login", {
      method: "POST", body: JSON.stringify(body),
    });
    closeModal($("#auth-modal"));
    form.reset();
    setAuthMode("login");
    await loadBootstrap();
    showToast(isRegister ? "Device account created. Choose a plan to activate access." : "You’re signed in.");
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
    showToast("You’re signed out.");
  } catch (error) {
    showToast(error.message);
  }
}

function wireEvents() {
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
    }
  });
  $("#device-share")?.addEventListener("submit", (event) => {
    if (event.target.id === "device-pair-form") void pairDevice(event);
  });
  $("#expiry-banner")?.addEventListener("click", (event) => {
    if (event.target.closest("[data-renew-subscription]")) navigate("plan");
  });
  $("#catalog-pagination").addEventListener("click", (event) => {
    if (event.target.closest("#catalog-load-more")) void appendCatalogPage();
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
  $("#link-form").addEventListener("submit", saveLinks);
  $("#import-form").addEventListener("submit", importManifest);
  $("#import-manifest").addEventListener("click", () => showModal("import-modal"));
  $("#add-server").addEventListener("click", () => addLinkRow());
  $("#moviebox-sync")?.addEventListener("click", syncMoviebox);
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
    setViewSearchText(event.target.value);
    void renderCatalog();
  });
  $("#catalog-search-clear")?.addEventListener("click", () => {
    state.catalogPage = 0;
    setViewSearchText("");
    void renderCatalog();
    $("#catalog-search-input")?.focus();
  });
  $("#title-stage-close")?.addEventListener("click", () => {
    const modal = $("#player-modal");
    if (modal && !modal.classList.contains("hidden")) closeModal(modal);
    else {
      undockPlayer();
      $("#title-stage")?.classList.add("hidden");
    }
  });
  $("#recommendations-section")?.addEventListener("click", (event) => {
    const more = event.target.closest("[data-shelf-more]");
    if (more) {
      state.shelfShift = Math.min(500, (state.shelfShift || 1) + 1);
      void loadRecommendations(true);
      return;
    }
    const jump = event.target.closest("[data-shelf-jump]");
    if (jump) {
      const target = jump.dataset.shelfJump === "new"
        ? "#shelf-new"
        : jump.dataset.shelfJump === "trending"
          ? "#shelf-trending"
          : "#catalog-grid";
      document.querySelector(target)?.scrollIntoView({ behavior: "smooth", block: "start" });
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

async function startApp(pathname = window.location.pathname) {
  if (appStarted) return;
  appStarted = true;
  wireEvents();
  setAuthMode("login");
  $("#app-shell").inert = true;
  try {
    await loadBootstrap();
    if (!state.bootstrap.user) await ensureDeviceAccount();
    renderPlans();
    if (pathname === "/admin") {
      if (state.bootstrap.user?.role === "admin") {
        navigate("admin", false);
      } else {
        showModal("auth-modal");
      }
    }
  } catch (error) {
    $("#catalog-grid").innerHTML = `<div class="loading">Could not connect to the local API: ${escapeHTML(error.message)}</div>`;
  } finally {
    $("#app-shell").inert = false;
  }
  setInterval(renderSubscriptionStatus, 1000);
  setInterval(() => {
    if (!["movies", "series"].includes(state.view) || viewSearchText()) return;
    if (!$("#title-stage")?.classList.contains("hidden")) return;
    state.shelfShift = Math.min(500, (state.shelfShift || 1) + 1);
    void loadRecommendations(true);
  }, 8 * 60 * 1000);
}

function showRoute(pathname = window.location.pathname) {
  const route = pathname.replace(/\/+$/, "") || "/";
  const welcome = $("#welcome-screen");
  const appShell = $("#app-shell");
  if (route === "/") {
    welcome?.classList.remove("hidden");
    appShell?.classList.add("hidden");
    appShell.inert = true;
    return;
  }
  welcome?.classList.add("hidden");
  appShell?.classList.remove("hidden");
  appShell.inert = false;
  if (!appStarted) {
    void startApp(route);
    return;
  }
  if (route === "/admin") {
    if (state.bootstrap?.user?.role === "admin") navigate("admin", false);
    else showModal("auth-modal");
  } else {
    navigate("live", false);
  }
}

window.addEventListener("popstate", () => showRoute());
$("#continue-to-web")?.addEventListener("click", () => {
  if (window.location.pathname !== "/home") {
    window.history.pushState({ ovaraRoute: "/home" }, "", "/home");
  }
  $("#welcome-screen")?.classList.add("hidden");
  $("#app-shell")?.classList.remove("hidden");
  void startApp("/home");
});
$$("[data-apk]").forEach((link) => {
  const url = String(APK_DOWNLOADS[link.dataset.apk] || "").trim();
  const status = $("[data-apk-status]", link);
  if (url && /^https:\/\//i.test(url)) {
    link.href = url;
    link.removeAttribute("aria-disabled");
    link.setAttribute("download", "");
    if (status) status.textContent = "Download APK";
  } else {
    link.addEventListener("click", (event) => event.preventDefault());
  }
});
showRoute();
