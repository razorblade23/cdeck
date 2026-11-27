# Notifications go by web push

cdeck sends Notifications itself, as web push to each browser you enable. This reaches a phone or desktop with no cdeck page open, without another app or account. The price is that an app otherwise reachable only over Tailscale now depends on browser vendors' push services: it needs outbound internet access, and the services see when and where a message goes, though not what it says. What arrives also depends on the browser, and a desktop browser that is fully closed should not be expected to receive anything.

## Considered Options

- **Browser notifications from an open page**: no third party, but nothing arrives once the page is closed or a phone suspends it.
- **ntfy**: can be self-hosted, but needs its own app and a server to run, or else a public one that reads the messages.
- **Discord**, as the earlier bridge did: serves a different purpose, and puts every message on a third party's servers.
