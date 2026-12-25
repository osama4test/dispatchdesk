// Loads the credentials and workflows into n8n and publishes them. Runs once, so your own edits are never overwritten.
// Set FORCE=1 to load them again.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const env = (k, d) => process.env[k] || d;
const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const folder = env('WORKFLOW_DIR', join(root, 'n8n', 'workflows'));
const home = join(env('N8N_USER_FOLDER', homedir()), '.n8n');
const marker = join(home, 'dispatchdesk-loaded');
const opsUrl = env('OPS_URL', 'http://127.0.0.1:8000');
const courierUrl = env('COURIER_URL', `${opsUrl}/sandbox/courier`);

if (existsSync(marker) && !process.env.FORCE) {
  console.log('Workflows already loaded.');
  process.exit(0);
}

const n8n = (...args) => execFileSync('n8n', args, { stdio: ['ignore', 'pipe', 'inherit'], shell: process.platform === 'win32' });
const work = mkdtempSync(join(tmpdir(), 'dispatchdesk-'));
try {
  writeFileSync(join(work, 'credentials.json'), JSON.stringify([
    { id: 'ddOpsApiKey00001', name: 'DispatchDesk API key', type: 'httpHeaderAuth',
      data: { name: 'X-Ops-Key', value: env('OPS_API_KEY', 'demo-ops-key') } },
    { id: 'ddCourierOauth01', name: 'Courier OAuth2', type: 'oAuth2Api',
      data: { grantType: 'clientCredentials', accessTokenUrl: `${courierUrl}/oauth/token`,
        clientId: env('COURIER_CLIENT_ID', 'dispatchdesk'), clientSecret: env('COURIER_CLIENT_SECRET', 'demo-courier-secret'),
        scope: '', authentication: 'header' } },
  ]), { mode: 0o600 });
  const files = readdirSync(folder).filter((f) => f.endsWith('.json')).sort();
  mkdirSync(join(work, 'workflows'));
  for (const f of files) {
    const text = readFileSync(join(folder, f), 'utf8')
      .replaceAll('http://ops-api:8000/sandbox/courier', courierUrl)
      .replaceAll('http://ops-api:8000', opsUrl);
    writeFileSync(join(work, 'workflows', f), text);
  }
  n8n('import:credentials', `--input=${join(work, 'credentials.json')}`);
  n8n('import:workflow', '--separate', `--input=${join(work, 'workflows')}`);
  // 06 and 02 first, because the others refer to them.
  const order = ['06', '02', ...files.map((f) => f.slice(0, 2)).filter((n) => !['06', '02'].includes(n))];
  for (const n of order) n8n('publish:workflow', `--id=ddWorkflow${n.padStart(6, '0')}`);
  mkdirSync(home, { recursive: true });
  writeFileSync(marker, new Date().toISOString());
  console.log(`Loaded and published ${files.length} workflows.`);
} finally {
  rmSync(work, { recursive: true, force: true }); // the credentials file must not stay on disk
}
