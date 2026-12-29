"""Validate the opt-in training marker at the banking entry point."""

import re
import hashlib
import hmac
import time


MARKER = re.compile(r"security-sim-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def controlled_marker(marker, customer_id, signature, issued_at, enabled, signing_key, now=None):
    if (enabled != "true" or not signing_key or customer_id != "CUST-0001" or
            not isinstance(marker, str) or not isinstance(signature, str) or
            not isinstance(issued_at, int) or isinstance(issued_at, bool)):
        return None
    if not MARKER.fullmatch(marker) or not re.fullmatch(r"[0-9a-f]{64}", signature):
        return None
    current = int(time.time() if now is None else now)
    if issued_at > current + 30 or current - issued_at > 300:
        return None
    expected = hmac.new(signing_key.encode(),
                        f"{marker}:{customer_id}:{issued_at}".encode(), hashlib.sha256).hexdigest()
    return marker if hmac.compare_digest(expected, signature) else None


def demo_marker_supplied(marker, signature):
    """Fail closed on any supplied demo credential, even an invalid one."""
    return marker is not None or signature is not None