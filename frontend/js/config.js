/**
 * Runtime API configuration.
 *
 * - Local development (`./run-local.sh`): leave API_BASE_URL empty ("") for same-origin requests.
 * - Render Static Site: `frontend/build-config.sh` overwrites this file at build time using the
 *   `API_BASE_URL` environment variable (e.g. "https://gurkhalabs-leadbot-api.onrender.com").
 */
window.__LEADBOT_CONFIG__ = {
  API_BASE_URL: "",
};
