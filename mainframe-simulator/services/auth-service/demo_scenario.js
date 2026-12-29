// Demo-only outcome guard. No credentials or customer-supplied identifiers are logged.
const crypto = require('node:crypto');
const MARKER = /^security-sim-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function isControlledDemo(body, enabled, signingKey, now = Math.floor(Date.now() / 1000)) {
  if (enabled !== 'true' || !signingKey || !body || body.customer_id !== 'CUST-0001' ||
      typeof body.demo_request_id !== 'string' || !MARKER.test(body.demo_request_id) ||
      typeof body.demo_signature !== 'string' || !/^[0-9a-f]{64}$/.test(body.demo_signature) ||
      !Number.isSafeInteger(body.demo_issued_at) || body.demo_issued_at > now + 30 ||
      now - body.demo_issued_at > 300) return false;
  const expected = crypto.createHmac('sha256', signingKey).update(`${body.demo_request_id}:${body.customer_id}:${body.demo_issued_at}`).digest();
  return crypto.timingSafeEqual(expected, Buffer.from(body.demo_signature, 'hex'));
}

module.exports = { isControlledDemo };