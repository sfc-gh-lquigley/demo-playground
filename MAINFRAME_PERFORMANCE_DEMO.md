# Mainframe Performance Issues Demo Guide

## Overview
The mainframe-api simulates **realistic mainframe performance patterns** with authentic z/OS technical metrics. The demo shows how modern observability platforms can discover performance patterns from raw mainframe data that legacy systems don't explicitly categorize.

**Key Demo Value**: The mainframe logs raw technical metrics (DASD response times, buffer pool stats, wait states), and your observability platform discovers the correlation between slow performance and specific account ranges - demonstrating the power of pattern detection over manual diagnosis.

## Realistic Mainframe Metrics

The mainframe logs authentic DB2/CICS technical metrics:

| Metric | Description | Normal Range | Problem Range |
|--------|-------------|--------------|---------------|
| **QUERY_MS** | Total query duration | 300-800ms | 1000-5000ms |
| **DASD_RESPONSE_MS** | Disk (DASD) response time | 8-25ms | 45-350ms |
| **BUFFER_POOL_HIT_PCT** | DB2 buffer pool hit ratio | 92-98% | 65-88% |
| **WAIT_REASON** | CPU wait state | (none) | DASDWAIT, IOWAIT |
| **DB2_SUBSYS** | DB2 subsystem ID | DB2P | DB2P |
| **DB2_CORR** | DB2 correlation ID | SYSLH{timestamp} | SYSLH{timestamp} |

## Performance Patterns (Raw Technical View)

### Storage Tier Correlation (Discovered via Analysis)

| Account Type | First Digit | Technical Indicators |
|-------------|-------------|---------------------|
| **Modern Storage** | 0-7 | • DASD: 8-25ms<br>• Buffer Pool: 92-98%<br>• No wait states |
| **Tier 2 (2000s)** | 8 | • DASD: 45-80ms<br>• Buffer Pool: 82-88%<br>• WAIT_REASON: DASDWAIT |
| **Tier 3 (1990s)** | 9 | • DASD: 120-200ms<br>• Buffer Pool: 72-82%<br>• WAIT_REASON: DASDWAIT |

**Demo Insight**: The observability platform correlates account numbers with performance metrics to discover that accounts starting with 8/9 consistently show poor DASD response times and buffer pool performance.

### Random I/O Contention (15% of requests)

**Technical Indicators**:
- DASD response time: 180-350ms
- Buffer pool hit ratio: 65-78% (cache thrashing)
- WAIT_REASON: IOWAIT
- Additional latency: +3000-5000ms

**Root Cause**: Resource contention, batch job interference, CICS region saturation

## Demo Scenarios

### Scenario 1: Modern Storage (Fast)
```bash
curl -X POST http://localhost:8000/api/v1/wire-transfer \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "CUST-001",
    "source_account": "1234567890",
    "destination_account": "0987654321",
    "destination_bank_swift": "DEUTDEFF",
    "amount": 1000.00,
    "currency": "USD",
    "beneficiary_name": "Fast Account Test",
    "purpose": "Normal performance"
  }'
```

**Expected Mainframe Metrics**:
```
QUERY_MS=708  DASD_RESPONSE_MS=22  BUFFER_POOL_HIT_PCT=94.0  DB2_SUBSYS=DB2P
(No WAIT_REASON = healthy)
```

### Scenario 2: Legacy 1990s Storage (Slow)
```bash
curl -X POST http://localhost:8000/api/v1/wire-transfer \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "CUST-002",
    "source_account": "9876543210",
    "destination_account": "0987654321",
    "destination_bank_swift": "DEUTDEFF",
    "amount": 2000.00,
    "currency": "USD",
    "beneficiary_name": "Legacy Storage Test",
    "purpose": "1990s tier 3 storage"
  }'
```

**Expected Mainframe Metrics**:
```
QUERY_MS=2675  DASD_RESPONSE_MS=168  BUFFER_POOL_HIT_PCT=72.3  
DB2_SUBSYS=DB2P  WAIT_REASON=DASDWAIT
```

**Indicators**: High DASD response time, poor buffer pool hit ratio, DASD wait state

### Scenario 3: 2000s Mid-Tier Storage
```bash
curl -X POST http://localhost:8000/api/v1/wire-transfer \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "CUST-003",
    "source_account": "8765432109",
    "destination_account": "0987654321",
    "destination_bank_swift": "DEUTDEFF",
    "amount": 1500.00,
    "currency": "USD",
    "beneficiary_name": "Mid-tier Storage Test",
    "purpose": "2000s tier 2 storage"
  }'
```

