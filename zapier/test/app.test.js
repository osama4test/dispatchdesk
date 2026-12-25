// Runs the Zapier app against a live DispatchDesk API and n8n. Start both first.
process.env.BASE_URL ||= 'http://127.0.0.1:8000';
process.env.CLIENT_ID ||= 'zapier';
process.env.CLIENT_SECRET ||= 'demo-zapier-secret';
const PASSCODE = process.env.OPERATOR_PASSCODE || 'demo-passcode';
const KEY = { 'X-Ops-Key': process.env.OPS_API_KEY || 'demo-ops-key', 'content-type': 'application/json' };

const { test, before } = require('node:test');
const assert = require('node:assert');
const zapier = require('zapier-platform-core');
const App = require('../index');

const run = zapier.createAppTester(App);
let authData;
let orderId;

before(async () => {
  const { execFileSync } = require('node:child_process');
  // A risky order, sent through n8n, so there is something to approve.
  const n = 900000 + Math.floor(Math.random() * 99999);
  orderId = `DD-${n}`;
  execFileSync(process.env.PYTHON || 'python3', ['-c',
    `from scripts import shop; shop.order(${n}, "Zapier Test", "0301${String(n).padStart(7, '0')}", "near the masjid", "Lahore", "Item ${n}", 20000)`,
  ], { cwd: `${__dirname}/../..` });
  await new Promise((r) => setTimeout(r, 2500));

  const redirect = 'https://zapier.com/dashboard/auth/oauth/return/App1CLIAPI/';
  const authorizeUrl = await run(App.authentication.oauth2Config.authorizeUrl, { inputData: { state: 's1', redirect_uri: redirect } });
  const answer = await fetch(authorizeUrl, { method: 'POST', redirect: 'manual', body: new URLSearchParams({ passcode: PASSCODE }) });
  const back = new URL(answer.headers.get('location'));
  assert.equal(back.searchParams.get('state'), 's1');
  authData = await run(App.authentication.oauth2Config.getAccessToken, { inputData: { code: back.searchParams.get('code') } });
  assert.ok(authData.access_token);
});

test('refreshes its login', async () => {
  const fresh = await run(App.authentication.oauth2Config.refreshAccessToken, { authData });
  assert.notEqual(fresh.access_token, authData.access_token);
  authData = fresh;
});

test('finds an order, and returns an empty list for an unknown one', async () => {
  const find = App.searches.find_order.operation.perform;
  const [order] = await run(find, { authData, inputData: { order_id: orderId } });
  assert.equal(order.status, 'on_hold');
  assert.deepEqual(await run(find, { authData, inputData: { order_id: 'DD-0' } }), []);
});

test('sees the approval, approves it, and n8n books the courier', async () => {
  const list = await run(App.triggers.new_approval.operation.perform, { authData });
  const mine = list.find((a) => a.order_id === orderId);
  assert.ok(mine);
  const decide = App.creates.decide_approval.operation.perform;
  const result = await run(decide, { authData, inputData: { approval_id: mine.id, approve: true } });
  assert.equal(result.next, 'book');
  await assert.rejects(run(decide, { authData, inputData: { approval_id: mine.id, approve: true } }), /already decided/);
  for (let i = 0; i < 40; i += 1) {
    const order = await (await fetch(`${process.env.BASE_URL}/orders/${orderId}`, { headers: KEY })).json();
    if (order.status === 'booked') return;
    await new Promise((r) => setTimeout(r, 300));
  }
  assert.fail('order was never booked');
});
