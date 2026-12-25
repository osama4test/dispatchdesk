// DispatchDesk for Zapier. Staff get approvals wherever they already work (Slack, Gmail, Sheets) and can decide there.
// Zapier fills {{...}} only in plain request settings, so code has to read the environment itself.
const url = '{{process.env.BASE_URL}}';
const api = (path) => `${process.env.BASE_URL}${path}`;

const tokenRequest = (fields) => async (z, bundle) => {
  const response = await z.request({
    url: `${process.env.BASE_URL}/oauth/token`,
    method: 'POST',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: { client_id: process.env.CLIENT_ID, client_secret: process.env.CLIENT_SECRET, ...fields(bundle) },
  });
  return { access_token: response.data.access_token, refresh_token: response.data.refresh_token };
};

const authentication = {
  type: 'oauth2',
  oauth2Config: {
    authorizeUrl: {
      url: `${url}/oauth/authorize`,
      params: {
        client_id: '{{process.env.CLIENT_ID}}',
        state: '{{bundle.inputData.state}}',
        redirect_uri: '{{bundle.inputData.redirect_uri}}',
        response_type: 'code',
      },
    },
    getAccessToken: tokenRequest((b) => ({ grant_type: 'authorization_code', code: b.inputData.code })),
    refreshAccessToken: tokenRequest((b) => ({ grant_type: 'refresh_token', refresh_token: b.authData.refresh_token })),
    autoRefresh: true, // Zapier logs in again by itself after a 401
  },
  test: { url: `${url}/approvals` },
  connectionLabel: 'DispatchDesk',
};

const addToken = (request, z, bundle) => {
  if (bundle.authData.access_token) request.headers.Authorization = `Bearer ${bundle.authData.access_token}`;
  return request;
};

// Zapier shows this text to the person who built the Zap, so say what happened in plain words.
const explainErrors = (response, z) => {
  if (response.status === 409) throw new z.errors.Error('Someone has already decided this one.', 'AlreadyDecided', 409);
  if (response.status === 502) throw new z.errors.Error('n8n is not answering. Nothing was changed, please try again.', 'N8nDown', 502);
  return response;
};

const sampleApproval = {
  id: 12, kind: 'order_hold', order_id: 'DD-1004', status: 'pending',
  reason: 'Address looks incomplete. High value order (Rs 18,500)', created_at: '2026-12-25T08:00:00+00:00',
};
const sampleOrder = { id: 'DD-1004', customer: 'Hamza Ali', status: 'on_hold', total: 18500, city: 'Lahore', tracking: null };

module.exports = {
  version: require('./package.json').version,
  platformVersion: require('zapier-platform-core').version,
  authentication,
  beforeRequest: [addToken],
  afterResponse: [explainErrors],
  triggers: {
    new_approval: {
      key: 'new_approval',
      noun: 'Approval',
      display: { label: 'New Approval Needed', description: 'Triggers when an order, cancellation or chat needs a staff decision.' },
      operation: {
        perform: async (z) => (await z.request(api('/approvals'))).data, // newest first, Zapier removes repeats by id
        sample: sampleApproval,
      },
    },
  },
  creates: {
    decide_approval: {
      key: 'decide_approval',
      noun: 'Decision',
      display: { label: 'Decide Approval', description: 'Approves or rejects a waiting item.' },
      operation: {
        inputFields: [
          { key: 'approval_id', label: 'Approval', type: 'integer', required: true, dynamic: 'new_approval.id.reason' },
          { key: 'approve', label: 'Approve it?', type: 'boolean', required: true },
        ],
        perform: async (z, bundle) => (await z.request({
          url: api(`/approvals/${bundle.inputData.approval_id}/decide`),
          method: 'POST',
          body: { approve: bundle.inputData.approve },
        })).data,
        sample: { id: 12, status: 'approved', next: 'book' },
      },
    },
  },
  searches: {
    find_order: {
      key: 'find_order',
      noun: 'Order',
      display: { label: 'Find Order', description: 'Finds an order by its number.' },
      operation: {
        inputFields: [{ key: 'order_id', label: 'Order Number', required: true, helpText: 'For example DD-1004.' }],
        perform: async (z, bundle) => {
          const response = await z.request({
            url: api(`/orders/${encodeURIComponent(bundle.inputData.order_id)}`),
            skipThrowForStatus: true,
          });
          if (response.status === 404) return []; // Zapier expects an empty list for "not found"
          response.throwForStatus();
          return [response.data];
        },
        sample: sampleOrder,
      },
    },
  },
};
