"""Fit of post-quantum signatures to Bitcoin (paper Section 4.3).

Sizes are the standardised ones: ML-DSA (FIPS 204), SLH-DSA (FIPS 205, SHA2 'small' and 'fast' sets) and
FN-DSA/Falcon (draft FIPS 206; signature sizes are the padded maxima). Bitcoin baselines: Schnorr key-path
spend (BIP-340/341) and P2WPKH.

Transaction model: 1 input, 2 outputs. Post-quantum spends are modelled as a P2MR (BIP-360) script-path
spend: witness = signature + leaf script (public key + 1 opcode) + control block (1 + 32 bytes, one sibling).
vsize = non-witness bytes + witness bytes / 4. Block capacity = 1,000,000 vB / vsize.

Also: block space needed to migrate the UTXO set once (each output spent with today's signatures into a
hidden-key output), for a range of UTXO-set sizes and input types.

Usage: py pq_fit.py
"""
from __future__ import annotations

SCHEMES = [  # name, public key bytes, signature bytes, assumption, security category
    ("Schnorr (today, BIP-340)", 32, 64, "elliptic-curve DLP (broken by Shor)", "-"),
    ("FN-DSA-512 (Falcon)", 897, 666, "NTRU lattice", "1"),
    ("ML-DSA-44", 1312, 2420, "module lattice", "2"),
    ("ML-DSA-65", 1952, 3309, "module lattice", "3"),
    ("FN-DSA-1024 (Falcon)", 1793, 1280, "NTRU lattice", "5"),
    ("ML-DSA-87", 2592, 4627, "module lattice", "5"),
    ("SLH-DSA-SHA2-128s", 32, 7856, "hash functions only", "1"),
    ("SLH-DSA-SHA2-128f", 32, 17088, "hash functions only", "1"),
    ("SLH-DSA-SHA2-192s", 48, 16224, "hash functions only", "3"),
    ("SLH-DSA-SHA2-256s", 64, 29792, "hash functions only", "5"),
]

NON_WITNESS = 4 + 1 + (36 + 1 + 4) + 1 + 2 * 43 + 4      # version, inputs, 2 taproot-size outputs, locktime


def varint(n: int) -> int:
    return 1 if n < 253 else 3 if n < 2**16 else 5


def vsize(pk: int, sig: int, keypath: bool) -> float:
    if keypath:
        wit = 2 + 1 + varint(sig) + sig
    else:
        script, control = pk + 1, 33
        wit = 2 + 1 + varint(sig) + sig + varint(script) + script + varint(control) + control
    return NON_WITNESS + wit / 4


def main() -> None:
    base = vsize(32, 64, True)
    print(f"{'scheme':<26}{'pk B':>7}{'sig B':>8}{'sig+pk vs today':>17}{'tx vB':>8}{'tx/block':>10}{'capacity':>10}")
    for name, pk, sig, _, _ in SCHEMES:
        v = vsize(pk, sig, name.startswith("Schnorr"))
        print(f"{name:<26}{pk:>7,}{sig:>8,}{(pk + sig) / 96:>16.0f}x{v:>8.0f}{1e6 / v:>10,.0f}{base / v:>10.0%}")
    print("\nOver 520 bytes (today's script stack-element limit):",
          ", ".join(n for n, pk, sig, _, _ in SCHEMES if sig > 520 or pk > 520))
    print("\nMigration: block space to spend every UTXO once into a hidden-key output (no PQ signature needed)")
    for n_utxo in (1e8, 1.5e8, 2e8):
        for label, vin in (("P2TR/P2WPKH inputs, consolidated (~58-68 vB each)", 63),
                           ("legacy P2PKH inputs (~148 vB each)", 148)):
            blocks = n_utxo * vin / 1e6
            print(f"  {n_utxo:.1e} outputs, {label}: {blocks:,.0f} full blocks = {blocks / 144:,.0f} days")


if __name__ == "__main__":
    main()
