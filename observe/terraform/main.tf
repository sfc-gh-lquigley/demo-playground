# Observe resources for the wire-transfer banking demo (Demo Playground tenant).
#
# Credentials come from the environment, never this file:
#   OBSERVE_CUSTOMER=146268791759 OBSERVE_DOMAIN=observeinc.com OBSERVE_API_TOKEN=<token>

terraform {
  required_providers {
    observe = {
      source = "terraform.observeinc.com/observeinc/observe"
    }
  }
}

provider "observe" {}

data "observe_dataset" "otel_metrics" {
  name      = "Metrics/OpenTelemetry"
}
