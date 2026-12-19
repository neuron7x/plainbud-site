# Production HOLD register

**State: PRODUCTION HOLD.** The engineering release candidate cannot leave this state by more tests.
Each row needs a fact from outside this repository. Nothing here may be filled in by an agent.
The receipt fields, signing authority and expiry for each class are defined in `config/external-evidence-policy.json`.
Register the owner signing key in `config/owner-allowed-signers` before freezing the candidate. Keep
`<CLASS>.json` and its detached signature `<CLASS>.json.sig` outside the repository. Sign with
`ssh-keygen -Y sign -n pbt-external-receipt`. Use an independently provisioned signer file whose bytes match the
candidate's registered keys. D1 names the frozen revision. From the reconciled proof checkout, verify:

```sh
python3 tools/assurance_check.py --require production --target-sha "$PROOF_SHA" \
  --evidence-dir "$EVIDENCE_DIR" --external-attestations-dir "$ATTESTATIONS_DIR" \
  --owner-trust-file "$OWNER_TRUST_FILE"
```

| ID | Missing fact | Who | Blocks | Closes when |
|---|---|---|---|---|
| B1 | Approved, effective-dated tariff evidence (archive dated 03.10.2026; 1C differs; the website uses contractual prices) | Owner | OPS-06, WEB-07 | Signed snapshot with date; validator run against it |
| B2 | VAT, minimum shift, idle, crane and dispatch policy. **18.12.2026, PI in the agent session: the company is a VAT payer; any price on the site is stated «з ПДВ»; the amount is set by the manager after contact (footer of the home page, PR 297). Minimum shift, idle, crane and dispatch policy — still open.** | Owner | OPS-06, WEB-07 | Written decision |
| B3 | Live delivery channel and credentials; authorized live test | Owner | NET-04, DB-08 | Signed receiver receipt naming real lead IDs. In `ops/readiness.py --receiver-receipt`, require `transport_ack=PASS` and `receiver_persistence=PASS`. The aggregate remains false while business processing is unobserved |
| B4 | Domain, DNS, TLS, proxy chain | Owner | NET-02, OPS-07, WEB-06 | 19.12.2026: plainbud.com.ua куплено (nic.ua, до 19.12.2027, автопродовження вимкнене); NS → Cloudflare; тунель plainbud → 127.0.0.1:4180; canonical/OG/sitemap з `config/business.json` |
| B5/B6 | Rights to TikTok footage, authorship and origin of frames. **16.12.2026, PI (relayed by the CRM orchestrator, then confirmed by PI directly in the agent session): the site videos are the firm owner's own footage, shot by him; rights are held.** Partial: the owner's own written permission (a message is enough) is still to be kept as the per-asset record | Owner | WEB-08 | Per-asset rights record (asset → author → licence/ownership, signed by the owner); the statement above is not that record |
| B7 | Privacy notice, purpose, retention, lawful basis (Law of Ukraine 2297-VI) | Owner + lawyer | OPS-04, OPS-05 | Dated decision. No automatic deletion exists until then |
| B8 | Public contact decision for ПЛЕЙНБУД: email supplied 21.11.2026; Telegram not supplied | Owner | WEB-06 | Email is `plainbud@gmail.com` in `config/business.json`; Telegram stays `null`. Formal release evidence remains subject to the receipt policy above |
| B9 | Consent to Wikimedia illustration and attribution form | Owner | WEB-08 | Written decision |
| B10 | Shelter ПМУ-10 page (`docs/UKRYTTIA.md`): the owner supplied the product passport for publication on 17.12.2026; authorship of the real-object photo (possibly the manufacturer partner) is not stated. **17.12.2026, PI in the session, answering whether the photo may be published: «Дозволено».** Closed by that written answer | Owner | WEB-08 | Closed 17.12.2026 |
| R1 | Off-device encrypted store and credentials | Owner | DB-07 | Provider receipt |
| R2 | Restore on a separate host, with RPO and RTO thresholds adopted before the run | Owner + operator | DB-08 | `ops/restore_drill.py` on that host, with receipt and external watermark |
| R3 | Decision to run under a system manager with a dedicated identity | Owner | NET-08 | Install `ops/systemd/system/pbt-site.service`; `sandbox_probe --manager system` on the target |
| H1 | Named human accessibility evaluation, screen reader, iOS Safari, real devices | Human evaluator | WEB-01, ADV-07 | Signed matrix |
| F1 | Field INP and CWV. Impossible before exposure | Owner | WEB-03, OPS-02 | Authorized bounded pilot, privacy-approved measurement |
| S1 | Adopted SLO before measuring | Owner | OPS-02 | Policy dated before the data |
| D1 | Explicit deployment authorization for a named SHA | Owner | OPS-07, OPS-08, ADV-08 | Authorization record |

Per the release protocol, a controlled pilot may start with F1 open only under separate authorization with limits and a rollback plan. No agent starts it.
