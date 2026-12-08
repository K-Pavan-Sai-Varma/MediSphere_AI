const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.join(__dirname, '..', '..');

test('Render deploys one FastAPI service from the repository root with one worker', () => {
  const render = fs.readFileSync(path.join(root, 'render.yaml'), 'utf8');
  assert.match(render, /rootDir:\s*["']?\.["']?/);
  assert.match(render, /pip install -r backend\/requirements\.txt/);
  assert.match(render, /uvicorn app\.main:app --app-dir backend/);
  assert.match(render, /--host 0\.0\.0\.0 --port \$PORT/);
  assert.match(render, /--workers 1/);
  assert.match(render, /healthCheckPath:\s*\/api\/v1\/health/);
  assert.doesNotMatch(render, /MEDISPHERE_API_BASE_URL|FRONTEND_ORIGIN|alembic upgrade/);
  assert.doesNotMatch(render, /startCommand:.*alembic/);
});

test('Vercel build and runtime configuration are removed', () => {
  for (const filename of [
    'vercel.mjs',
    'frontend/scripts/build-config.mjs',
    'frontend/js/runtime-config.js'
  ]) {
    assert.equal(fs.existsSync(path.join(root, filename)), false, `${filename} should be removed`);
  }
  for (const filename of ['auth.html', 'chat.html']) {
    const html = fs.readFileSync(path.join(root, 'frontend', filename), 'utf8');
    assert.doesNotMatch(html, /runtime-config\.js|MEDISPHERE_API_BASE_URL/);
  }
});

test('Markdown libraries are local, integrity-pinned, and include their licenses', () => {
  const frontend = path.join(root, 'frontend');
  const html = fs.readFileSync(path.join(frontend, 'chat.html'), 'utf8');
  const crypto = require('node:crypto');
  for (const filename of ['marked-18.4.0.umd.js', 'dompurify-3.5.1.min.js']) {
    const escaped = filename.replaceAll('.', '\\.');
    const integrityMatch = html.match(new RegExp(`src="vendor/${escaped}" integrity="sha384-([^"]+)"`));
    assert.ok(integrityMatch, `${filename} must include local SRI metadata`);
    const asset = fs.readFileSync(path.join(frontend, 'vendor', filename));
    const computed = crypto.createHash('sha384').update(asset).digest('base64');
    assert.equal(integrityMatch[1], computed);
  }
  assert.doesNotMatch(html, /https:\/\/cdn\.jsdelivr\.net/);
  assert.ok(fs.existsSync(path.join(frontend, 'vendor', 'MARKED-LICENSE.txt')));
  assert.ok(fs.existsSync(path.join(frontend, 'vendor', 'DOMPURIFY-LICENSE.txt')));
});

test('only the intended frontend asset groups are mounted by the FastAPI app', () => {
  const main = fs.readFileSync(path.join(root, 'backend', 'app', 'main.py'), 'utf8');
  assert.match(main, /PUBLIC_ASSET_DIRECTORIES = \("css", "js", "vendor", "assets", "images"\)/);
  assert.doesNotMatch(main, /StaticFiles\(directory=FRONTEND_DIR/);
});