**Expected Mainframe Metrics**:
```
QUERY_MS=1966  DASD_RESPONSE_MS=57  BUFFER_POOL_HIT_PCT=87.5  
DB2_SUBSYS=DB2P  WAIT_REASON=DASDWAIT
```

**Indicators**: Moderate DASD slowness, reduced buffer pool efficiency

## Observability Demo Narrative

### Act 1: The Problem
*"Wells Fargo customers are complaining about slow wire transfers. The SRE team starts investigating..."*

### Act 2: Initial Trace Analysis
- Filter traces by duration > 2 seconds
- Identify that `mainframe-api` spans are the bottleneck
- Notice high variance in mainframe query times (some 500ms, others 3000ms+)

### Act 3: Correlating Logs with Traces
- Use `wire_transfer_id` to correlate traces to mainframe logs
- Examine raw mainframe technical metrics:
  - Some queries: DASD=22ms, BufferPool=94%
  - Other queries: DASD=168ms, BufferPool=72%, WAIT_REASON=DASDWAIT

### Act 4: Pattern Discovery
**Key Insight**: Use observability platform to group by account number prefix:
- Accounts starting with 9: Consistently high DASD times, poor buffer pool stats
- Accounts starting with 8: Moderately elevated DASD times
- Accounts starting with 0-7: Normal DASD performance

**Discovery**: Legacy accounts are on old 3390 DASD storage tiers!

### Act 5: Additional Finding
**Random I/O Contention Pattern**:
- 15% of requests show WAIT_REASON=IOWAIT
- Extremely high DASD response times (180-350ms)
- Severe buffer pool degradation (65-78%)
- Affects all account types randomly

### Act 6: Business Recommendations
1. **Storage Migration**: Move tier 3 accounts (9xxx) to modern storage - **affects 10-12% of customers**
2. **CICS Tuning**: Investigate random I/O contention - **affects 15% of all transactions**
3. **Cost/Benefit**: Prioritize tier 3 migration (worse impact per customer)

## Realistic Mainframe Log Format

```
2026-07-29 18:54:55.814 INFO CICS-TXN-100002 DB2CONN Account balance retrieved
TXID=WTX-20260729-H76784  CUST=CUST-SLOW  ACCT=9876543210  
QUERY_MS=2675  DASD_RESPONSE_MS=168  BUFFER_POOL_HIT_PCT=72.3  
DB2_SUBSYS=DB2P  DB2_CORR=SYSLH20260729185453  WAIT_REASON=DASDWAIT
```

**Key Technical Metrics**:
- `QUERY_MS`: Total query duration
- `DASD_RESPONSE_MS`: Disk subsystem response time (DASD = mainframe disk)
- `BUFFER_POOL_HIT_PCT`: DB2 buffer pool cache hit percentage
- `WAIT_REASON`: CPU wait state (DASDWAIT = waiting for disk, IOWAIT = I/O contention)
- `DB2_SUBSYS`: Which DB2 subsystem handled the request
- `DB2_CORR`: DB2 correlation identifier for DB2 traces

## Why This Is More Realistic

**What Real Mainframes Log**:
- ✅ Raw technical metrics (DASD times, buffer pool stats, SQL return codes)
- ✅ System IDs (CICS transaction IDs, DB2 correlation IDs)
- ✅ Wait states and resource contention indicators
- ✅ Timestamps, component identifiers

**What Real Mainframes Don't Log**:
- ❌ High-level diagnosis like "slow_storage_tier3"
- ❌ Performance categorization or root cause labels
- ❌ Business-friendly explanations
- ❌ Automatic pattern detection

**The Observability Value**: Modern platforms discover patterns from raw metrics that mainframes can't self-diagnose.

## Testing the Demo

