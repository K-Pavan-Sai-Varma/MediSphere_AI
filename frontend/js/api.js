(() => {
  // Relative paths keep API calls on the same origin in local and hosted use.
  const API_BASE_URL = '';
  const TOKEN_KEY = 'medisphere_access_token';
  const MAX_PAGE_SIZE = 100;

  class ApiError extends Error {
    constructor(message, status = null) {
      super(message);
      this.name = 'MediSphereApiError';
      this.status = status;
      this.isNetworkError = status === null;
    }
  }

  function getToken() {
    try {
      return window.sessionStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  }

  function setToken(token) {
    window.sessionStorage.setItem(TOKEN_KEY, token);
  }

  function clearToken() {
    try {
      window.sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      // Continue to the logged-out page even if storage is unavailable.
    }
  }

  function request(path, options = {}, authenticated = true) {
    const headers = new Headers(options.headers || {});
    const token = authenticated ? getToken() : null;
    if (token) headers.set('Authorization', `Bearer ${token}`);

    return window.fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      cache: 'no-store',
      credentials: 'omit'
    });
  }

  function redirectToLogin(notice = 'session-expired') {
    clearToken();
    window.location.replace(`auth.html?mode=login&notice=${encodeURIComponent(notice)}`);
  }

  function userMessageForStatus(status) {
    const messages = {
      401: 'Your session has expired. Please sign in again.',
      404: 'This conversation is no longer available.',
      409: 'A response is already being generated in this conversation. Please wait and try again.',
      422: 'Please check your message or conversation title and try again.',
      429: 'The assistant is busy. Please wait a moment and try again.',
      502: 'The assistant could not provide a complete response. Your message was not saved.',
      503: 'The assistant is temporarily unavailable. Please try again later.',
      504: 'The assistant took too long to respond. Please try again.'
    };
    return messages[status] || 'We could not complete that request. Please try again.';
  }

  async function requestJson(path, options = {}) {
    let response;
    try {
      response = await request(path, options, true);
    } catch {
      throw new ApiError('Unable to connect to MediSphere AI. Check your connection and try again.');
    }

    if (response.status === 401) {
      redirectToLogin('session-expired');
      throw new ApiError(userMessageForStatus(401), 401);
    }
    if (response.status === 204) return null;

    let payload = null;
    try {
      payload = await response.json();
    } catch {
      if (response.ok) {
        throw new ApiError('The server returned an unexpected response.', response.status);
      }
      // Error bodies are deliberately not surfaced to users.
    }

    if (!response.ok) {
      throw new ApiError(userMessageForStatus(response.status), response.status);
    }
    return payload;
  }

  function queryPath(path, { limit = MAX_PAGE_SIZE, offset = 0 } = {}) {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return `${path}?${query.toString()}`;
  }

  function createConversation() {
    return requestJson('/api/v1/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    });
  }

  function listConversations({ limit = 50, offset = 0 } = {}) {
    return requestJson(queryPath('/api/v1/conversations', { limit, offset }));
  }

  async function listAllConversations() {
    const conversations = [];
    let offset = 0;
    while (true) {
      const page = await listConversations({ limit: MAX_PAGE_SIZE, offset });
      const items = Array.isArray(page?.conversations) ? page.conversations : [];
      conversations.push(...items);
      if (items.length < MAX_PAGE_SIZE) return conversations;
      offset += MAX_PAGE_SIZE;
    }
  }

  function getConversation(conversationId) {
    return requestJson(`/api/v1/conversations/${encodeURIComponent(conversationId)}`);
  }

  function renameConversation(conversationId, title) {
    return requestJson(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title })
    });
  }

  function deleteConversation(conversationId) {
    return requestJson(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'DELETE'
    });
  }

  function listMessages(conversationId, { limit = 50, offset = 0 } = {}) {
    const path = `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages`;
    return requestJson(queryPath(path, { limit, offset }));
  }

  async function listAllMessages(conversationId) {
    const messages = [];
    let offset = 0;
    while (true) {
      const page = await listMessages(conversationId, { limit: MAX_PAGE_SIZE, offset });
      const items = Array.isArray(page?.messages) ? page.messages : [];
      messages.push(...items);
      if (items.length < MAX_PAGE_SIZE) return messages;
      offset += MAX_PAGE_SIZE;
    }
  }

  function sendMessage(conversationId, content) {
    return requestJson(`/api/v1/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content })
    });
  }

  window.MediSphereAPI = Object.freeze({
    ApiError,
    request,
    requestJson,
    getToken,
    setToken,
    clearToken,
    redirectToLogin,
    createConversation,
    listConversations,
    listAllConversations,
    getConversation,
    renameConversation,
    deleteConversation,
    listMessages,
    listAllMessages,
    sendMessage
  });
})();
