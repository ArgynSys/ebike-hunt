# Screening criteria

## Configurable baseline

The example baseline is a 60 V, 40 Ah battery: `BASE_WH=2400`. Its estimated resale value is `BASE_RESALE_RUB=24000`. The target pack is configured as 72 V / 20S with local priority from `TARGET_CITY`. These are screening defaults, not a quoted market valuation.

For a listing with a stated pack voltage and capacity, estimated energy is nominal voltage × Ah. A 20S LiFePO4 cell build uses 64 V nominal unless the listing provides an explicit Wh value. Capacity ranges use their lower boundary.

## Effective cost

The comparison metric is:

```text
effective price / Wh × 100 = ₽ per 100 Wh
net upgrade cost = effective price - BASE_RESALE_RUB
capacity gain = (Wh - BASE_WH) / BASE_WH × 100%
```

The screener estimates configured replacement costs for a missing or weak charger, a detected BMS below 60 A, a 20S DIY build, and donor-pack refurbishment. For Ali listings it adds 15% duty on the amount above the configured customs threshold. All prices are adjustable in `.env`.

## Candidate handling

- Reject lead-acid packs, unrelated accessories, spam, and unsupported ready-pack voltages.
- Keep DIY cells and donor batteries in separate categories.
- Keep broad Ah ranges visible with a range warning, but never mark them as top value.
- Compare re-posts by title, compatible city, and image evidence; record previous price and percentage decrease.
- Queue low unit-cost candidates and private listings with incomplete specifications for a full-card read.

Estimates can be wrong when a listing omits condition, chemistry, BMS, charger, or delivery information. Confirm specifications and seller terms directly before purchase.