### Generate Mixed Workload
```bash
# Run multiple transactions with different account types
for i in {1..10}; do
  if [ $((i % 3)) -eq 0 ]; then
    ACCT="9${i}23456780"  # Tier 3 (slow)
  elif [ $((i % 3)) -eq 1 ]; then
    ACCT="8${i}23456780"  # Tier 2 (medium)
  else
    ACCT="1${i}23456780"  # Normal (fast)
  fi
  
  curl -s -X POST http://localhost:8000/api/v1/wire-transfer \
    -H "Content-Type: application/json" \
    -d "{
      \"customer_id\": \"CUST-${i}\",
      \"source_account\": \"${ACCT}\",
      \"destination_account\": \"0987654321\",
      \"destination_bank_swift\": \"DEUTDEFF\",
      \"amount\": 500.00,
      \"currency\": \"USD\",
      \"beneficiary_name\": \"Test ${i}\",
      \"purpose\": \"Load test transaction ${i}\"
    }" > /dev/null
  
  sleep 0.2
done
```

### View Mainframe Technical Metrics
```bash
# Show mainframe metrics with performance indicators
docker logs mainframe-api --tail 20 | grep "Account balance retrieved"
```

### Analyze DASD Performance by Account Type
```bash
# Group by account prefix to discover storage tier correlation
docker logs mainframe-api 2>&1 | grep "Account balance retrieved" | \
awk -F'\t' '{
  for(i=1; i<=NF; i++) {
    if($i ~ /ACCT=/) { split($i, a, "="); acct = a[2] }
    if($i ~ /DASD_RESPONSE_MS=/) { split($i, a, "="); dasd = a[2] }
  }
  prefix = substr(acct, 1, 1)
  printf "%s,%s\n", prefix, dasd
}' | sort | awk -F',' '{sum[$1]+=$2; count[$1]++} END {
  for(p in sum) printf "Accounts starting with %s: Avg DASD = %.1fms\n", p, sum[p]/count[p]
}'
```

## Expected Performance Distribution

Based on account distribution and random contention:
- **~70% fast** (300-800ms): Modern storage, no contention
- **~15% random I/O contention** (3000-5000ms): IOWAIT, high DASD response
- **~10% tier 2** (1300-2800ms): Mid-tier storage with DASDWAIT
- **~5% tier 3** (2300-4300ms): Legacy storage with DASDWAIT
- **Worst case overlap**: Tier 3 + random contention = 5000-8500ms

## Observe Query Examples

### Find Slow Requests with Poor Buffer Pool Performance
```opal
filter servicename = "mainframe-api" 
  and attributes.query_ms > 2000
  and attributes.buffer_pool_hit_pct < 85
| make_col 
    account:string(attributes.acct),
    query_ms:int64(attributes.query_ms),
    dasd_ms:float64(attributes.dasd_response_ms),
    buffer_pool:float64(attributes.buffer_pool_hit_pct),
    wait_reason:string(attributes.wait_reason)
| pick_col timestamp, account, query_ms, dasd_ms, buffer_pool, wait_reason
```

### Correlate Account Prefix with DASD Performance
```opal
filter servicename = "mainframe-api"
| make_col 
    account:string(attributes.acct),
    dasd_ms:float64(attributes.dasd_response_ms),
    account_prefix:string_segment(string(attributes.acct), 0, 1)
| aggregate avg_dasd:avg(dasd_ms), count:count(), group_by(account_prefix)
| sort desc(avg_dasd)
```

### Identify I/O Contention Events
```opal
filter servicename = "mainframe-api" 
  and attributes.wait_reason = "IOWAIT"
| make_col
    wire_transfer_id:string(attributes.txid),
    query_ms:int64(attributes.query_ms),
    dasd_ms:float64(attributes.dasd_response_ms),
    buffer_pool:float64(attributes.buffer_pool_hit_pct)
| pick_col timestamp, wire_transfer_id, query_ms, dasd_ms, buffer_pool
```

## Business Context for Demo

**Scenario**: Wells Fargo is modernizing infrastructure but still relies on mainframe for account data. Recent customer complaints about wire transfer delays prompt investigation.

**Discovery Journey**:
1. **Symptom**: P95 wire transfer latency is 3+ seconds (SLA is 2 seconds)
2. **Trace Analysis**: Mainframe account queries are the bottleneck
3. **Log Correlation**: Examine mainframe technical metrics
4. **Pattern A** (Deterministic): Accounts starting with 8-9 show:
   - High DASD response times (45-200ms vs 8-25ms normal)
   - Poor buffer pool hit ratios (72-88% vs 92-98% normal)
   - WAIT_REASON=DASDWAIT indicates disk subsystem bottleneck
5. **Pattern B** (Random): 15% of requests show:
   - WAIT_REASON=IOWAIT (I/O subsystem saturation)
   - Extreme DASD response degradation (180-350ms)
   - Buffer pool thrashing (65-78%)
