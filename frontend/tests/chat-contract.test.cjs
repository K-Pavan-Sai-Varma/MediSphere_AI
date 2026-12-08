const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const frontend = path.join(__dirname, '..');
const chatHtml = fs.readFileSync(path.join(frontend, 'chat.html'), 'utf8');
const chatJs = fs.readFileSync(path.join(frontend, 'js', 'chat.js'), 'utf8');
const apiJs = fs.readFileSync(path.join(frontend, 'js', 'api.js'), 'utf8');
const chatStyles = fs.readFileSync(path.join(frontend, 'css', 'chat.css'), 'utf8');

test('conversation rename uses an accessible dialog instead of unsupported browser prompts', () => {
  assert.match(chatHtml, /<dialog[^>]+id="conversation-rename-dialog"/);
  assert.match(chatHtml, /id="conversation-rename-input"[^>]+maxlength="200"/);
  assert.match(chatHtml, /id="conversation-rename-error" role="alert"/);
  assert.match(chatJs, /renameDialog\.showModal\(\)/);
  assert.match(chatJs, /renameForm\.addEventListener\('submit'/);
  assert.doesNotMatch(chatJs, /window\.prompt\s*\(/);
  assert.match(chatStyles, /\.conversation-rename-dialog/);
});

test('assistant Markdown is sanitized and user content is inserted as text', () => {
  assert.match(chatJs, /window\.DOMPurify\?\.sanitize/);
  assert.match(chatJs, /ALLOWED_TAGS: MARKDOWN_TAGS/);
  assert.match(chatJs, /FORBID_TAGS: \['form', 'input', 'button', 'iframe', 'object', 'embed', 'style', 'svg', 'math'\]/);
  assert.match(chatJs, /bubble\.textContent = String\(message\.content \|\| ''\)/);
  assert.match(chatJs, /safeProtocol = \['http:', 'https:', 'mailto:'\]/);
  assert.doesNotMatch(chatJs, /\.innerHTML\s*=|insertAdjacentHTML\s*\(/);
});

test('first AI submission is gated by an in-memory privacy acknowledgement', () => {
  assert.match(chatJs, /let privacyAcknowledged = false/);
  assert.match(chatJs, /if \(!privacyAcknowledged\)\s*\{\s*showPrivacyNoticeFor\(text\)/);
  assert.match(chatJs, /privacyAcknowledged = true/);
  assert.match(chatHtml, /Messages are stored in this application's database and processed by Groq, a third-party AI provider/);
});

test('frontend source contains no Groq API key setting or persistent message storage', () => {
  const sourceFiles = [
    path.join(frontend, 'chat.html'),
    ...fs.readdirSync(path.join(frontend, 'js'))
      .filter((name) => name.endsWith('.js'))
      .map((name) => path.join(frontend, 'js', name))
  ];
  const source = sourceFiles.map((file) => fs.readFileSync(file, 'utf8')).join('\n');

  assert.doesNotMatch(source, /GROQ_API_KEY|gsk_[A-Za-z0-9]+/);
  assert.doesNotMatch(source, /localStorage/);
  assert.match(apiJs, /window\.sessionStorage/);
});

test('all app pages reference the local branded favicon asset', () => {
  const favicon = path.join(frontend, 'favicon.svg');
  assert.equal(fs.existsSync(favicon), true);
  for (const page of ['index.html', 'auth.html', 'chat.html']) {
    const html = fs.readFileSync(path.join(frontend, page), 'utf8');
    assert.match(html, /<link rel="icon" type="image\/svg\+xml" href="favicon\.svg">/);
  }
});
