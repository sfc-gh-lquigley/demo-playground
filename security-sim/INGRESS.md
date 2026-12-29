# Trusted client IP at otel-demo ingress

On 2026-12-29 the `otel-demo` EKS cluster's ingress-nginx release was chart
`ingress-nginx` version `4.12.0`, with two controller replicas and a Classic
Load Balancer forwarding TCP 80/443 to NodePorts 30133/30166. Before the change,
the Service used `externalTrafficPolicy: Cluster` and access logs showed node
IPs rather than public client IPs.

The Helm release was upgraded with the original image override (`v1.13.0`)
and the paired PROXY-protocol settings:

```bash
helm -n ingress-nginx upgrade ingress-nginx ingress-nginx/ingress-nginx \
  --version 4.12.0 --reuse-values --set controller.image.tag=v1.13.0 \
  --set controller.config.use-proxy-protocol=true \
  --set 'controller.service.annotations.service\.beta\.kubernetes\.io/aws-load-balancer-proxy-protocol=*' \
  --wait --timeout 5m
```

Do not switch only one side of the TCP connection: requests may fail while the
load balancer and nginx disagree. The AWS service controller created policy
`k8s-proxyprotocol-enabled`, but **did not attach it to the backend ports**. The
policy has to be applied separately to both instance ports:

```bash
aws elb set-load-balancer-policies-for-backend-server --region us-west-2 \
  --load-balancer-name aa8e3ff0649fb4486a29635c95920790 \
  --instance-port 30133 --policy-names k8s-proxyprotocol-enabled
aws elb set-load-balancer-policies-for-backend-server --region us-west-2 \
  --load-balancer-name aa8e3ff0649fb4486a29635c95920790 \
  --instance-port 30166 --policy-names k8s-proxyprotocol-enabled
```

Check `BackendServerDescriptions[].PolicyNames` in `describe-load-balancers`,
not `ListenerDescriptions[].PolicyNames` (those are listener-side policies).
When rebuilding, discover the new LB name and NodePorts from the Service; do not
reuse these account-specific values. Also recheck attachment after any Helm or
Service reconcile.

Validation used a GET from a known public egress IP to the owned demo hostname.
Ingress logs showed the same IP (`38.49.94.79`) as a separate public-IP check
with `curl --noproxy '*'`, for a unique marked GET request made with the same
`--noproxy` option. `GET / HTTP/2.0` returned 200 and
`GET / HTTP/1.1` returned 308. All five ELB targets were `InService`. The
ingress Service still has `externalTrafficPolicy: Cluster`; PROXY protocol is
the source of the client IP in nginx logs. Never trust arbitrary client-supplied
`X-Forwarded-For` values for the security demo.

To recheck after an upgrade, compare the public IP from a controlled client to
the ingress access log on both controller pods, confirm HTTP and HTTPS still
work, and inspect ELB target health. If the checks fail, disable the backend
PROXY-protocol policies on both ports before rolling nginx back; the two ends
must speak the same protocol. Then run `helm -n ingress-nginx rollback
ingress-nginx 1 --wait`, verify the policy attachments, Service annotation and
nginx config reverted, and recheck HTTPS and target health. Helm revision 1
exists only in this cluster; for a fresh cluster, use the chart and reviewed
values rather than assuming that revision exists.