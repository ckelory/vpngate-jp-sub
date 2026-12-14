# vpngate-jp-sub

Japan residential-broadband (VPN Gate volunteer) node provider for Mihomo / FlClash / Clash Verge Rev, chained behind your own airport subscription.

Built on [erick-hj010/vpngate-auto-sub](https://github.com/erick-hj010/vpngate-auto-sub) (MIT) — `scripts/build_clash.py` is copied unmodified; `scripts/build_jp_provider.py` is a thin wrapper.

## How it works
- GitHub Actions runs every 3 hours, and when started manually on `main`. It keeps Japan TCP nodes, drops Tsukuba `public-vpn` relays, adds `dialer-proxy: "前置"`, and commits `vpngate-jp-nodes.yaml`.
- `build_clash.py` reserves 6 candidate slots for those relays and then keeps only its `--top-n` nodes. The wrapper asks for 6 extra slots and drops the relays, so about 15 home nodes remain when the list has them.
- A degraded ip-api check (CI always passes `--require-ip-check`), or a run that finds no home node, leaves the previous `vpngate-jp-nodes.yaml` in place.
- `vpngate-jp-flclash.yaml` is a client config template. Replace `proxy-providers.airport.url` with your own airport subscription **locally** — never commit it here. `总出口` uses a Japan home node while one is up, and the airport group `前置` when every home node is down.

## Provider URL
`https://cdn.jsdelivr.net/gh/ckelory/vpngate-jp-sub@main/vpngate-jp-nodes.yaml` (jsDelivr caches; raw.githubusercontent.com also works).

## Caveats
- Requires Mihomo >= 1.19.34. Nodes are volunteers' home PCs and come and go.
- The repo is public, so the node list is public. Don't use these nodes for important accounts, passwords or payments.
