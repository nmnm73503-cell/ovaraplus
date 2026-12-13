const state = {
  bootstrap: null,
  view: "live",
  country: "All",
  search: "",
  authMode: "login",
  activeContent: null,
  editingContent: null,
  category: "All",
  visibleItems: [],
  visibleCount: 0,
};

const CATALOG_PAGE_SIZE = 30;
let activePlaybackCleanup = null;
let vodSeekCleanup = null;
let favorites = new Set();

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const API_BASE = String(window.OVARA_CONFIG?.apiBase || "").replace(/\/$/, "");

function apiUrl(path) {
  if (!path.startsWith("/")) return path;
  return API_BASE ? `${API_BASE}${path}` : path;
}

function normalizePlaybackServers(servers) {
  const keys = ["url", "proxyUrl", "dashUrl", "directUrl", "transcodeUrl", "playlistUrl"];
  return (servers || []).map((server) => {
    const copy = { ...server };
    keys.forEach((key) => {
      if (typeof copy[key] === "string" && copy[key].startsWith("/api/")) copy[key] = apiUrl(copy[key]);
    });
    return copy;
  });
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
  if (["mp4", "m4v", "mov", "webm", "mkv", "ogv", "ts"].includes(ext)) return true;
  if (["m3u8", "m3u", "mpd"].includes(ext)) return true;
  const lower = url.toLowerCase();
  return lower.includes("/playlist") || lower.includes("/manifest") || lower.endsWith("/manifest");
}

function serverNeedsResolution(server) {
  if (!server || typeof server !== "object") return false;
  if (server.proxyUrl || server.directUrl || server.dashUrl) return false;
  if (server.source_url) return true;
  if (isDirectMediaUrl(server.url) || isDirectMediaUrl(server.stream_url)) return true;
  // Placeholder/empty server rows still need /api/.../play resolution.
  return !server.url && !server.stream_url;
}

