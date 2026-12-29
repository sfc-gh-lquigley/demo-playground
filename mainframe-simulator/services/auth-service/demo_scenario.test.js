const assert = require('node:assert/strict');
const { test } = require('node:test');
const crypto = require('node:crypto');
const { isControlledDemo } = require('./demo_scenario');

const marker = 'security-sim-550e8400-e29b-41d4-a716-446655440000';
const issuedAt = 1798575000;
const body = { customer_id: 'CUST-0001', demo_request_id: marker,
  demo_issued_at: issuedAt,
  demo_signature: crypto.createHmac('sha256', 'local-test-key').update(`${marker}:CUST-0001:${issuedAt}`).digest('hex') };
test('only bounded demo identity with explicit flag is controlled', () => {
  assert.equal(isControlledDemo(body, 'true', 'local-test-key', issuedAt), true);
  assert.equal(isControlledDemo(body, 'false', 'local-test-key', issuedAt), false);
  assert.equal(isControlledDemo(body, 'true', '', issuedAt), false);
  assert.equal(isControlledDemo({ ...body, customer_id: 'CUST-9000' }, 'true', 'local-test-key', issuedAt), false);
  assert.equal(isControlledDemo({ ...body, demo_request_id: 'security-sim-unbounded' }, 'true', 'local-test-key', issuedAt), false);
  assert.equal(isControlledDemo({ ...body, demo_signature: '0'.repeat(64) }, 'true', 'local-test-key', issuedAt), false);
  assert.equal(isControlledDemo(body, 'true', 'local-test-key', issuedAt + 301), false);
  assert.equal(isControlledDemo(null, 'true', 'local-test-key', issuedAt), false);
});