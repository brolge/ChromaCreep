/**
 * Chroma Creep API client
 */
const API = {
  dataDir: null,

  async fetch(path, params = {}) {
    const url = new URL(path, window.location.origin);
    if (this.dataDir) url.searchParams.set('data_dir', this.dataDir);
    Object.entries(params).forEach(([k, v]) => url.searchParams.set(k, v));
    const res = await fetch(url);
    if (!res.ok) throw new Error(`API error: ${res.status}`);
    return res.json();
  },

  getServers() {
    return this.fetch('/api/servers');
  },

  getServer(id) {
    return this.fetch(`/api/servers/${id}`);
  },

  getMembers(serverId) {
    return this.fetch(`/api/servers/${serverId}/members`);
  },

  getMessages(serverId, channelId, offset = 0, limit = 50) {
    return this.fetch(`/api/servers/${serverId}/channels/${channelId}/messages`, { offset, limit });
  },

  search(serverId, query, limit = 50) {
    return this.fetch(`/api/servers/${serverId}/search`, { q: query, limit });
  },

  getUsernames(serverId) {
    return this.fetch(`/api/servers/${serverId}/usernames`);
  },

  getUserMessages(serverId, userId, offset = 0, limit = 100) {
    return this.fetch(`/api/servers/${serverId}/users/${userId}/messages`, { offset, limit });
  },

  getMemberProfile(serverId, userId) {
    return this.fetch(`/api/servers/${serverId}/members/${userId}`);
  },

  getMedia(serverId, offset = 0, limit = 40) {
    return this.fetch(`/api/servers/${serverId}/media`, { offset, limit });
  },

  mediaUrl(serverId, localPath) {
    if (!localPath) return null;
    const base = `/data/${serverId}/${localPath}`;
    if (this.dataDir) return `${base}?data_dir=${encodeURIComponent(this.dataDir)}`;
    return base;
  },
};