function formatPlayerClock(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function syncPlayerChrome(item) {
  const isLive = item?.content_type === "live";
  const modal = $("#player-modal");
  modal?.querySelector(".player-modal")?.classList.toggle("vod-player", !isLive);
  const badge = $("#player-mode-badge");
  if (badge) {
    badge.innerHTML = isLive ? "<i></i> LIVE" : item?.content_type === "series" ? "SERIES" : "MOVIE";
    badge.classList.toggle("live-badge", isLive);
    badge.classList.toggle("vod-badge", !isLive);
  }
  $("#player-go-live")?.classList.toggle("hidden", !isLive);
  $("#player-seek-row")?.classList.toggle("hidden", isLive);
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
  $("#" + id).classList.remove("hidden");
  document.body.style.overflow = "hidden";
  const firstInput = $("#" + id + " input");
  if (firstInput) setTimeout(() => firstInput.focus(), 30);
}

function closeModal(backdrop) {
  if (backdrop.id === "player-modal") stopActivePlayback();
  backdrop.classList.add("hidden");
  if ($$(".modal-backdrop:not(.hidden)").length === 0) document.body.style.overflow = "";
}

async function loadBootstrap() {
  state.bootstrap = await request("/api/bootstrap");
  renderAccountState();
  renderNavigationCounts();
  renderFilters();
  renderCatalog();
  renderPlans();
  const isAdmin = state.bootstrap.user?.role === "admin";
  $$(".admin-only").forEach((item) => item.classList.toggle("hidden", !isAdmin));
  return state.bootstrap;
}

function renderAccountState() {
  const user = state.bootstrap?.user;
  $("#account-label").textContent = user ? (user.role === "admin" ? "Studio admin" : user.email) : "Sign in";
  $("#logout-button").classList.toggle("hidden", !user);
  $("#open-auth").textContent = user ? user.email : "Sign in";
}

function contentCounts() {
  const content = state.bootstrap?.content || [];
  const counts = state.bootstrap?.content_counts || {};
  return {
    live: counts.live ?? content.filter((item) => item.content_type === "live" && item.enabled !== 0).length,
    movie: counts.movie ?? content.filter((item) => item.content_type === "movie" && item.enabled !== 0).length,
    series: counts.series ?? content.filter((item) => item.content_type === "series" && item.enabled !== 0).length,
  };
}

function renderNavigationCounts() {
  const counts = contentCounts();
  $("#live-count").textContent = counts.live;
  $("#movie-count").textContent = counts.movie;
  $("#series-count").textContent = counts.series;
}

function renderFilters() {
  const liveItems = (state.bootstrap?.content || []).filter((item) => item.content_type === "live");
  const countries = [...new Set(liveItems.map((item) => item.country || "Unassigned"))].sort((a, b) => a.localeCompare(b));
  const filters = ["All countries", ...countries];
  const categoryItems = (state.bootstrap?.content || []).filter((item) =>
    state.view === "movies" ? item.content_type === "movie"
      : state.view === "series" ? item.content_type === "series" : false);
  const categories = [...new Set(categoryItems.map((item) => item.category || "Unclassified"))].sort((a, b) => a.localeCompare(b));
  const categoryFilters = ["All", ...categories];
  if (!filters.includes(state.country)) state.country = "All countries";
  if (!categoryFilters.includes(state.category)) state.category = "All";
  const useCategories = state.view === "movies" || state.view === "series";
  $("#country-browser").classList.toggle("hidden", !useCategories && state.view !== "live" && !state.search);
  $("#country-browser > span").textContent = useCategories ? "CATEGORY" : "COUNTRY";
  $("#filters").innerHTML = (useCategories ? categoryFilters : filters).map((filter) => {
    const active = useCategories ? state.category === filter : state.country === filter;
    const data = useCategories ? `data-category="${escapeHTML(filter)}"` : `data-country="${escapeHTML(filter)}"`;
    return `<button class="filter-button ${active ? "active" : ""}" ${data}>${escapeHTML(filter)}</button>`;
  }).join("");
  $$("[data-country]").forEach((button) => button.addEventListener("click", () => {
    state.country = button.dataset.country;
    renderFilters();
    renderCatalog();
  }));
  $$("[data-category]").forEach((button) => button.addEventListener("click", () => {
    state.category = button.dataset.category;
    renderFilters();
    renderCatalog();
  }));
}

function renderCatalog() {
  const allItems = (state.bootstrap?.content || []).filter((item) => item.enabled !== 0);
  const searching = Boolean(state.search.trim());
  const viewTypes = { live: ["live"], movies: ["movie"], series: ["series"] };
  const titles = {
    live: ["LIVE TELEVISION", "Live TV", "Browse channels and tune in live.", "channels"],
    movies: ["ON-DEMAND", "Movies", "Movies available in your catalog.", "movies"],
    series: ["ON-DEMAND", "Series", "Series available in your catalog.", "series"],
    "my-list": ["YOUR LIBRARY", "My List", "Titles you have saved for later.", "saved titles"],
  };
  const [eyebrow, title, description, countLabel] = searching
    ? ["SEARCH", "Search results", "Results from across your catalog.", "results"]
    : (titles[state.view] || titles.live);
  $("#catalog-eyebrow").textContent = eyebrow;
  $("#catalog-title").textContent = title;
  $("#catalog-description").textContent = description;
  let items = allItems.filter((item) => {
    const typeMatches = searching || state.view === "my-list"
      ? (!searching && state.view === "my-list" ? favorites.has(item.id) : true)
      : (viewTypes[state.view] || ["live"]).includes(item.content_type);
    const countryMatches = state.country === "All countries" || state.view !== "live" || (item.country || "Unassigned") === state.country;
    const categoryMatches = state.category === "All" || (state.view !== "movies" && state.view !== "series") || (item.category || "Unclassified") === state.category;
    const searchMatches = !searching || `${item.title} ${item.country} ${item.category} ${item.description}`.toLowerCase().includes(state.search.trim().toLowerCase());
    return typeMatches && countryMatches && categoryMatches && searchMatches;
  });
  $("#catalog-count").textContent = items.length;
  $("#catalog-count-label").textContent = countLabel;
  $("#country-browser").classList.toggle("hidden", state.view !== "live" && !searching);
  $("#catalog-grid").classList.toggle("hidden", items.length === 0);
  const empty = $("#empty-catalog");
  if (!items.length) {
    $("#catalog-grid").replaceChildren();
    $("#catalog-pagination").replaceChildren();
    $("#catalog-sentinel").classList.add("hidden");
    empty.classList.remove("hidden");
    const emptyTitle = searching ? "No matching titles" : state.view === "movies" ? "No movies in the catalog yet" : state.view === "series" ? "No series in the catalog yet" : state.view === "my-list" ? "Your list is empty" : "No channels in this country yet";
    const emptyText = searching
      ? "Try a different title, channel name, or country."
      : state.view === "my-list"
        ? "Save a channel, movie, or series with the heart button and it will appear here."
        : state.view === "live"
          ? "Choose another country or add authorized channels in the Studio."
          : "This catalog currently has no entries in this section. Add authorized titles in the Studio.";
    empty.innerHTML = `<strong>${escapeHTML(emptyTitle)}</strong>${escapeHTML(emptyText)}`;
    return;
  }
  empty.classList.add("hidden");
  state.visibleItems = items;
  state.visibleCount = 0;
  $("#catalog-grid").replaceChildren();
  appendCatalogPage();
}

function appendCatalogPage() {
  const grid = $("#catalog-grid");
  const page = state.visibleItems.slice(state.visibleCount, state.visibleCount + CATALOG_PAGE_SIZE);
  if (!page.length) return;
  grid.insertAdjacentHTML("beforeend", page.map((item) => {
    const poster = item.poster_url ? apiUrl(`/api/artwork/${encodeURIComponent(item.id)}`) : "";
    const titleText = displayTitle(item.title);
    const country = item.country || "Unassigned";
    const typeLabel = { live: "LIVE", movie: "MOVIE", series: "SERIES" }[item.content_type] || "TITLE";
    return `<article class="content-card" data-content-type="${escapeHTML(item.content_type)}">
      <button class="content-card-main" type="button" data-content-open="${escapeHTML(item.id)}" aria-label="Play ${escapeHTML(titleText)}">
        <div class="poster">${poster ? `<img src="${poster}" alt="${escapeHTML(titleText)}" loading="lazy" decoding="async" fetchpriority="low" referrerpolicy="no-referrer">` : ""}<span class="poster-type">${typeLabel}</span><strong class="poster-title">${escapeHTML(titleText)}</strong></div>
        <div class="card-meta"><span>${escapeHTML(country)}</span><span>${state.bootstrap.has_access ? "Play" : "Sign in"}</span></div>
      </button>
      <button type="button" class="card-favorite ${favorites.has(item.id) ? "active" : ""}" data-favorite-id="${escapeHTML(item.id)}" aria-label="${favorites.has(item.id) ? "Remove from" : "Add to"} My List">${favorites.has(item.id) ? "♥" : "♡"}</button>
    </article>`;
  }).join(""));
  state.visibleCount += page.length;
  const hasMore = state.visibleCount < state.visibleItems.length;
  $("#catalog-pagination").innerHTML = `<span>Showing ${state.visibleCount} of ${state.visibleItems.length}</span>${hasMore ? '<button type="button" class="small-button" id="catalog-load-more">Load 30 more</button>' : ""}`;
  $("#catalog-sentinel").classList.toggle("hidden", !hasMore);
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

async function openContent(id) {
  const item = state.bootstrap.content.find((entry) => entry.id === id);
  if (!item) return;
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
  const isLive = item.content_type === "live";
  const needsResolution = isLive || !item.servers.length || item.servers.some(serverNeedsResolution);
  if (needsResolution) {
    if (!isLive && !item.servers.length) {
      showToast("No authorized stream is attached to this title yet.");
      return;
    }
    try {
      const resolved = await request(`/api/content/${encodeURIComponent(item.id)}/play`);
      if (!resolved.servers?.length) {
        showToast("No playable server is currently available for this title.");
        return;
      }
      item.servers = normalizePlaybackServers(resolved.servers);
    } catch (error) {
      showToast(error.message);
      return;
    }
  }
  state.activeContent = item;
  syncPlayerChrome(item);
  $("#player-title").textContent = displayTitle(item.title);
  $("#player-category").textContent = `${item.content_type === "live" ? "LIVE TV" : item.content_type.toUpperCase()}${item.country ? ` · ${item.country.toUpperCase()}` : ""}`;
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
  soundButton.classList.toggle("hidden", videoOnly || !video.muted);
  soundButton.disabled = videoOnly;
}

function playVideo(video) {
  const playback = video.play();
  if (!playback?.catch) return;
  playback.catch((error) => {
    if (error.name === "NotAllowedError") {
      const loading = $("#player-loading");
      if ($(".sound-start-button", loading)) return;
      const prompt = document.createElement("button");
      prompt.type = "button";
      prompt.className = "sound-start-button";
      prompt.textContent = "Tap to start with sound";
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
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    const current = Number.isFinite(video.currentTime) ? video.currentTime : 0;
    if (!scrubbing && duration > 0) seek.value = String(Math.round((current / duration) * 1000));
    timeLabel.textContent = `${formatPlayerClock(current)} / ${formatPlayerClock(duration)}`;
  };
  const onSeekInput = () => {
    scrubbing = true;
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    if (duration > 0) {
      const next = (Number(seek.value) / 1000) * duration;
      timeLabel.textContent = `${formatPlayerClock(next)} / ${formatPlayerClock(duration)}`;
    }
  };
  const onSeekChange = () => {
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    if (duration > 0) video.currentTime = (Number(seek.value) / 1000) * duration;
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
  return () => {
    seek.removeEventListener("input", onSeekInput);
    seek.removeEventListener("change", onSeekChange);
    video.removeEventListener("timeupdate", paint);
    video.removeEventListener("loadedmetadata", paint);
    video.removeEventListener("durationchange", paint);
  };
}

function createPlayerVideo(screen, item, server, format) {
  const isLive = item.content_type === "live";
  const video = document.createElement("video");
  video.id = "player-video";
  video.autoplay = true;
  video.playsInline = true;
  const videoOnly = format === "VIDEO ONLY";
  video.muted = true;
  video.dataset.audioUnavailable = String(videoOnly);
  video.preload = "auto";
  video.setAttribute("aria-label", `${item.title} ${isLive ? "live stream" : "playback"}`);
  screen.insertBefore(video, $(".live-player-top", screen));
  $("#player-live-title").textContent = displayTitle(item.title);
  $("#player-loading").classList.remove("hidden");
  $("#player-loading").textContent = isLive ? "Connecting to live stream…" : "Loading video…";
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
  });
  video.addEventListener("pause", () => {
    playButton.textContent = "▶";
    playButton.setAttribute("aria-label", isLive ? "Resume stream" : "Play");
  });
  $("#player-go-live").onclick = () => seekToLiveEdge(video);
  $("#player-fullscreen").onclick = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else screen.requestFullscreen?.().catch(() => {});
  };
  if (vodSeekCleanup) vodSeekCleanup();
  vodSeekCleanup = isLive ? null : bindVodSeek(video);
  video.addEventListener("playing", () => $("#player-loading").classList.add("hidden"));
  video.addEventListener("canplay", () => {
    if (video.paused) playVideo(video);
  }, { once: true });
  video.addEventListener("waiting", () => {
    if (video.videoWidth && video.videoHeight) {
      $("#player-loading").textContent = isLive ? "Reconnecting to live signal…" : "Buffering…";
      $("#player-loading").classList.remove("hidden");
    }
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
          if (kind === "video" && video.buffered.length) {
            const end = video.buffered.end(video.buffered.length - 1);
            if (Number.isFinite(end) && end - video.currentTime > 8) video.currentTime = Math.max(0, end - 2);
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
        const isLive = item.content_type === "live";
        const hls = new window.Hls({
          enableWorker: true,
          lowLatencyMode: isLive,
          liveSyncDurationCount: isLive ? 3 : undefined,
          liveMaxLatencyDurationCount: isLive ? 8 : undefined,
          maxLiveSyncPlaybackRate: isLive ? 1.08 : 1,
          maxBufferLength: isLive ? 18 : 60,
          backBufferLength: isLive ? 8 : 30,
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

function navigate(view) {
  if (view === "admin" && state.bootstrap?.user?.role !== "admin") {
    showToast("Admin access required.");
    return;
  }
  state.view = view;
  const panel = ["live", "movies", "series", "my-list"].includes(view) ? "home" : view;
  $$(".view").forEach((section) => section.classList.toggle("active", section.id === `view-${panel}`));
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  renderFilters();
  renderCatalog();
  if (view === "plan") loadAccount();
  if (view === "admin") {
    loadAdminLinks();
    loadFgcodeStatus();
    loadAudit();
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderPlans(account = null) {
  const planData = [
    { key: "monthly", label: "Monthly", price: "$3", period: "/ month", note: "Flexible access, billed monthly." },
    { key: "six_months", label: "6 months", price: "$13", period: "/ 6 months", note: "A longer stay, one simple payment." },
    { key: "yearly", label: "Yearly", price: "$25", period: "/ year", note: "Our best value for the year." },
  ];
  const subscription = account?.subscription;
  const active = subscription?.status === "active" && new Date(subscription.expires_at) > new Date();
  $("#current-plan").className = active ? "current-plan active-plan" : "current-plan";
  $("#current-plan").textContent = active
    ? `Active ${planData.find((plan) => plan.key === subscription.plan_key)?.label || ""} plan · renews or ends ${formatDate(subscription.expires_at)}`
    : state.bootstrap.user ? "No active plan. Choose a demo plan below to preview access." : "Sign in to view your account or preview a plan.";
  $("#plans-grid").innerHTML = planData.map((plan, index) => `
    <article class="plan-card ${index === 1 ? "featured" : ""}">
      <div class="plan-label">${plan.label}</div><div class="plan-price">${plan.price}<small> ${plan.period}</small></div>
      <p class="plan-note">${plan.note}</p>
      <button class="button ${index === 1 ? "button-primary" : "button-quiet"}" data-subscribe="${plan.key}">${active ? "Extend demo plan" : "Choose plan"}<b>→</b></button>
    </article>`).join("");
  $$("[data-subscribe]").forEach((button) => button.addEventListener("click", () => subscribe(button.dataset.subscribe)));
  $("#invoice-area").innerHTML = "";
  if (account?.invoices?.length) {
    $("#invoice-area").innerHTML = `<h3>Invoice previews</h3>${account.invoices.map((invoice) => `
      <div class="invoice-row"><span>${escapeHTML(invoice.invoice_code)} · ${escapeHTML(planData.find((plan) => plan.key === invoice.plan_key)?.label || invoice.plan_key)} · ${formatDate(invoice.created_at)}</span><span>$${(invoice.amount_cents / 100).toFixed(2)} · ${escapeHTML(invoice.email_status)}</span></div>`).join("")}`;
  }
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

async function subscribe(plan) {
  if (!state.bootstrap.user) {
    showToast("Sign in before choosing a plan.");
    showModal("auth-modal");
    return;
  }
  const accepted = window.confirm("Demo only: this will create a sample subscription and invoice preview. No payment will be taken.");
  if (!accepted) return;
  try {
    const result = await request("/api/demo/subscribe", { method: "POST", body: JSON.stringify({ plan }) });
    await loadBootstrap();
    await loadAccount();
    showToast(`Demo plan enabled. Invoice ${result.invoice} is ready as a preview; no email was sent.`);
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
      ["Live channels", counts.live || 0],
      ["Movies", counts.movie || 0],
      ["Series", counts.series || 0],
      ["Total published", status.catalog_count || 0],
    ].map(([label, count]) => `<div class="catalog-metric"><strong>${count}</strong><span>${label}</span></div>`).join("");
    $("#fgcode-status").innerHTML = `<strong>IPTV-org playlist ready</strong> · Sync adds missing channels only · ${status.host_allowlist.join(", ") || "only publish sources you have permission to distribute"}`;
  } catch (error) {
    $("#fgcode-status").textContent = error.message;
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
    button.textContent = "Sync catalog";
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
      const plan = subscriber.plan_key ? ({ monthly: "Monthly", six_months: "6 months", yearly: "Yearly" }[subscriber.plan_key] || subscriber.plan_key) : "—";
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
  $("#test-account-button").classList.toggle("hidden", isRegister);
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
    showToast(isRegister ? "Account created. Choose a demo plan to preview access." : "You’re signed in.");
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
      renderCatalog();
    }
  });
  $("#catalog-pagination").addEventListener("click", (event) => {
    if (event.target.closest("#catalog-load-more")) appendCatalogPage();
  });
  const sentinel = $("#catalog-sentinel");
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) appendCatalogPage();
    }, { rootMargin: "400px" });
    observer.observe(sentinel);
  }
  $$("[data-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.view)));
  $("#open-auth").addEventListener("click", () => state.bootstrap.user ? navigate("plan") : showModal("auth-modal"));
  $("#account-chip").addEventListener("click", () => state.bootstrap.user ? navigate("plan") : showModal("auth-modal"));
  $("#logout-button").addEventListener("click", logout);
  $("#auth-form").addEventListener("submit", submitAuth);
  $("#test-account-button").addEventListener("click", () => {
    const form = $("#auth-form");
    form.elements.identity.value = "tester@ovaraplus.local";
    form.elements.password.value = "Test123456";
    form.elements.identity.focus();
  });
  $("#link-form").addEventListener("submit", saveLinks);
  $("#import-form").addEventListener("submit", importManifest);
  $("#import-manifest").addEventListener("click", () => showModal("import-modal"));
  $("#add-server").addEventListener("click", () => addLinkRow());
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
  $("#search-input").addEventListener("input", (event) => {
    state.search = event.target.value;
    $("#search-clear").classList.toggle("hidden", !state.search);
    if (state.search && !["live", "movies", "series", "my-list"].includes(state.view)) {
      navigate("live");
      return;
    }
    renderFilters();
    renderCatalog();
  });
  $("#search-clear").addEventListener("click", () => {
    $("#search-input").value = "";
    state.search = "";
    $("#search-clear").classList.add("hidden");
    renderFilters();
    renderCatalog();
    $("#search-input").focus();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") $$(".modal-backdrop:not(.hidden)").forEach(closeModal);
  });
}

async function start() {
  wireEvents();
  setAuthMode("login");
  $("#app-shell").inert = false;
  try {
    await loadBootstrap();
    renderPlans();
  } catch (error) {
    $("#catalog-grid").innerHTML = `<div class="loading">Could not connect to the local API: ${escapeHTML(error.message)}</div>`;
  }
}

start();
