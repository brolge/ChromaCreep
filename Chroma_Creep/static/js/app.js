/**
 * Chroma Creep — Discord-like Archive Viewer
 */
(function () {
  'use strict';

  // ── State ──────────────────────────────────────────────────────────────────
  const state = {
    serverId: null,
    server: null,
    channels: [],
    members: [],
    currentChannel: null,
    messages: [],
    messageOffset: -1,
    hasMore: false,
    loading: false,
    mediaOffset: 0,
    replyCache: {},
    usernames: [],
    userFilter: null,
    searchFilter: 'all',
    lastSearch: { users: [], messages: [], query: '' },
    nameHistory: null,
  };

  // ── DOM refs ───────────────────────────────────────────────────────────────
  const $ = (sel) => document.querySelector(sel);
  const welcome = $('#welcome-screen');
  const app = $('#app');
  const loadModal = $('#load-modal');
  const profileModal = $('#profile-modal');
  const galleryModal = $('#gallery-modal');
  const searchPanel = $('#search-panel');
  const nameHistoryModal = $('#name-history-modal');

  // ── Utilities ──────────────────────────────────────────────────────────────
  function escapeHtml(str) {
    if (!str) return '';
    return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function formatTimestamp(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    const now = new Date();
    const isToday = d.toDateString() === now.toDateString();
    const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    if (isToday) return `Today at ${time}`;
    const yesterday = new Date(now);
    yesterday.setDate(yesterday.getDate() - 1);
    if (d.toDateString() === yesterday.toDateString()) return `Yesterday at ${time}`;
    return d.toLocaleDateString([], { month: '2-digit', day: '2-digit', year: 'numeric' }) + ` ${time}`;
  }

  function avatarUrl(author) {
    if (!author) return null;
    if (author.avatar_local && state.serverId) {
      return API.mediaUrl(state.serverId, author.avatar_local);
    }
    return author.avatar_url;
  }

  function linkify(text) {
    if (!text) return '';
    const escaped = escapeHtml(text);
    return escaped.replace(
      /(https?:\/\/[^\s<]+)/g,
      '<a href="$1" target="_blank" rel="noopener">$1</a>'
    );
  }

  function channelIcon(type) {
    const icons = {
      text: '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M5.88657 21C5.57547 21 5.3399 20.7189 5.39427 20.4126L6.00001 17H2.59511C2.28449 17 2.04905 16.7198 2.10259 16.4136L2.27759 15.4136C2.31946 15.1746 2.52722 15 2.77011 15H6.35001L7.00001 11H4.59511C4.28449 11 4.04905 10.7198 4.10259 10.4136L4.27759 9.4136C4.31946 9.1746 4.52722 9 4.77011 9H7.45001L8.17001 4.76286C8.21961 4.45805 8.52666 4.25 8.8356 4.25H9.8356C10.0879 4.25 10.3023 4.4264 10.3488 4.67344L11.00001 9H15.00001L15.65001 4.76286C15.6996 4.45805 16.0067 4.25 16.3156 4.25H17.3156C17.5679 4.25 17.7823 4.4264 17.8288 4.67344L18.50001 9H21.2051C21.5157 9 21.7512 9.2802 21.6976 9.5864L21.5226 10.5864C21.4807 10.8254 21.273 11 21.0301 11H18.95001L18.30001 15H20.7051C21.0157 15 21.2512 15.2802 21.1976 15.5864L21.0226 16.5864C20.9807 16.8254 20.773 17 20.5301 17H17.75001L17.15001 20.4126C17.0956 20.7189 16.8601 21 16.549 21H15.549C15.2967 21 15.0823 20.8236 15.0358 20.5766L14.40001 17H10.40001L9.76427 20.4126C9.71789 20.7189 9.48232 21 9.17122 21H8.17122C7.91892 21 7.70449 20.8236 7.65811 20.5766L7.05001 17H3.53011C3.21949 17 2.98405 16.7198 3.03759 16.4136L3.21259 15.4136C3.25446 15.1746 3.46222 15 3.70511 15H6.50001L7.15001 11H4.20511C3.89449 11 3.65905 10.7198 3.71259 10.4136L3.88759 9.4136C3.92946 9.1746 4.13722 9 4.38011 9H7.20001L7.88657 5.0164C7.93618 4.71159 8.24322 4.50354 8.55216 4.50354H9.55216C9.80446 4.50354 10.0189 4.67994 10.0653 4.92698L10.70001 9H14.70001L15.3356 4.92698C15.382 4.67994 15.5964 4.50354 15.8487 4.50354H16.8487C17.1577 4.50354 17.4647 4.71159 17.5143 5.0164L18.20001 9H21.0301C21.273 9 21.0301 9.1746 21.5226 9.4136L21.6976 10.4136C21.7512 10.7198 21.5157 11 21.2051 11H18.40001L17.75001 15H20.5301C20.773 15 20.9807 15.1746 21.0226 15.4136L21.1976 16.4136C21.2512 16.7198 21.0157 17 20.7051 17H18.05001L17.45001 20.4126C17.4036 20.7189 17.168 21 16.857 21H15.857C15.6047 21 15.3902 20.8236 15.3438 20.5766L14.70001 17H10.70001L10.0564 20.5766C10.01 20.8236 9.79557 21 9.54327 21H8.54327C8.23217 21 7.9966 20.7189 7.95022 20.4126L7.35001 17H3.70511C3.46222 17 3.25446 16.8254 3.21259 16.5864L3.03759 15.5864C2.98405 15.2802 3.21949 15 3.53011 15H6.35001L6.00001 17H2.77011C2.52722 17 2.31946 16.8254 2.27759 16.5864L2.10259 15.5864C2.04905 15.2802 2.28449 15 2.59511 15H6.00001L5.39427 20.4126C5.3399 20.7189 5.57547 21 5.88657 21Z"/></svg>',
      voice: '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M12 3a1 1 0 0 0-1-1h-.06a1 1 0 0 0-.74.32L5.92 8H3a1 1 0 0 0-1 1v2a1 1 0 0 0 1 1h2.92l4.28 5.68a1 1 0 0 0 .74.32H11a1 1 0 0 0 1-1V3z"/></svg>',
      forum: '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M7 9h10v2H7V9zm0 4h7v2H7v-2z"/><path d="M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm0 2v12h16V6H4z"/></svg>',
    };
    const t = (type || '').toLowerCase();
    if (t.includes('voice')) return icons.voice;
    if (t.includes('forum')) return icons.forum;
    return icons.text;
  }

  function isTextChannel(type) {
    const t = (type || '').toLowerCase();
    return t.includes('text') || t.includes('forum') || t.includes('thread') || t.includes('news');
  }

  // ── Server loading ─────────────────────────────────────────────────────────
  async function showServerPicker() {
    loadModal.classList.remove('hidden');
    await refreshServerList();
  }

  async function refreshServerList() {
    const list = $('#server-list');
    list.innerHTML = '<p class="text-discord-muted text-sm">Loading…</p>';
    try {
      const data = await API.getServers();
      API.dataDir = data.data_dir;
      if (!data.servers.length) {
        list.innerHTML = '<p class="text-discord-muted text-sm">No archived servers found. Run the scraper first.</p>';
        return;
      }
      list.innerHTML = data.servers.map(s => `
        <div class="server-option" data-id="${s.id}">
          <div class="server-option-icon">
            ${s.icon_local
              ? `<img src="${API.mediaUrl(s.id, s.icon_local)}" alt="">`
              : (s.icon_url ? `<img src="${s.icon_url}" alt="">` : s.name[0])}
          </div>
          <div>
            <div class="text-white font-medium">${escapeHtml(s.name)}</div>
            <div class="text-discord-muted text-xs">${s.member_count || 0} members</div>
          </div>
        </div>
      `).join('');

      list.querySelectorAll('.server-option').forEach(el => {
        el.addEventListener('click', () => loadServer(el.dataset.id));
      });
    } catch (e) {
      list.innerHTML = `<p class="text-red-400 text-sm">Cannot reach viewer server.<br><br>Make sure you ran:<br><code>python app.py</code><br>then open <b>http://localhost:5000</b><br><br>Error: ${escapeHtml(e.message)}</p>`;
    }
  }

  async function loadServer(serverId) {
    loadModal.classList.add('hidden');
    state.serverId = serverId;
    state.messages = [];
    state.messageOffset = 0;

    try {
      const [serverData, membersData, usernamesData] = await Promise.all([
        API.getServer(serverId),
        API.getMembers(serverId),
        API.getUsernames(serverId).catch(() => ({ users: [] })),
      ]);

      state.server = serverData.server;
      state.channels = serverData.channels;
      state.nameHistory = serverData.name_history || null;
      state.members = membersData.members;
      state.usernames = usernamesData.users || [];

      const existingIds = new Set(state.members.map(m => String(m.id)));
      for (const u of state.usernames) {
        if (!existingIds.has(String(u.id))) {
          state.members.push(u);
          existingIds.add(String(u.id));
        }
      }
      state.members.sort((a, b) =>
        (a.display_name || a.username || '').localeCompare(b.display_name || b.username || '')
      );

      welcome.classList.add('hidden');
      app.classList.remove('hidden');

      renderServerHeader();
      renderChannels();
      renderMembers();

      const firstText = state.channels.find(c => isTextChannel(c.type));
      if (firstText) selectChannel(firstText.id);
    } catch (e) {
      alert('Failed to load server: ' + e.message);
    }
  }

  function renderServerHeader() {
    const s = state.server;
    const nameEl = $('#server-name');
    const changes = state.nameHistory?.change_count || s.name_change_count || 0;
    nameEl.textContent = s.name;
    if (changes > 0) {
      nameEl.innerHTML = `${escapeHtml(s.name)}<span class="name-history-badge" title="${changes} name change(s)">${changes}</span>`;
    }
    $('#member-count-badge').textContent = `${s.member_count || state.members.length} members`;

    const iconImg = $('#server-icon-img');
    const iconLetter = $('#server-icon-letter');
    const iconUrl = s.icon_local ? API.mediaUrl(state.serverId, s.icon_local) : s.icon_url;
    if (iconUrl) {
      iconImg.src = iconUrl;
      iconImg.classList.remove('hidden');
      iconLetter.classList.add('hidden');
    } else {
      iconImg.classList.add('hidden');
      iconLetter.classList.remove('hidden');
      iconLetter.textContent = s.name[0];
    }
  }

  function renderChannels() {
    const list = $('#channel-list');
    const catChannels = state.channels.filter(c => (c.type || '').toLowerCase().includes('category'));
    let html = '';

    catChannels.sort((a, b) => a.position - b.position).forEach(cat => {
      const children = state.channels
        .filter(c => c.parent_id === cat.id)
        .sort((a, b) => a.position - b.position);
      if (!children.length) return;
      html += `<div class="channel-category">${escapeHtml(cat.name)}</div>`;
      children.forEach(ch => { html += channelItemHtml(ch); });
    });

    const uncat = state.channels
      .filter(c => !c.parent_id && !(c.type || '').toLowerCase().includes('category'))
      .sort((a, b) => a.position - b.position);
    if (uncat.length) {
      if (catChannels.length) html += `<div class="channel-category">Channels</div>`;
      uncat.forEach(ch => { html += channelItemHtml(ch); });
    }

    list.innerHTML = html;
    list.querySelectorAll('.channel-item').forEach(el => {
      el.addEventListener('click', () => selectChannel(el.dataset.id));
    });
  }

  function channelItemHtml(ch) {
    const active = state.currentChannel === ch.id ? ' active' : '';
    return `<div class="channel-item${active}" data-id="${ch.id}">
      ${channelIcon(ch.type)}
      <span class="truncate">${escapeHtml(ch.name)}</span>
    </div>`;
  }

  function renderMembers() {
    const list = $('#member-list');
    const roles = state.server?.roles || [];
    const roleMap = {};
    roles.forEach(r => { roleMap[r.id] = r; });

    // Group by top role
    const grouped = { online: [], offline: [] };
    state.members.forEach(m => {
      grouped.offline.push(m);
    });

    let html = `<div class="member-role-header">Members — ${state.members.length}</div>`;
    state.members.forEach(m => {
      html += memberItemHtml(m);
    });
    list.innerHTML = html;

    list.querySelectorAll('.member-item').forEach(el => {
      el.addEventListener('click', () => showProfile(el.dataset.id));
      el.addEventListener('dblclick', () => showUserMessages(el.dataset.id));
    });
  }

  function memberItemHtml(m) {
    const name = m.display_name || m.username;
    const av = avatarUrl(m);
    const color = m.roles?.[0] ? `#${(m.roles[0].color || 0).toString(16).padStart(6, '0')}` : 'var(--discord-muted)';
    return `<div class="member-item" data-id="${m.id}">
      ${av
        ? `<img class="member-avatar" src="${av}" alt="">`
        : `<div class="member-avatar-placeholder">${name[0]}</div>`}
      <span class="member-name" style="color:${color}">${escapeHtml(name)}</span>
    </div>`;
  }

  // ── Messages ───────────────────────────────────────────────────────────────
  async function selectChannel(channelId) {
    const ch = state.channels.find(c => c.id === channelId);
    if (!ch) return;

    state.userFilter = null;
    $('#user-filter-banner')?.classList.add('hidden');
    closeSearch();

    state.currentChannel = channelId;
    state.messages = [];
    state.messageOffset = -1;
    state.replyCache = {};

    $('#channel-name').textContent = ch.name;
    document.querySelectorAll('.channel-item').forEach(el => {
      el.classList.toggle('active', el.dataset.id === channelId);
    });

    $('#messages-list').innerHTML = '<p class="text-discord-muted text-center py-8">Loading messages…</p>';
    await loadMessages(true);
  }

  async function loadMessages(reset = false) {
    if (state.loading) return;
    state.loading = true;

    let offset = state.messageOffset;
    if (!reset && offset > 0) {
      offset = Math.max(0, offset - 50);
    }

    try {
      const data = await API.getMessages(state.serverId, state.currentChannel, offset, 50);
      if (reset) {
        state.messages = data.messages;
        state.messageOffset = data.offset;
      } else {
        state.messages = [...data.messages, ...state.messages];
        state.messageOffset = data.offset;
      }
      state.hasMore = data.has_more;

      renderMessages();
      $('#load-more').classList.toggle('hidden', !state.hasMore);

      if (reset) {
        const container = $('#messages-container');
        container.scrollTop = container.scrollHeight;
      }
    } catch (e) {
      $('#messages-list').innerHTML = `<p class="text-red-400 text-center py-8">${e.message}</p>`;
    } finally {
      state.loading = false;
    }
  }

  function renderMessages() {
    const list = $('#messages-list');
    if (!state.messages.length) {
      list.innerHTML = '<p class="text-discord-muted text-center py-8">No messages in this channel.</p>';
      return;
    }

    let html = '';
    let lastAuthor = null;
    let lastTime = null;

    state.messages.forEach((msg, i) => {
      const author = msg.author;
      const authorId = author?.id;
      const created = new Date(msg.created_at);
      const compact = lastAuthor === authorId &&
        lastTime && (created - lastTime) < 7 * 60 * 1000;

      html += renderMessage(msg, compact);
      if (!compact) {
        lastAuthor = authorId;
        lastTime = created;
      }
    });

    list.innerHTML = html;
    bindMessageEvents();
  }

  function renderMessage(msg, compact) {
    const author = msg.author || { username: 'Unknown', id: '0' };
    const name = author.display_name || author.username;
    const av = avatarUrl(author);
    const cls = compact ? 'message-group compact' : 'message-group';

    let html = `<div class="${cls}" data-id="${msg.id}">`;

    if (!compact) {
      if (av) {
        html += `<img class="message-avatar" src="${av}" alt="" data-user="${author.id}">`;
      } else {
        html += `<div class="message-avatar-placeholder" data-user="${author.id}">${name[0]}</div>`;
      }
    }

    html += '<div class="message-body">';
    if (!compact) {
      html += `<div class="message-header">
        <span class="message-author" data-user="${author.id}">${escapeHtml(name)}</span>
        <span class="message-timestamp">${formatTimestamp(msg.created_at)}</span>
      </div>`;
    }

    if (msg.reply_to) {
      html += `<div class="message-reply" data-reply="${msg.reply_to.id}">
        <div class="message-reply-bar"></div>
        <span class="message-reply-author">Replying to message</span>
      </div>`;
    }

    if (msg.content) {
      html += `<div class="message-content">${linkify(msg.content)}</div>`;
    }

    (msg.attachments || []).forEach(att => {
      html += renderAttachment(att);
    });

    (msg.embeds || []).forEach(embed => {
      html += renderEmbed(embed);
    });

    if (msg.reactions?.length) {
      html += '<div class="message-reactions">';
      msg.reactions.forEach(r => {
        html += `<span class="reaction-pill">${r.emoji} ${r.count}</span>`;
      });
      html += '</div>';
    }

    html += '</div></div>';
    return html;
  }

  function renderAttachment(att) {
    const local = att.local_path ? API.mediaUrl(state.serverId, att.local_path) : null;
    const url = local || att.url;
    const ct = att.content_type || '';

    if (ct.startsWith('image/') || /\.(png|jpg|jpeg|gif|webp)$/i.test(att.filename)) {
      return `<div class="message-attachment"><img src="${url}" alt="${escapeHtml(att.filename)}" loading="lazy"></div>`;
    }
    if (ct.startsWith('video/') || /\.(mp4|webm|mov)$/i.test(att.filename)) {
      return `<div class="message-attachment"><video src="${url}" controls preload="metadata"></video></div>`;
    }
    return `<div class="message-file">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="var(--discord-muted)"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zm4 18H6V4h7v5h5v11z"/></svg>
      <a href="${url}" target="_blank" class="text-discord-link">${escapeHtml(att.filename)}</a>
    </div>`;
  }

  function renderEmbed(embed) {
    const color = embed.color ? `#${embed.color.toString(16).padStart(6, '0')}` : 'var(--discord-blurple)';
    let html = `<div class="message-embed" style="border-left-color:${color}">`;
    if (embed.author?.name) {
      html += `<div class="text-xs text-discord-muted">${escapeHtml(embed.author.name)}</div>`;
    }
    if (embed.title) {
      html += embed.url
        ? `<div class="embed-title"><a href="${embed.url}">${escapeHtml(embed.title)}</a></div>`
        : `<div class="embed-title">${escapeHtml(embed.title)}</div>`;
    }
    if (embed.description) {
      html += `<div class="embed-description">${linkify(embed.description)}</div>`;
    }
    if (embed.thumbnail) {
      const thumb = embed.thumbnail_local
        ? API.mediaUrl(state.serverId, embed.thumbnail_local)
        : embed.thumbnail;
      html += `<img class="embed-thumbnail" src="${thumb}" loading="lazy">`;
    }
    if (embed.image) {
      const img = embed.image_local
        ? API.mediaUrl(state.serverId, embed.image_local)
        : embed.image;
      html += `<img class="embed-image" src="${img}" loading="lazy">`;
    }
    html += '</div>';
    return html;
  }

  function bindMessageEvents() {
    document.querySelectorAll('[data-user]').forEach(el => {
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        showProfile(el.dataset.user);
      });
    });
  }

  function clearUserFilter() {
    state.userFilter = null;
    $('#user-filter-banner')?.classList.add('hidden');
    const firstText = state.channels.find(c => isTextChannel(c.type));
    if (firstText) selectChannel(firstText.id);
  }

  function closeSearch() {
    searchPanel?.classList.add('hidden');
    const input = $('#search-input');
    if (input) input.value = '';
    state.lastSearch = { users: [], messages: [], query: '' };
  }

  function channelName(channelId) {
    const ch = state.channels.find(c => String(c.id) === String(channelId));
    return ch ? `#${ch.name}` : `#${channelId}`;
  }

  function renderSearchResults() {
    const box = $('#search-results');
    if (!box) return;

    const { users, messages, query } = state.lastSearch;
    const filter = state.searchFilter;
    const showUsers = filter === 'all' || filter === 'users';
    const showMsgs = filter === 'all' || filter === 'messages';

    const filteredUsers = showUsers ? users : [];
    const filteredMsgs = showMsgs ? messages : [];

    if (!filteredUsers.length && !filteredMsgs.length) {
      box.innerHTML = `<div class="search-empty">No results for "<b>${escapeHtml(query)}</b>"</div>`;
      return;
    }

    let html = '';

    if (filteredUsers.length) {
      html += `<div class="search-section-title">Users (${filteredUsers.length})</div>`;
      html += filteredUsers.map(u => {
        const name = u.display_name || u.username;
        const avHtml = u.avatar_url
          ? `<img src="${escapeHtml(u.avatar_url)}" alt="">`
          : escapeHtml(name[0]);
        const count = u.message_count ? `${u.message_count} messages` : 'View messages';
        return `<div class="search-user-item" data-user-id="${u.id}">
          <div class="search-user-avatar">${avHtml}</div>
          <div>
            <div class="search-user-name">${escapeHtml(name)}</div>
            <div class="search-user-meta">@${escapeHtml(u.username)} · ${count}</div>
          </div>
        </div>`;
      }).join('');
    }

    if (filteredMsgs.length) {
      html += `<div class="search-section-title">Messages (${filteredMsgs.length})</div>`;
      html += filteredMsgs.map(r => {
        const name = r.author?.display_name || r.author?.username || 'Unknown';
        return `<div class="search-result-item" data-channel="${r.channel_id}">
          <span class="text-white font-medium">${escapeHtml(name)}</span>
          <span class="text-discord-muted text-xs ml-2">${formatTimestamp(r.created_at)}</span>
          <div class="text-sm text-discord-text truncate">${escapeHtml(r.content || '(attachment)')}</div>
          <div class="search-result-channel">${escapeHtml(channelName(r.channel_id))}</div>
        </div>`;
      }).join('');
    }

    box.innerHTML = html;

    box.querySelectorAll('.search-user-item').forEach(el => {
      el.addEventListener('click', () => {
        closeSearch();
        showUserMessages(el.dataset.userId);
      });
    });
    box.querySelectorAll('.search-result-item').forEach(el => {
      el.addEventListener('click', () => {
        closeSearch();
        selectChannel(el.dataset.channel);
      });
    });
  }

  async function showUserMessages(userId) {
    if (!state.serverId || !userId) return;
    state.userFilter = userId;
    state.currentChannel = null;
    state.messages = [];
    document.querySelectorAll('.channel-item').forEach(el => el.classList.remove('active'));
    searchPanel?.classList.add('hidden');
    $('#load-more')?.classList.add('hidden');
    $('#messages-list').innerHTML = '<p class="text-discord-muted text-center py-8">Loading user messages…</p>';

    try {
      const data = await API.getUserMessages(state.serverId, userId, 0, 500);
      const pool = state.usernames.length ? state.usernames : state.members;
      const author = data.author || pool.find(u => String(u.id) === String(userId)) || {};
      const name = author.display_name || author.username || 'User';
      const uname = author.username || 'unknown';

      $('#channel-name').textContent = `Messages from ${name}`;
      $('#user-filter-banner')?.classList.remove('hidden');
      $('#user-filter-label').textContent = `Showing ${data.total} message${data.total === 1 ? '' : 's'} from ${name} (@${uname})`;

      renderUserMessages(data.messages);
      profileModal?.classList.add('hidden');
    } catch (e) {
      $('#messages-list').innerHTML = `<p class="text-red-400 text-center py-8">${escapeHtml(e.message)}</p>`;
    }
  }

  function renderUserMessages(messages) {
    const list = $('#messages-list');
    if (!messages.length) {
      list.innerHTML = '<p class="text-discord-muted text-center py-8">No messages from this user.</p>';
      return;
    }

    let html = '';
    let lastChannel = null;
    messages.forEach(msg => {
      const ch = state.channels.find(c => String(c.id) === String(msg.channel_id));
      const chName = ch ? ch.name : `channel-${msg.channel_id}`;
      if (String(msg.channel_id) !== String(lastChannel)) {
        html += `<div class="user-msg-channel" data-goto-channel="${msg.channel_id}"># ${escapeHtml(chName)}</div>`;
        lastChannel = msg.channel_id;
      }
      html += renderMessage(msg, false);
    });

    list.innerHTML = html;
    bindMessageEvents();
    list.querySelectorAll('[data-goto-channel]').forEach(el => {
      el.addEventListener('click', () => {
        clearUserFilter();
        selectChannel(el.dataset.gotoChannel);
      });
    });
    $('#messages-container').scrollTop = 0;
  }

  function showNameHistory() {
    const hist = state.nameHistory;
    const content = $('#name-history-content');
    if (!hist || !hist.changes?.length) {
      content.innerHTML = `<p class="text-discord-muted text-sm">No name changes recorded yet.<br>Run an <b>update</b> archive daily to track renames.</p>`;
    } else {
      content.innerHTML = hist.changes.slice().reverse().map(ch => {
        if (ch.note === 'initial') {
          return `<div class="name-history-item">
            <div class="name-history-to">${escapeHtml(ch.to)}</div>
            <div class="name-history-date">First recorded · ${formatTimestamp(ch.detected_at)}</div>
          </div>`;
        }
        return `<div class="name-history-item rename">
          <div><span class="name-history-from">${escapeHtml(ch.from)}</span> → <span class="name-history-to">${escapeHtml(ch.to)}</span></div>
          <div class="name-history-date">Detected · ${formatTimestamp(ch.detected_at)}</div>
        </div>`;
      }).join('');
      if (hist.all_names?.length > 1) {
        content.innerHTML += `<p class="text-discord-muted text-xs mt-4 px-2">All names used: ${hist.all_names.map(n => escapeHtml(n)).join(', ')}</p>`;
      }
    }
    nameHistoryModal?.classList.remove('hidden');
  }

  // ── Profile ────────────────────────────────────────────────────────────────
  async function showProfile(userId) {
    let profile = state.members.find(m => m.id === userId);
    if (!profile) {
      try {
        const data = await API.getMemberProfile(state.serverId, userId);
        profile = data.profile;
      } catch {
        return;
      }
    }

    const name = profile.display_name || profile.username;
    const av = avatarUrl(profile);
    const banner = profile.banner_url || '';

    $('#profile-banner').style.backgroundImage = banner ? `url(${banner})` : '';
    $('#profile-content').innerHTML = `
      ${av
        ? `<img class="profile-avatar" src="${av}" alt="">`
        : `<div class="profile-avatar-placeholder">${name[0]}</div>`}
      <div class="profile-username">${escapeHtml(name)}</div>
      <div class="text-discord-muted text-sm">@${escapeHtml(profile.username)}</div>
      ${profile.joined_at ? `<div class="text-discord-muted text-sm mt-2">Joined ${formatTimestamp(profile.joined_at)}</div>` : ''}
      ${profile.roles?.length ? `<div class="mt-3">${profile.roles.map(r =>
        `<span class="profile-role" style="color:#${(r.color || 0).toString(16).padStart(6, '0')}">${escapeHtml(r.name)}</span>`
      ).join('')}</div>` : ''}
      ${profile.message_count ? `<div class="text-discord-muted text-sm mt-2">${profile.message_count} messages in archive</div>` : ''}
      <button id="btn-view-user-msgs" class="btn-primary mt-4 w-full">View all messages</button>
    `;
    profileModal.classList.remove('hidden');
    $('#btn-view-user-msgs')?.addEventListener('click', () => showUserMessages(userId));
  }

  async function doSearch(query) {
    if (!state.serverId) return;
    const q = query.trim();
    if (q.length < 2) {
      closeSearch();
      return;
    }

    searchPanel?.classList.remove('hidden');
    $('#search-results').innerHTML = '<div class="search-empty">Searching…</div>';

    try {
      const data = await API.search(state.serverId, q);
      state.lastSearch = {
        users: data.users || [],
        messages: data.messages || data.results || [],
        query: q,
      };
      renderSearchResults();
    } catch (e) {
      $('#search-results').innerHTML = `<div class="search-empty">Search failed: ${escapeHtml(e.message)}</div>`;
    }
  }

  // ── Media Gallery ────────────────────────────────────────────────────────────
  async function showGallery() {
    if (!state.serverId) return;
    galleryModal.classList.remove('hidden');
    state.mediaOffset = 0;
    $('#gallery-grid').innerHTML = '';
    await loadGalleryPage();
  }

  async function loadGalleryPage() {
    const data = await API.getMedia(state.serverId, state.mediaOffset, 40);
    const grid = $('#gallery-grid');

    data.media.forEach(item => {
      const url = item.local_path
        ? API.mediaUrl(state.serverId, item.local_path)
        : item.url;
      const isVideo = (item.content_type || '').startsWith('video/');
      const div = document.createElement('div');
      div.className = 'gallery-item';
      if (isVideo) {
        div.innerHTML = `<video src="${url}" preload="metadata"></video>`;
      } else {
        div.innerHTML = `<img src="${url}" alt="" loading="lazy">`;
      }
      div.addEventListener('click', () => window.open(url, '_blank'));
      grid.appendChild(div);
    });

    state.mediaOffset += data.media.length;
    $('#btn-load-more-media').classList.toggle('hidden', !data.has_more);
  }

  function bindClick(sel, handler) {
    const el = $(sel);
    if (el) el.addEventListener('click', handler);
  }

  function init() {
    bindClick('#btn-load-server', showServerPicker);
    bindClick('#btn-switch-server', showServerPicker);
    bindClick('#btn-close-modal', () => loadModal.classList.add('hidden'));
    bindClick('#btn-refresh-servers', refreshServerList);
    bindClick('#btn-close-profile', () => profileModal.classList.add('hidden'));
    bindClick('#btn-close-gallery', () => galleryModal.classList.add('hidden'));
    bindClick('#btn-gallery', showGallery);
    bindClick('#btn-load-more-media', loadGalleryPage);
    bindClick('#btn-load-more', () => loadMessages(false));
    bindClick('#btn-clear-user-filter', clearUserFilter);
    bindClick('#btn-close-search', closeSearch);
    bindClick('#btn-close-name-history', () => nameHistoryModal?.classList.add('hidden'));
    bindClick('#server-name', showNameHistory);

    document.querySelectorAll('.search-tab').forEach(tab => {
      tab.addEventListener('click', () => {
        document.querySelectorAll('.search-tab').forEach(t => t.classList.remove('active'));
        tab.classList.add('active');
        state.searchFilter = tab.dataset.filter;
        renderSearchResults();
      });
    });

    const searchInput = $('#search-input');
    if (searchInput) {
      let searchTimeout;
      searchInput.addEventListener('input', (e) => {
        clearTimeout(searchTimeout);
        const q = e.target.value.trim();
        if (q.length < 2) {
          closeSearch();
          return;
        }
        searchTimeout = setTimeout(() => doSearch(q), 250);
      });
      searchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') closeSearch();
        if (e.key === 'Enter') {
          e.preventDefault();
          clearTimeout(searchTimeout);
          doSearch(e.target.value);
        }
      });
    }

    const msgContainer = $('#messages-container');
    if (msgContainer) {
      msgContainer.addEventListener('scroll', (e) => {
        if (e.target.scrollTop < 100 && state.hasMore && !state.loading) {
          const prevHeight = e.target.scrollHeight;
          loadMessages(false).then(() => {
            const newHeight = e.target.scrollHeight;
            e.target.scrollTop = newHeight - prevHeight;
          });
        }
      });
    }

    [loadModal, profileModal, galleryModal, nameHistoryModal].forEach(modal => {
      if (!modal) return;
      modal.addEventListener('click', (e) => {
        if (e.target === modal) modal.classList.add('hidden');
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();
