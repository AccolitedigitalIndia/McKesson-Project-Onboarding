---
id: path-overlap
name: Path overlapping, different value
kind: decision rule
owner: Sales Ops
version: 1
uses: [annual_spend]
produces: [path]
---

## What It Does

Seeded test rule for the conflict check.

## Rule

1. If annual_spend is above $15,000,000, then set path to automated.
2. Otherwise, set path to monitored.

## Examples

| Example | Annual spend | Path |
| --- | --- | --- |
| Small | $2,000,000 | automated |
| On the line | $20,000,000 | automated |
| Over | $20,000,001 | monitored |

## Notes

Seeded test rule: not a real business rule.
