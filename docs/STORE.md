# ELI v3 — Store & fulfillment

How paid licenses are sold and delivered. **Legal terms:** [COMMERCIAL_EULA.md](../COMMERCIAL_EULA.md) +
tier supplements in [docs/eula/](eula/) + a Product Schedule for each official bundle in
[docs/eula/bundles/](eula/bundles/).

ELI v3 and each official bundle (ELI Legal, ELI VR, …) are **separate products with separate keys**:
fulfil a bundle order with `--product <id>`.

## Stack (already in repo)

| Piece | Location |
|---|---|
| Signed license keys | `eli/licensing/` + `product_signing.pub` |
| Tier defaults | [config/licensing/tier_policy.json](../config/licensing/tier_policy.json) |
| Customer activate | `eli --activate-key 'ELIV3-…'` · GUI prompt on retail builds |
| Author issue keys | `scripts/licensing/issue_license_key.py` |
| Order fulfillment | `scripts/licensing/fulfill_order.py` |

## Now: eli-licensing

The store is built: the private repository **ShadowESC95/eli-licensing** makes keys for every ELI
product, tier, bundle and version line; keeps a register of customers (customer numbers),
licences (licence numbers) and orders, encrypted; emails keys; and fulfils Stripe sales from
your own computer with no server (`eli-licensing stripe-pull`), or from an optional server that
also shows the key on the buyer's screen. Its `docs/SETUP.md` sets it up; `docs/COMPLIANCE.md`
lists the laws that apply to selling. The phases below are the earlier, manual way.

## Phase 1 — Manual (earlier)

Best fit until automated checkout exists:

1. **Buyer** pays (now: Stripe, through eli-licensing) or is invoiced for Pro/Enterprise.
2. **You** run fulfillment (private signing key **never** in git):

```bash
export ELI_LICENSE_SIGNING_KEY=~/eli-license-signing/product_signing.pem

python3 scripts/licensing/fulfill_order.py \
  --tier pro \
  --customer-ref ko-fi-12345 \
  --email-to buyer@example.com
```

3. **Buyer** receives key + link to tier EULA; activates:

```bash
eli --activate-key 'ELIV3-...'
eli --license-status
```

4. Every copy needs the key or the trial (see "Every copy is licensed" below): nothing to set in
   an installer.

### One-time signing key setup

**Production** (before first paid sale):

```bash
python3 scripts/licensing/generate_signing_keypair.py --out-dir ~/eli-license-signing
cp ~/eli-license-signing/product_signing.pub eli/licensing/keys/product_signing.pub
git add eli/licensing/keys/product_signing.pub && git commit -m "chore: add license verification key"
```

**Dev stubs** (no commit of private key): see [examples/licensing/README.md](../../examples/licensing/README.md) and
`eli/licensing/keys/product_signing.example.pub`.

## Phase 2 — Storefront (when ready)

Plug any provider that webhooks on payment:

| Provider | Notes |
|---|---|
| **Lemon Squeezy / Gumroad** | Webhook → small server or manual export → `fulfill_order.py` |
| **Stripe Payment Link** | Same; store `customer_ref` = payment intent id |
| **Ko-fi shop** | Manual or Zapier → email template |

Do **not** embed the private signing key in a webhook handler on a public server unless it runs
on your machine or a locked-down HSM. Safer pattern: webhook queues order → you run
`fulfill_order.py` locally (or a dedicated signing microservice with one job).

## Every copy is licensed

Every copy of ELI v3 needs a licence or the trial: a frozen installer, a .deb, a wheel, a portable
folder, and a git clone of the source alike. There is nothing to set to make a copy "retail": the
old `ELI_RETAIL_BUILD`, `ELI_LICENSE_BYPASS`, `ELI_LICENSE_PUBLIC_KEY`, `ELI_TRIAL_DAYS` and
`ELI_MACHINE_ID` switches are gone, because a clone of the repository used them to run the paid
product free. Only the test suite switches the check off, in code.

## Prices

To be confirmed, here and on [geteli.tech](https://geteli.tech); each is paid once:

| Product | Price |
|---|---|
| ELI v3 (one computer, every 3.x update) | To be confirmed <!-- €29.99 --> |
| ELI v3 Suite (ELI v3 with ELI VR and ELI Creation Station) | To be confirmed <!-- €49.99 --> |
| ELI Legal (sold on its own) | To be confirmed <!-- €79.99 --> |
| ELI VR | To be confirmed <!-- €9.99 --> |
| ELI Creation Station | To be confirmed <!-- €19.99 --> |
| ELI v2 (open source) | free |

Pro, Enterprise, hosting rights and bulk orders: **contact sales**. `price_eur` in
[tier_policy.json](../config/licensing/tier_policy.json) is not final either; ELI shows it nowhere.

## Support

- License / billing: jaybridgeman0095@gmail.com
- Technical: GitHub issues (eval) or paid tier email per [COMMERCIAL_EULA.md](../COMMERCIAL_EULA.md)
