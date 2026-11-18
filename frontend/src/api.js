// All calls are same-origin via relative /api paths. In production the ingress
// routes /api to the backend; in dev the Vite proxy does. Never an absolute URL.

async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    // Same-origin via the ingress, so the anonymous identity cookie rides along.
    // Without it every request would look like a brand-new visitor.
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body.detail) detail = body.detail;
    } catch {
      // keep the status text
    }
    throw new Error(detail);
  }
  return response.json();
}

export const getMovies = () => request("/movies");
export const getRecommendations = (limit = 20) => request(`/recommendations?limit=${limit}`);
export const rate = (movieId, score) =>
  request("/ratings", { method: "POST", body: JSON.stringify({ movie_id: movieId, score }) });
export const unrate = (movieId) => request(`/ratings/${movieId}`, { method: "DELETE" });
export const syncCatalogue = () => request("/sync", { method: "POST" });

export const sendChat = (message) =>
  request("/chat", { method: "POST", body: JSON.stringify({ message }) });
export const getChatSuggestions = () => request("/chat/suggestions");
export const getPastShowings = () => request("/movies/past");