6. **Root Cause**: Infrastructure team confirms:
   - Accounts opened in 1990s (prefix 9) are on 3390 DASD
   - Accounts from 2000s (prefix 8) on mixed-tier storage
   - Batch jobs running during business hours cause I/O contention
7. **Business Impact**:
   - 12% of customers (legacy accounts) experience 3-4x slower service
   - 15% of all transactions hit random I/O waits
   - Worst case: Legacy account during batch window = 8 second delays

**Recommendations**:
1. **Immediate**: Schedule batch jobs outside business hours (eliminates 15% random issue)
2. **Short-term**: Migrate tier 3 accounts to modern storage (fixes 12% of customers)
3. **Long-term**: Complete mainframe decommissioning and cloud migration

## Demo Talking Points

1. **Raw Metrics**: "The mainframe logs raw technical data - it doesn't know it has a 'storage tier problem'"
2. **Pattern Discovery**: "Our observability platform correlates DASD times with account prefixes to reveal the hidden pattern"
3. **Business Translation**: "We translate technical metrics (DASD=168ms, BufferPool=72%) into business impact (12% of customers affected)"
4. **Proactive**: "We discovered this before customers complained en masse - observability enables proactive operations"
5. **Cost/Benefit**: "With concrete data, we can prioritize: Tier 3 migration affects fewer customers but has worse per-customer impact"


## Testing the Demo

### Generate Mixed Workload
```bash
# Run multiple transactions with different account types
for i in {1..10}; do
  # Cycle through account types
  if [ $((i % 3)) -eq 0 ]; then
    ACCT="9${i}23456780"  # Tier 3 (slow)
  elif [ $((i % 3)) -eq 1 ]; then
    ACCT="8${i}23456780"  # Tier 2 (medium)
  else
    ACCT="1${i}23456780"  # Normal (fast)
  fi
  
  curl -s -X POST http://localhost:8000/api/v1/wire-transfer \
    -H "Content-Type: application/json" \
    -d "{
      \"customer_id\": \"CUST-${i}\",
      \"source_account\": \"${ACCT}\",
      \"destination_account\": \"0987654321\",
      \"destination_bank_swift\": \"DEUTDEFF\",
      \"amount\": 500.00,
      \"currency\": \"USD\",
      \"beneficiary_name\": \"Test ${i}\",
      \"purpose\": \"Load test transaction ${i}\"
    }" > /dev/null
  
  sleep 0.2
done
```

### View Performance Issues in Logs
```bash
# Show mainframe query times and performance issues
docker logs mainframe-api --tail 50 | grep "Account balance retrieved" | \
  grep -E "QUERY_MS|PERF_ISSUE"
```

### Expected Distribution
- ~70% fast requests (300-800ms)
- ~15% random contention (3000-5000ms)
- ~10% tier 2 storage issues (1300-2800ms)  
- ~5% tier 3 storage issues (2300-4300ms)
- Some overlap (random + tier) creates worst-case scenarios (5000-8500ms)

## Business Context for Demo

**Scenario**: Wells Fargo is migrating from mainframe to modern cloud systems, but the mainframe still handles account balance queries. Recent complaints about slow wire transfers led the SRE team to investigate.

**Discovery Process** (show in Observe):
1. Trace analysis reveals mainframe queries are the bottleneck
2. Log correlation shows two distinct patterns
3. Pattern A (deterministic): Legacy accounts (opened in the 1990s, account numbers starting with 8-9) are on slower storage tiers
4. Pattern B (random): CICS region resource contention affects 15% of requests
5. Business decision: Migrate tier 3 accounts to modern storage, investigate CICS resource allocation

**Metrics for Demo**:
- P50 latency: ~500ms (normal accounts)
- P95 latency: ~3500ms (includes most issues)
- P99 latency: ~5000ms+ (worst-case combinations)
- % of requests with performance issues: ~30%
- Impact: Accounts starting with '9' experience 4-6x slower service

## Additional Notes

- All performance issues are visible in both traces (via span duration) and logs (via PERF_ISSUE attribute)
- The `wire_transfer_id` allows correlation between Python services, Java services, and mainframe logs
- The `trace_id` in account-service logs enables full trace-to-log correlation
- Mainframe logs intentionally use z/OS tab-separated format (not JSON) to simulate legacy system
- The CICS and DB2 correlation IDs are realistic mainframe identifiers for authenticity
