const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const apiSource = fs.readFileSync(path.join(__dirname, '..', 'js', 'api.js'), 'utf8');

function loadApi(fetch, initialToken = 'test-token') {
  const values = new Map(initialToken ? [['medisphere_access_token', initialToken]] : []);
  const redirects = [];
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: (key) => values.delete(key)
  };
  const window = {
    sessionStorage: storage,
    fetch,
    location: { replace: (url) => redirects.push(url) }
  };
  vm.runInNewContext(apiSource, { window, Headers, URL, URLSearchParams, encodeURIComponent });
  return { api: window.MediSphereAPI, values, redirects, window };
}

function jsonResponse(payload, status = 200) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: async () => payload
  };
}

test('authenticated requests use same-origin paths, bearer header, and no credential cookies', async () => {
  let observed;
  const { api } = loadApi(async (url, options) => {
    observed = { url, options };
    return jsonResponse({ id: 7 });
  });

  await api.requestJson('/api/v1/users/me');

  assert.equal(observed.url, '/api/v1/users/me');
  assert.equal(observed.options.headers.get('Authorization'), 'Bearer test-token');
  assert.equal(observed.options.credentials, 'omit');
  assert.equal(observed.options.cache, 'no-store');
});

test('the API client uses tab-scoped session storage and can omit bearer auth for public calls', async () => {
  let observed;
  const { api } = loadApi(async (_url, options) => {
    observed = options;
    return jsonResponse({ ok: true });
  });

  await api.request('/api/v1/auth/login', { method: 'POST' }, false);

  assert.equal(observed.headers.has('Authorization'), false);
  assert.match(apiSource, /window\.sessionStorage/);
  assert.doesNotMatch(apiSource, /window\.localStorage/);
});

test('message sending posts only content and does not retry a failed request', async () => {
  let calls = 0;
  let observed;
  const { api } = loadApi(async (url, options) => {
    calls += 1;
    observed = { url, options };
    return jsonResponse({ detail: 'provider details must remain private' }, 502);
  });

  await assert.rejects(api.sendMessage(12, 'A sample question'), (error) => {
    assert.equal(error.status, 502);
    assert.doesNotMatch(error.message, /provider details/);
    return true;
  });

  assert.equal(calls, 1);
  assert.equal(observed.url, '/api/v1/conversations/12/messages');
  assert.equal(observed.options.method, 'POST');
  assert.deepEqual(JSON.parse(observed.options.body), { content: 'A sample question' });
});

test('conversation pagination fetches all bounded pages in order', async () => {
  const calls = [];
  const { api } = loadApi(async (url) => {
    calls.push(url);
    const offset = Number(new URL(url, 'http://same-origin.test').searchParams.get('offset'));
    const items = Array.from({ length: offset === 0 ? 100 : 2 }, (_, index) => ({ id: offset + index }));
    return jsonResponse({ conversations: items, limit: 100, offset });
  });

  const result = await api.listAllConversations();

  assert.equal(result.length, 102);
  assert.equal(new URL(calls[0], 'http://same-origin.test').searchParams.get('limit'), '100');
  assert.equal(new URL(calls[0], 'http://same-origin.test').searchParams.get('offset'), '0');
  assert.equal(new URL(calls[1], 'http://same-origin.test').searchParams.get('offset'), '100');
});

test('message history pagination fetches chronological pages without dropping records', async () => {
  const calls = [];
  const { api } = loadApi(async (url) => {
    calls.push(url);
    const offset = Number(new URL(url, 'http://same-origin.test').searchParams.get('offset'));
    const messages = Array.from({ length: offset === 0 ? 100 : 1 }, (_, index) => ({ id: offset + index }));
    return jsonResponse({ messages, limit: 100, offset });
  });

  const result = await api.listAllMessages(44);

  assert.equal(result.length, 101);
  assert.match(calls[0], /\/api\/v1\/conversations\/44\/messages\?/);
  assert.equal(new URL(calls[1], 'http://same-origin.test').searchParams.get('offset'), '100');
});

test('a successful 204 delete resolves to null without attempting to parse a body', async () => {
  let calls = 0;
  const { api } = loadApi(async (_url, options) => {
    calls += 1;
    assert.equal(options.method, 'DELETE');
    return { status: 204, ok: true, json: async () => { throw new Error('no body'); } };
  });

  assert.equal(await api.deleteConversation(5), null);
  assert.equal(calls, 1);
});

test('401 clears the session token and redirects to login without exposing response data', async () => {
  const { api, values, redirects } = loadApi(async () => jsonResponse({ detail: 'private backend detail' }, 401));

  await assert.rejects(api.listAllConversations(), (error) => {
    assert.equal(error.status, 401);
    assert.doesNotMatch(error.message, /private backend detail/);
    return true;
  });

  assert.equal(values.has('medisphere_access_token'), false);
  assert.equal(redirects.length, 1);
  assert.match(redirects[0], /^auth\.html\?mode=login&notice=session-expired$/);
});

test('network failures are sanitized and marked for non-retrying reconciliation', async () => {
  const { api } = loadApi(async () => { throw new Error('private network diagnostic'); });

  await assert.rejects(api.listAllConversations(), (error) => {
    assert.equal(error.isNetworkError, true);
    assert.equal(error.status, null);
    assert.doesNotMatch(error.message, /private network diagnostic/);
    return true;
  });
});

test('all browser hosts use relative same-origin API paths without deployment configuration', async () => {
  let observedUrl;
  const { api } = loadApi(async (url) => {
    observedUrl = url;
    return jsonResponse({ ok: true });
  }, null);

  await api.requestJson('/api/v1/health');
  assert.equal(observedUrl, '/api/v1/health');
  assert.doesNotMatch(apiSource, /MEDISPHERE_API_BASE_URL|apiBaseUrl|127\.0\.0\.1:8001/);
});

for (const [status, expectedMessage] of [
  [404, 'no longer available'],
  [409, 'already being generated'],
  [422, 'check your message or conversation title'],
  [429, 'assistant is busy'],
  [503, 'temporarily unavailable'],
  [504, 'took too long']
]) {
  test(`HTTP ${status} uses a safe actionable message`, async () => {
    const { api } = loadApi(async () => jsonResponse({ detail: 'private provider or database detail' }, status));

    await assert.rejects(api.requestJson('/api/v1/conversations/1'), (error) => {
      assert.equal(error.status, status);
      assert.match(error.message, new RegExp(expectedMessage, 'i'));
      assert.doesNotMatch(error.message, /private provider|database detail/);
      return true;
    });
  });
}
