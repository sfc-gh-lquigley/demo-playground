// Initialize OpenTelemetry FIRST (before any other imports)
require('./otel');

const express = require('express');
const pino = require('pino');
const { trace, context, SpanStatusCode } = require('@opentelemetry/api');
const { logs } = require('@opentelemetry/api-logs');
const { isControlledDemo } = require('./demo_scenario');

const app = express();
const PORT = process.env.PORT || 8001;

// Constants
const MFA_TIMEOUT_RATE = parseFloat(process.env.MFA_TIMEOUT_RATE || '0.05'); // 5%
const AUTH_LATENCY_MIN_MS = parseInt(process.env.AUTH_LATENCY_MIN_MS || '50');
const AUTH_LATENCY_MAX_MS = parseInt(process.env.AUTH_LATENCY_MAX_MS || '150');

// Setup Pino logger with OTel trace context injection
const logger = pino({
  level: 'info',
  formatters: {
    log(object) {
      const span = trace.getActiveSpan();
      if (span) {
        const spanContext = span.spanContext();
        object.trace_id = spanContext.traceId;
        object.span_id = spanContext.spanId;
        object.trace_flags = spanContext.traceFlags;
      }
      return object;
    }
  }
});

// Get OTel tracer
const tracer = trace.getTracer('auth-service');

// Middleware
app.use(express.json());

// Helper function to simulate latency
const simulateLatency = async () => {
  const latency = Math.floor(Math.random() * (AUTH_LATENCY_MAX_MS - AUTH_LATENCY_MIN_MS + 1)) + AUTH_LATENCY_MIN_MS;
  await new Promise(resolve => setTimeout(resolve, latency));
  return latency;
};

// Health endpoint
app.get('/health', (req, res) => {
  res.json({ status: 'healthy', service: 'auth-service' });
});

// Auth verification endpoint
app.post('/auth/verify', async (req, res) => {
  if (!req.body || typeof req.body !== 'object' || Array.isArray(req.body)) {
    return res.status(400).json({ status: 'error', message: 'Invalid request' });
  }
  const { wire_transfer_id, customer_id, demo_request_id } = req.body;
  
  const span = trace.getActiveSpan();
  if (span) {
    span.setAttribute('wire.transfer_id', wire_transfer_id);
    span.setAttribute('customer.id', customer_id);
  }
  
  logger.info({
    wire_transfer_id,
    customer_id,
    msg: 'Auth verification started'
  });
  
  try {
    // Simulate latency
    const latency = await simulateLatency();
    
    // Simulate MFA timeout failure
    const controlled = isControlledDemo(req.body, process.env.SECURITY_DEMO_ENABLED,
      process.env.SECURITY_DEMO_SIGNING_KEY);
    const mfaTimeout = controlled || Math.random() < MFA_TIMEOUT_RATE;
    
    if (mfaTimeout) {
      logger.warn({
        wire_transfer_id,
        ...(controlled ? {} : { customer_id }),
        reason: controlled ? 'demo_training_rejection' : 'mfa_timeout',
        ...(controlled ? { demo_request_id } : {}),
        msg: controlled ? 'Demo authentication verification rejected' : 'MFA verification timeout'
      });
      
      if (span) {
        span.setStatus({ code: SpanStatusCode.ERROR, message: controlled ? 'Demo verification rejected' : 'MFA timeout' });
        span.setAttribute('auth.mfa_status', controlled ? 'rejected' : 'timeout');
      }
      
      return res.status(200).json({
        status: 'failed',
        message: controlled ? 'Demo verification rejected' : 'MFA verification timeout',
        wire_transfer_id,
        reason: controlled ? 'demo_training_rejection' : 'mfa_timeout'
      });
    }
    
    // Success case
    logger.info({
      wire_transfer_id,
      customer_id,
      latency_ms: latency,
      mfa_status: 'verified',
      msg: 'Auth verification successful'
    });
    
    if (span) {
      span.setAttribute('auth.mfa_status', 'verified');
      span.setAttribute('auth.latency_ms', latency);
      span.setStatus({ code: SpanStatusCode.OK });
    }
    
    res.json({
      status: 'success',
      message: 'Customer authenticated successfully',
      wire_transfer_id,
      mfa_verified: true,
      latency_ms: latency
    });
    
  } catch (error) {
    logger.error({
      wire_transfer_id,
      customer_id,
      error: error.message,
      msg: 'Auth verification error'
    });
    
    if (span) {
      span.setStatus({ code: SpanStatusCode.ERROR, message: error.message });
    }
    
    res.status(500).json({
      status: 'error',
      message: 'Internal server error',
      wire_transfer_id
    });
  }
});

// Start server
app.listen(PORT, () => {
  logger.info({
    port: PORT,
    msg: `Auth service started on port ${PORT}`
  });
});

// Graceful shutdown
process.on('SIGTERM', () => {
  logger.info('SIGTERM received, shutting down gracefully');
  process.exit(0);
});
