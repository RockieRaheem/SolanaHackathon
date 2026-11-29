# SomaFund campaign program

This Anchor program is the small on-chain enforcement layer for HarambeeOne's
SomaFund donations. It does not store learner data or hold donated funds.

## Devnet deployment

- Program ID: `FxTu3z3VrMfxCFgSnk4b2Ldu8h5QbYyNdQee7QeA5KLw`
- Explorer: [Solana devnet program](https://explorer.solana.com/address/FxTu3z3VrMfxCFgSnk4b2Ldu8h5QbYyNdQee7QeA5KLw?cluster=devnet)
- Framework: Anchor 1.2.2
- Upgrade authority: the private deployment wallet; no key material is committed

## Guarantees

- The verified school wallet signs campaign initialization and becomes the
  immutable recipient.
- Each campaign has one deterministic PDA derived from the SHA-256 public
  campaign identifier.
- Donations transfer SOL directly from donor to school through a System Program
  CPI.
- Zero-value and over-target donations fail on-chain.
- The exact final donation sets `closed = true`; every later donation fails.
- A checkout hash is emitted for private server-side reconciliation without
  exposing the pledge reference or learner identity.

## Deliberate exclusions

There is no escrow, withdrawal instruction, target editing, learner identity,
guardian data, school ledger, or campaign story on-chain. Those remain in the
tenant-protected HarambeeOne application and Supabase database.

## Build and deployment

Use WSL on Windows, as required by the current Anchor installation guide.

```bash
cd solana
anchor build
anchor keys sync
anchor build
solana config set --url devnet
solana balance
anchor program deploy --provider.cluster devnet
```

`anchor keys sync` keeps `declare_id!`, `Anchor.toml`, and generated artifacts
aligned with the local deployment keypair. Never commit `target/deploy/*.json`,
a seed phrase, or any wallet private key. The committed Program ID is public;
the deployment and upgrade authorities remain private.

