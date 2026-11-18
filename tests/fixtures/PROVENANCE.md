# Fixture provenance

`create-body-document-derived.json` is a composed fixture, not captured API traffic. Its fields derive from the reviewed canonical create body in `openspec/changes/microvm-api-lifecycle/design.md` and the API/egress field contracts in the pinned DigitalOcean documents below. Opaque name/profile/intent values are fictional fixed test markers; the example allowlist values are serialization-only and are never contacted.

The upstream fixture preserves the JSON body from the official egress-policy API example in `do-egress.md`; `203.0.113.5` and `<your-api-key>` are documentation placeholders, not usable destinations or credentials. It intentionally shows an upstream credential-bearing example and is never used as a production create payload. The runtime builder creates a separate deny-by-default body with an empty credentials array and explicit ingress/telemetry settings.

`options-document-derived.json` and `lifecycle-document-derived.json` are synthetic fixtures shaped from the documented options/object field tables. The lifecycle ID is explicitly fictional and not a cloud resource. They are not captured API responses. The exact composed create expectation is asserted in `tests/test_payload.py`, with synthetic markers. Raw upstream examples, synthetic/document-derived responses and executable runtime payload assertions are thus separately identified; no fixture requires cache files at test runtime.

Official cached snapshots read-only under `/home/o__ni/.hermes/cache/scratch/do-microvm/` (tests do not access this external cache):

| Snapshot | Official URL | SHA-256 |
|---|---|---|
| do-api.md | https://docs.digitalocean.com/products/microvms/reference/endpoints-and-commands/ | 09da60e07da7352e5a410ef9dacb7fc9642fba8f3868df6b8ab857479a140e67 |
| do-egress.md | https://docs.digitalocean.com/products/microvms/how-to/restrict-outbound-traffic/ | d3034439cedd33fad91c93c017652f8abbd210bfa80d869ff01452b8bfdbaffa |
| do-lifecycle.md | https://docs.digitalocean.com/products/microvms/concepts/lifecycle/ | 244e555b01bef959f71a5b591e8d97b5fa82a46caa54d749109468facaeb6fba |
| do-exec.md | https://docs.digitalocean.com/products/microvms/how-to/run-commands/ | 6b8246a3c3fb0e1f3f8696892cbd63a2fdfff732a9233adbc6302df0182fa1b9 |
| do-files.md | https://docs.digitalocean.com/products/microvms/how-to/transfer-files/ | e770a2f5bfc885908dc0759586f89fd08c74b2bb82dc84da111e28ea27f1d6b3 |
| do-pause.txt | https://docs.digitalocean.com/products/microvms/how-to/pause-resume/ | 9031d65a8b07e5af5633719cc4230bd0e1656587f5dd100d8ec2a54ba924c4ee |
| do-limits.txt | https://docs.digitalocean.com/products/microvms/details/limits/ | 3bccef337b534aa7c06e26cf5ac7d0d2139ec988e9e9a5139774c316435ab921 |
| do-net.txt | https://docs.digitalocean.com/products/microvms/concepts/networking-access/ | fae4c9694f00b0457d2130521f5b013f188849a17fe50ddbb254809aa5c751ad |
